"""An approved demo run becomes a downloadable report."""

from __future__ import annotations

import asyncio
import re
import subprocess
import sys
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.agents.critic import critique
from app.agents.synthesizer import Draft, write_report
from app.main import app
from app.orchestration.coordinator import plan_claimed, run_research
from app.persistence import session as session_module
from app.persistence.models import Report, ResearchRun
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]
_CONFIG = {"depth": "survey", "sources": "primary", "budget": "standard"}
_TOKEN = re.compile(r"\{\{([^{}]+)\}\}")
_BLOCK_TYPES = {"paragraph", "heading", "list", "callout", "table"}


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def test_approved_demo_run_downloads_a_validated_report() -> None:
    _upgrade()
    asyncio.run(_report())


async def _report() -> None:
    try:
        await _report_body()
    finally:
        await _close_pool()


async def _report_body() -> None:
    run_id = await _approved("How does Postgres replay a WAL record after a crash?")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        missing = await client.get(f"/api/runs/{run_id}/report")
        assert missing.status_code == 404
        maker = get_sessionmaker()
        async with maker() as session:
            assert await write_report(session, run_id) is True
        detail = (await client.get(f"/api/runs/{run_id}")).json()
        assert detail["backendStatus"] == "COMPLETED"
        assert detail["hasReport"] is True
        assert isinstance(detail["durationMs"], int)
        report = (await client.get(f"/api/runs/{run_id}/report")).json()
        assert report["runId"] == str(run_id)
        assert set(report["citationCoverage"]) >= {"cited", "claims"}
        assert report["citationCoverage"]["cited"] > 0
        assert report["citationCoverage"]["cited"] <= report["citationCoverage"]["claims"]
        assert {block["type"] for block in report["blocks"]} <= _BLOCK_TYPES
        outline_headings = [
            (block.get("id"), block.get("text"))
            for block in report["blocks"]
            if block["type"] == "heading" and block.get("level") != 3
        ]
        assert outline_headings == [(item["id"], item["label"]) for item in report["outline"]]
        source_ids = {source["id"] for source in report["sources"]}
        tokens = _tokens(report)
        assert tokens
        assert tokens <= source_ids
        assert any("simulated" in line.lower() for line in report["limitations"])
        download = await client.get(f"/api/runs/{run_id}/report/download")
        assert download.status_code == 200
        assert "text/markdown" in download.headers["content-type"]
        disposition = download.headers["content-disposition"]
        assert f'filename="axiom-{run_id}.md"' in disposition
        assert report["title"] in download.text
        for item in report["outline"]:
            assert f"## {item['label']}" in download.text

    waiting = await _researched("A run that has not been approved")
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        assert (await client.get(f"/api/runs/{waiting}/report")).status_code == 404


def test_double_validation_failure_does_not_keep_a_report() -> None:
    _upgrade()
    asyncio.run(_failed())


async def _failed() -> None:
    try:
        await _failed_body()
    finally:
        await _close_pool()


async def _failed_body() -> None:
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(question="bad citations", configuration=_CONFIG)
        run_id = run.id
        async with session.begin():
            stored = await session.get(ResearchRun, run_id)
            assert stored is not None
            stored.status = "SYNTHESIZING"
            stored.current_phase = "Synthesizing"

        class _Bad:
            def __init__(self) -> None:
                self.calls = 0

            def complete_structured(self, schema: object, messages: object, *, fault: str | None = None) -> Draft:
                del schema, messages, fault
                self.calls += 1
                return Draft(
                    title="Bad",
                    summary="Bad",
                    markdown="A claim. {{does-not-exist}}",
                    blocks=[{"type": "paragraph", "text": "A claim. {{does-not-exist}}"}],
                    limitations=[],
                )

        provider = _Bad()
        assert await write_report(session, run_id, provider=provider) is False
        assert provider.calls == 2
        failed = await repo.get_run(run_id)
        assert failed.status == "FAILED"
        assert failed.final_report_id is None
        assert "citation validation" in (failed.error_summary or "")
        count = await session.scalar(select(func.count()).select_from(Report).where(Report.run_id == run_id))
        assert int(count or 0) == 0


async def _approved(question: str):
    run_id = await _researched(question)
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        assert await repo.submit_for_approval(run_id) is not None
        await repo.approve_run(run_id, "ok")
    return run_id


async def _researched(question: str):
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(question=question, configuration=_CONFIG)
        run_id = run.id
        claimed = await repo.claim_created(run_id)
        assert claimed is not None
        await plan_claimed(
            session,
            claimed.id,
            claimed.version,
            claimed.question,
            dict(claimed.configuration),
        )
        await run_research(session, run_id)
        await critique(session, run_id)
    return run_id


def _tokens(report: dict[str, object]) -> set[str]:
    texts = [str(report["summary"])]
    for block in report["blocks"]:
        assert isinstance(block, dict)
        for value in block.values():
            if isinstance(value, str):
                texts.append(value)
            elif isinstance(value, list):
                texts.extend(str(item) for item in value)
    found: set[str] = set()
    for text in texts:
        found.update(_TOKEN.findall(text))
    return found
