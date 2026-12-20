"""Redaction drops secret-shaped keys before a log line is rendered."""

import logging

from app.core.logging import render_log


def test_authorization_header_is_not_rendered() -> None:
    record = logging.LogRecord("axiom", logging.INFO, __file__, 1, "outbound request", (), None)
    record.fields = {"Authorization": "Bearer " + ("super-" "secret-token"), "run_id": "run-1"}
    line = render_log(record)
    assert ("super-" "secret-token") not in line
    assert "Bearer " + ("super-" "secret-token") not in line


def test_authorization_in_the_message_is_scrubbed() -> None:
    record = logging.LogRecord(
        "axiom",
        logging.INFO,
        __file__,
        1,
        "Authorization: Bearer " + ("super-" "secret-token"),
        (),
        None,
    )
    line = render_log(record)
    assert ("super-" "secret-token") not in line


def test_auth_callback_and_reset_secrets_are_redacted_in_logs() -> None:
    secret_code = "oauth-auth-code-9911"
    secret_state = "oauth-csrf-state-8822"
    secret_reset = "reset-secret-token-7733"
    secret_ticket = "sse-ticket-secret-6644"

    record = logging.LogRecord(
        "axiom",
        logging.INFO,
        __file__,
        1,
        (
            f"GET /api/auth/google/callback?code={secret_code}&state={secret_state} "
            f"reset_token={secret_reset} ticket={secret_ticket}"
        ),
        (),
        None,
    )
    record.fields = {
        "code": secret_code,
        "state": secret_state,
        "reset_token": secret_reset,
        "ticket": secret_ticket,
        "status": "ok",
    }
    line = render_log(record)
    for secret in (secret_code, secret_state, secret_reset, secret_ticket):
        assert secret not in line
    assert '"status": "ok"' in line


def test_present_trace_redacts_secrets_and_omits_prompts_and_raw_html() -> None:
    import json
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from uuid import UUID

    from app.presenters.frontend import present_tool_call, present_trace

    secret_bearer = "super-" "secret-bearer-token"
    secret_key = "sk-" + "live123456789secret"
    secret_query = "my-" "api-secret-value"
    raw_html = "<html><body><h1>Huge raw page HTML sentinel</h1></body></html>"
    prompt_sentinel = "SYSTEM_PROMPT_SECRET_SENTINEL"
    now = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)

    run = SimpleNamespace(
        id=UUID("00000000-0000-0000-0000-000000000077"),
        question=f"Check Authorization: Bearer {secret_bearer}",
        status="COMPLETED",
        current_phase="Completed",
        error_summary=f"failed with {secret_key}",
        configuration={"depth": "survey", "sources": "mixed", "budget": "standard"},
        llm_model=None,
        created_at=now,
        started_at=now,
        updated_at=now,
        completed_at=now,
        iteration_count=1,
        tool_call_count=2,
        final_report_id=None,
    )
    task = SimpleNamespace(
        id="research-1",
        task_type="research",
        title="Investigate WAL",
        question=f"Find docs using {secret_key}",
        dependencies=[],
        status="completed",
        assigned_worker="researcher",
        attempt_count=1,
        max_attempts=2,
        created_at=now,
        started_at=now,
        completed_at=now,
        output_json={
            "summary": f"Summary mentioning Bearer {secret_bearer}",
            "messages": [{"role": "system", "content": prompt_sentinel}],
        },
        error_json={"class": "permanent", "message": f"api_key={secret_query}"},
    )
    legacy_call = SimpleNamespace(
        id=UUID("00000000-0000-0000-0000-000000000101"),
        task_id="research-1",
        attempt=1,
        tool_name="fetch_page",
        status="committed",
        request_json={
            "payload": json.dumps(
                {"url": f"https://user:pass@example.org/page?api_key={secret_query}&q=wal"}
            )
        },
        response_json={"result": {"text": raw_html}},
        error_class=None,
        error_message=f"Authorization: Bearer {secret_bearer}",
        latency_ms=42,
        retry_count=0,
        cache_hits=1,
        policy_blocked=False,
        created_at=now,
        committed_at=now,
    )
    parsed_call = present_tool_call(legacy_call)
    assert parsed_call["url"] is not None
    assert "user:pass" not in str(parsed_call["url"])
    assert secret_query not in str(parsed_call["url"])
    assert "q=wal" in str(parsed_call["url"])

    trace = present_trace(run, [task], [legacy_call], [], [], [], None)
    serialized = json.dumps(trace)
    for forbidden in (secret_bearer, secret_key, secret_query, raw_html, prompt_sentinel, "user:pass"):
        assert forbidden not in serialized
