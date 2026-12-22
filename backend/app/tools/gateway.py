"""The only path that runs a tool. Results are data, not instructions."""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.logging import (
    sanitize_error_message,
    sanitize_url,
    scrub_secrets,
    sensitive_key,
)
from app.core.security import AddressBlocked, DomainPolicyBlocked, assert_domain_allowed
from app.domain.budgets import (
    TRANSIENT_ATTEMPT_CAP,
    Budget,
    BudgetExhausted,
    ErrorClass,
    HttpStatusError,
    backoff_delay,
    classify_error,
)
from app.domain.state_machine import RunStatus
from app.evaluation.fault_injection import configured_fault, pause_path, take_tool_fault, worker_crash_due
from app.observability.tracing import span
from app.persistence.models import ExecutionEvent, ResearchRun, ResearchTask, ToolCall
from app.persistence.repositories import ResearchRepository, TransitionConflict
from app.tools.calculate import calculate
from app.tools.fetch import fetch_page
from app.tools.search import web_search

_EXTERNAL = {"web_search", "fetch_page"}


def _crash_at_tool_return() -> bool:
    return os.environ.get("AXIOM_CRASH_AT") == "tool-return"


def _injected_fault(run_id: str, task_id: str, fault: str | None) -> BaseException | None:
    kind = take_tool_fault(run_id, task_id, fault)
    if kind == "timeout":
        return TimeoutError("injected timeout")
    if kind == "rate_limit":
        return HttpStatusError(429, retry_after=1.0)
    return None


def _note_external_call(name: str, key: str) -> None:
    path = os.environ.get("AXIOM_EXTERNAL_CALL_LOG")
    if not path or name not in _EXTERNAL:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"{name}\t{key}\n")


_OUTPUT_LIMIT = 64 * 1024
_LEASE = timedelta(seconds=60)
ToolFunc = Callable[[Any], Any]


class ToolError(Exception):
    def __init__(
        self,
        message: str,
        error_class: ErrorClass,
        *,
        policy_blocked: bool = False,
    ) -> None:
        self.error_class = error_class
        self.policy_blocked = policy_blocked
        super().__init__(message)


class GatewayConflict(Exception):
    """A fresh in-flight call already owns this idempotency key."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _canonical(payload: Any) -> str:
    if hasattr(payload, "model_dump"):
        payload = payload.model_dump()
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def _key(run_id: uuid.UUID, task_id: str, name: str, payload: Any) -> str:
    digest = hashlib.sha256(_canonical(payload).encode()).hexdigest()
    return f"{run_id}:{task_id}:{name}:{digest}"


def _truncate(value: Any) -> Any:
    encoded = json.dumps(value, default=str).encode()
    if len(encoded) <= _OUTPUT_LIMIT:
        return value
    return {"truncated": True, "preview": encoded[:_OUTPUT_LIMIT].decode(errors="replace")}


def _strip_secrets(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned: dict[str, object] = {}
        for key, item in value.items():
            key_str = str(key)
            if sensitive_key(key_str):
                continue
            if key_str.lower() == "url" and isinstance(item, str):
                cleaned[key_str] = sanitize_url(item)
            else:
                cleaned[key_str] = _strip_secrets(item)
        return cleaned
    if isinstance(value, list):
        return [_strip_secrets(item) for item in value]
    if isinstance(value, str):
        return scrub_secrets(value)
    return value


def _structured_request(name: str, payload: Any) -> dict[str, object]:
    raw = payload.model_dump() if hasattr(payload, "model_dump") else payload
    if name == "web_search":
        if isinstance(raw, dict):
            query = scrub_secrets(str(raw.get("query") or "")).strip()
            result: dict[str, object] = {"query": query}
            if isinstance(raw.get("max_results"), int) and not isinstance(raw.get("max_results"), bool):
                result["max_results"] = int(raw["max_results"])
            if isinstance(raw.get("sources"), str) and raw["sources"].strip():
                result["sources"] = raw["sources"].strip()
            if isinstance(raw.get("search_depth"), str) and raw["search_depth"].strip():
                result["search_depth"] = raw["search_depth"].strip()
            return result
        return {"query": scrub_secrets(str(raw or "")).strip()}
    if name == "fetch_page":
        raw_url = raw.get("url") if isinstance(raw, dict) else getattr(raw, "url", raw)
        return {"url": sanitize_url(str(raw_url or ""))}
    if name == "calculate":
        expr = raw.get("expression") if isinstance(raw, dict) else raw
        return {"expression": scrub_secrets(str(expr or "")).strip()}
    if isinstance(raw, dict):
        stripped = _strip_secrets(raw)
        return stripped if isinstance(stripped, dict) else {}
    return {"value": scrub_secrets(str(raw or "")).strip()}


def _request_target(name: str, request: dict[str, object]) -> str:
    if name == "web_search":
        return str(request.get("query") or "")
    if name == "fetch_page":
        return str(request.get("url") or "")
    if name == "calculate":
        return str(request.get("expression") or "")
    for key in ("query", "url", "expression", "value"):
        value = request.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


class ToolGateway:
    def __init__(
        self,
        session,
        budget: Budget,
        *,
        tools: dict[str, ToolFunc] | None = None,
        sleeper: Callable[[float], None] | None = None,
        now: Callable[[], datetime] | None = None,
        lease: timedelta = _LEASE,
        allowed_domains: Sequence[str] | None = None,
        blocked_domains: Sequence[str] | None = None,
    ) -> None:
        self.session = session
        self.budget = budget
        self.repo = ResearchRepository(session)
        self.allowed_domains = list(allowed_domains or [])
        self.blocked_domains = list(blocked_domains or [])
        self.tools = (
            tools
            if tools is not None
            else default_tools(
                allowed_domains=self.allowed_domains,
                blocked_domains=self.blocked_domains,
            )
        )
        self.sleeper = sleeper or time.sleep
        self.now = now or _now
        self.lease = lease

    async def call(
        self,
        name: str,
        payload: Any,
        *,
        run_id: uuid.UUID,
        task_id: str,
        attempt: int,
        expected_version: int | None = None,
    ) -> Any:
        if name not in self.tools:
            raise ToolError(f"unknown tool {name}", ErrorClass.PERMANENT)
        if name == "web_search":
            from app.domain.schemas import WebSearchInput

            payload = WebSearchInput.model_validate(payload).model_dump()
        key = _key(run_id, task_id, name, payload)
        structured_request = _structured_request(name, payload)
        target = _request_target(name, structured_request)
        replayed, cached_result = await self._claim(
            run_id,
            task_id,
            attempt,
            name,
            key,
            structured_request,
            target=target,
            expected_version=expected_version,
        )
        if replayed:
            return cached_result
        fault = await self._fault_name(run_id)
        if self.session.in_transaction():
            await self.session.commit()
        try:
            self.budget.consume_tool_call()
        except BudgetExhausted as exc:
            await self._record(
                run_id,
                task_id,
                "tool.failed",
                ErrorClass.BUDGET,
                str(exc),
                None,
                key,
                tool_name=name,
                target=target,
                latency_ms=0,
                retry_count=0,
                attempt=attempt,
                expected_version=expected_version,
            )
            raise
        if name == "fetch_page" and (self.allowed_domains or self.blocked_domains):
            raw_url = payload["url"] if isinstance(payload, dict) else getattr(payload, "url", "")
            try:
                assert_domain_allowed(
                    str(raw_url),
                    allowed_domains=self.allowed_domains,
                    blocked_domains=self.blocked_domains,
                )
            except AddressBlocked as exc:
                safe_msg = sanitize_error_message(str(exc))
                await self._record(
                    run_id,
                    task_id,
                    "tool.failed",
                    ErrorClass.PERMANENT,
                    safe_msg,
                    None,
                    key,
                    tool_name=name,
                    target=target,
                    latency_ms=0,
                    retry_count=0,
                    attempt=attempt,
                    expected_version=expected_version,
                    policy_blocked=True,
                )
                raise ToolError(safe_msg, ErrorClass.PERMANENT, policy_blocked=True) from exc
        injected = _injected_fault(str(run_id), task_id, fault)
        result, error_class, message, policy_blocked, latency_ms, retry_count = self._invoke(
            name, payload, injected, run_id=run_id, task_id=task_id
        )
        if error_class is None and name in _EXTERNAL:
            _note_external_call(name, key)
            if _crash_at_tool_return():
                await self._pause_before_commit(run_id, task_id, key, name)
            elif worker_crash_due(str(run_id), task_id, fault):
                await self._pause_before_commit(
                    run_id, task_id, key, name, pause_path=pause_path(str(run_id))
                )
        if error_class is not None:
            safe_msg = sanitize_error_message(message)
            await self._record(
                run_id,
                task_id,
                "tool.failed",
                error_class,
                safe_msg,
                None,
                key,
                tool_name=name,
                target=target,
                latency_ms=latency_ms,
                retry_count=retry_count,
                attempt=attempt,
                expected_version=expected_version,
                policy_blocked=policy_blocked,
            )
            raise ToolError(safe_msg, error_class, policy_blocked=policy_blocked)
        stored = _truncate(result)
        await self._record(
            run_id,
            task_id,
            "tool.completed",
            None,
            "",
            stored,
            key,
            tool_name=name,
            target=target,
            latency_ms=latency_ms,
            retry_count=retry_count,
            attempt=attempt,
            expected_version=expected_version,
        )
        return stored

    async def _assert_fence_in_tx(
        self,
        run_id: uuid.UUID,
        task_id: str,
        *,
        attempt: int | None,
        expected_version: int | None,
    ) -> None:
        run = await self.session.get(ResearchRun, run_id, with_for_update=True)
        if run is None:
            raise TransitionConflict(run_id, "Run was not found.")
        if run.status != RunStatus.RUNNING.value:
            raise TransitionConflict(
                run_id,
                f"Cannot execute tool for task {task_id} while run is {run.status}.",
            )
        task = await self.session.get(ResearchTask, (task_id, run_id), with_for_update=True)
        if task is None or task.status != "running":
            status = task.status if task is not None else "missing"
            raise TransitionConflict(
                run_id,
                f"Task {task_id} is not running (status={status}).",
            )
        if attempt is not None and task.attempt_count != attempt:
            raise TransitionConflict(
                run_id,
                f"Task {task_id} attempt mismatch (expected {attempt}, current {task.attempt_count}).",
            )
        if expected_version is not None and task.version != expected_version:
            raise TransitionConflict(
                run_id,
                f"Task {task_id} version mismatch (expected {expected_version}, current {task.version}).",
            )

    async def _claim(
        self,
        run_id: uuid.UUID,
        task_id: str,
        attempt: int,
        name: str,
        key: str,
        request_json: dict[str, object],
        *,
        target: str,
        expected_version: int | None = None,
    ) -> tuple[bool, Any]:
        try:
            async with self.session.begin():
                await self._assert_fence_in_tx(
                    run_id,
                    task_id,
                    attempt=attempt,
                    expected_version=expected_version,
                )
                existing = await self._locked(key)
                if existing is None:
                    self.session.add(
                        ToolCall(
                            id=uuid.uuid4(),
                            run_id=run_id,
                            task_id=task_id,
                            attempt=attempt,
                            tool_name=name,
                            idempotency_key=key,
                            status="started",
                            request_json=request_json,
                            retry_count=0,
                            cache_hits=0,
                            policy_blocked=False,
                            created_at=self.now(),
                        )
                    )
                    return False, None
                return await self._reuse(
                    existing,
                    attempt,
                    run_id=run_id,
                    task_id=task_id,
                    name=name,
                    request_json=request_json,
                    target=target,
                )
        except IntegrityError:
            async with self.session.begin():
                await self._assert_fence_in_tx(
                    run_id,
                    task_id,
                    attempt=attempt,
                    expected_version=expected_version,
                )
                existing = await self._locked(key)
                if existing is None:
                    raise
                return await self._reuse(
                    existing,
                    attempt,
                    run_id=run_id,
                    task_id=task_id,
                    name=name,
                    request_json=request_json,
                    target=target,
                )

    async def _reuse(
        self,
        existing: ToolCall,
        attempt: int,
        *,
        run_id: uuid.UUID,
        task_id: str,
        name: str,
        request_json: dict[str, object],
        target: str,
    ) -> tuple[bool, Any]:
        if existing.status == "committed" and existing.response_json is not None:
            existing.cache_hits = (existing.cache_hits or 0) + 1
            await self.repo._append_event(
                run_id=run_id,
                task_id=task_id,
                event_type="tool.replayed",
                payload={
                    "tool_name": name,
                    "target": target,
                    "cache_hit": True,
                    "cache_hits": existing.cache_hits,
                    "latency_ms": 0,
                    "message": "replayed cached tool result",
                },
                timestamp=self.now(),
            )
            return True, existing.response_json.get("result")
        if existing.error_class is None and existing.created_at + self.lease > self.now():
            raise GatewayConflict(existing.idempotency_key)
        existing.created_at = self.now()
        existing.attempt = attempt
        existing.request_json = request_json
        existing.error_class = None
        existing.error_message = None
        existing.policy_blocked = False
        return False, None

    async def _locked(self, key: str) -> ToolCall | None:
        return await self.session.scalar(
            select(ToolCall).where(ToolCall.idempotency_key == key).with_for_update()
        )

    def _invoke(
        self,
        name: str,
        payload: Any,
        injected: BaseException | None = None,
        *,
        run_id: uuid.UUID | None = None,
        task_id: str = "",
    ) -> tuple[Any, ErrorClass | None, str, bool, int, int]:
        started = time.monotonic()
        last_class = ErrorClass.PERMANENT
        last_message = "tool failed"
        last_policy_blocked = False
        retries_used = 0
        for used in range(1, TRANSIENT_ATTEMPT_CAP + 1):
            retries_used = used - 1
            try:
                with span(
                    f"tool.{name}",
                    run_id=str(run_id or ""),
                    task_id=task_id,
                    attempt_id=str(used),
                ):
                    if injected is not None:
                        exc = injected
                        injected = None
                        raise exc
                    result = self.tools[name](payload)
                    elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
                    return result, None, "", False, elapsed_ms, retries_used
            except Exception as exc:
                last_class = getattr(exc, "error_class", None) or classify_error(exc)
                last_message = str(exc)
                last_policy_blocked = isinstance(exc, AddressBlocked) or bool(
                    getattr(exc, "policy_blocked", False)
                )
                if last_class is not ErrorClass.TRANSIENT or used == TRANSIENT_ATTEMPT_CAP:
                    break
                retry_after = getattr(exc, "retry_after", None)
                self.sleeper(
                    backoff_delay(
                        used,
                        retry_after=retry_after if isinstance(retry_after, (int, float)) else None,
                    )
                )
        elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
        return None, last_class, last_message, last_policy_blocked, elapsed_ms, retries_used

    async def _fault_name(self, run_id: uuid.UUID) -> str | None:
        run = await self.session.get(ResearchRun, run_id)
        if run is None:
            return None
        return configured_fault(dict(run.configuration))

    async def _record(
        self,
        run_id: uuid.UUID,
        task_id: str,
        event_type: str,
        error_class: ErrorClass | None,
        message: str,
        result: Any,
        key: str | None = None,
        *,
        tool_name: str | None = None,
        target: str = "",
        latency_ms: int | None = None,
        retry_count: int = 0,
        attempt: int | None = None,
        expected_version: int | None = None,
        policy_blocked: bool = False,
    ) -> None:
        safe_message = sanitize_error_message(message) if message else ""
        async with self.session.begin():
            await self._assert_fence_in_tx(
                run_id,
                task_id,
                attempt=attempt,
                expected_version=expected_version,
            )
            if key is not None:
                row = await self._locked(key)
                if row is not None:
                    row.latency_ms = latency_ms
                    row.retry_count = retry_count
                    if result is not None:
                        row.status = "committed"
                        row.response_json = {"result": result}
                        row.error_class = None
                        row.error_message = None
                        row.policy_blocked = False
                        row.committed_at = self.now()
                    elif error_class is not None and row.status != "committed":
                        row.error_class = error_class.value
                        row.error_message = safe_message or None
                        row.policy_blocked = policy_blocked
            payload: dict[str, object] = {"message": safe_message}
            if tool_name:
                payload["tool_name"] = tool_name
            if target:
                payload["target"] = target
            if latency_ms is not None:
                payload["latency_ms"] = latency_ms
            if retry_count:
                payload["retry_count"] = retry_count
            if error_class is not None:
                payload["error_class"] = error_class.value
            if policy_blocked:
                payload["policy_blocked"] = True
            if result is not None:
                payload["result"] = result
            await self.repo._append_event(
                run_id=run_id,
                task_id=task_id,
                event_type=event_type,
                payload=payload,
                timestamp=self.now(),
            )

    async def _pause_before_commit(
        self,
        run_id: uuid.UUID,
        task_id: str,
        key: str,
        name: str,
        *,
        pause_path: str | None = None,
    ) -> None:
        """Sit after the tool returns and before the result is stored.

        The in-flight tool lease is expired and the task returns to ready, so a
        restarted worker reclaims the task, runs the tool again, and collapses
        the stored result onto the same idempotency key.
        """

        pause = pause_path if pause_path is not None else os.environ.get("AXIOM_CRASH_PAUSE_FILE")
        if pause and os.path.exists(pause):
            return
        async with self.session.begin():
            row = await self._locked(key)
            if row is not None and row.status != "committed":
                row.created_at = self.now() - self.lease - timedelta(seconds=1)
            task = await self.session.get(ResearchTask, (task_id, run_id), with_for_update=True)
            if task is not None and task.status == "running":
                task.status = "ready"
                task.lease_expires_at = None
                task.version += 1
        if pause:
            with open(pause, "w", encoding="utf-8") as handle:
                handle.write(f"{name}\n{key}\n")
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            time.sleep(0.2)


def default_tools(
    *,
    demo_mode: bool | None = None,
    allowed_domains: Sequence[str] | None = None,
    blocked_domains: Sequence[str] | None = None,
) -> dict[str, ToolFunc]:
    from app.agents.providers.demo import DemoProvider

    def run_calculate(payload: Any) -> dict[str, object]:
        return calculate(payload)

    def run_search(payload: Any) -> list[dict[str, object]]:
        provider = DemoProvider() if demo_mode is True else None
        return [
            hit.model_dump()
            for hit in web_search(
                payload,
                provider=provider,
                demo_mode=demo_mode,
                allowed_domains=allowed_domains,
                blocked_domains=blocked_domains,
            )
        ]

    def run_fetch(payload: Any) -> dict[str, object]:
        url = payload["url"] if isinstance(payload, dict) else payload.url
        fetched = fetch_page(
            str(url),
            demo_mode=demo_mode,
            allowed_domains=allowed_domains,
            blocked_domains=blocked_domains,
        )
        if fetched.error_class is not None:
            raise ToolError(
                fetched.error_message or fetched.fetch_status,
                fetched.error_class,
                policy_blocked=fetched.policy_blocked,
            )
        return {
            "title": fetched.title,
            "canonical_url": fetched.canonical_url,
            "text": fetched.text,
            "content_hash": fetched.content_hash,
            "fetch_status": fetched.fetch_status,
            "simulated": fetched.simulated,
        }

    return {"calculate": run_calculate, "web_search": run_search, "fetch_page": run_fetch}


async def events_of(session, run_id: uuid.UUID, event_type: str) -> list[ExecutionEvent]:
    result = await session.scalars(
        select(ExecutionEvent).where(
            ExecutionEvent.run_id == run_id,
            ExecutionEvent.event_type == event_type,
        )
    )
    return list(result.all())
