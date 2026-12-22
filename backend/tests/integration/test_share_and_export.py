"""Integration tests for revocable share links, auth isolation, and clean Markdown export."""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
import uuid
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.agents.critic import critique
from app.agents.synthesizer import write_report
from app.auth.rate_limit import auth_rate_limiter
from app.main import app
from app.orchestration.coordinator import plan_claimed, run_research
from app.persistence import session as session_module
from app.persistence.models import Report
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]
_CONFIG = {"depth": "survey", "sources": "primary", "budget": "standard"}
_RAW_CITE = re.compile(r"\{\{[^{}]+\}\}")


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def test_share_link_lifecycle_auth_isolation_and_resolved_export() -> None:
    _upgrade()
    auth_rate_limiter.reset()
    asyncio.run(_run(_share_and_export_flow()))


async def _run(coro) -> None:
    try:
        await coro
    finally:
        await _close_pool()


async def _create_completed_run(
    owner_id: uuid.UUID,
    question: str,
    *,
    exclude_first_source: bool = False,
) -> tuple[uuid.UUID, list[str]]:
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(
            question=question,
            configuration=_CONFIG,
            user_id=owner_id,
        )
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

    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        assert await repo.submit_for_approval(run_id) is not None
        sources = await repo.list_sources(run_id)
        excluded_ids: list[str] = []
        if exclude_first_source and len(sources) >= 2:
            excluded_ids = [str(sources[0].id)]
        await session.commit()
        await repo.approve_run(
            run_id,
            "Approved for external sharing.",
            excluded_source_ids=excluded_ids,
        )
        assert await write_report(session, run_id) is True
    return run_id, excluded_ids


async def _create_incomplete_run(owner_id: uuid.UUID, question: str) -> uuid.UUID:
    maker = get_sessionmaker()
    async with maker() as session:
        repo = ResearchRepository(session)
        run = await repo.create_run(
            question=question,
            configuration=_CONFIG,
            user_id=owner_id,
        )
        return run.id


async def _share_and_export_flow() -> None:
    transport = ASGITransport(app=app)
    owner_email = f"share-owner-{uuid.uuid4().hex[:8]}@example.test"
    other_email = f"share-other-{uuid.uuid4().hex[:8]}@example.test"
    admin_email = f"share-admin-{uuid.uuid4().hex[:8]}@example.test"

    async with (
        AsyncClient(transport=transport, base_url="http://test") as owner_client,
        AsyncClient(transport=transport, base_url="http://test") as other_client,
        AsyncClient(transport=transport, base_url="http://test") as admin_client,
        AsyncClient(transport=transport, base_url="http://test") as anon_client,
    ):
        owner = await authenticate_client(owner_client, email=owner_email, role="user")
        await authenticate_client(other_client, email=other_email, role="user")
        await authenticate_client(admin_client, email=admin_email, role="admin")

        run_id, excluded_source_ids = await _create_completed_run(
            owner.id,
            "How does Postgres replay a WAL record after a crash?",
            exclude_first_source=True,
        )
        incomplete_run_id = await _create_incomplete_run(
            owner.id,
            "Not yet completed run",
        )

        # 1. Incomplete run cannot be shared (409) and reports shareable=False.
        incomplete_status = await owner_client.get(f"/api/runs/{incomplete_run_id}/share")
        assert incomplete_status.status_code == 200
        assert incomplete_status.json() == {
            "runId": str(incomplete_run_id),
            "shareable": False,
            "active": False,
            "share": None,
        }
        incomplete_create = await owner_client.post(f"/api/runs/{incomplete_run_id}/share")
        assert incomplete_create.status_code == 409
        assert incomplete_create.json()["error"]["code"] == "report_not_ready"

        # 2. Auth isolation on share management + private report routes.
        assert (await anon_client.get(f"/api/runs/{run_id}/share")).status_code == 401
        assert (await anon_client.post(f"/api/runs/{run_id}/share")).status_code == 401
        assert (await anon_client.delete(f"/api/runs/{run_id}/share")).status_code == 401
        assert (await anon_client.get(f"/api/runs/{run_id}/report")).status_code == 401
        assert (await anon_client.get(f"/api/runs/{run_id}/report/download")).status_code == 401

        assert (await other_client.get(f"/api/runs/{run_id}/share")).status_code == 404
        assert (await other_client.post(f"/api/runs/{run_id}/share")).status_code == 404
        assert (await other_client.delete(f"/api/runs/{run_id}/share")).status_code == 404
        assert (await other_client.get(f"/api/runs/{run_id}/report")).status_code == 404

        # Cross-site CSRF check on mutating share endpoints.
        csrf_blocked = await owner_client.post(
            f"/api/runs/{run_id}/share",
            headers={"origin": "https://evil.example"},
        )
        assert csrf_blocked.status_code == 403

        # 3. Initial share status for completed run is inactive but shareable.
        initial = await owner_client.get(f"/api/runs/{run_id}/share")
        assert initial.status_code == 200
        assert initial.headers.get("cache-control") == "no-store"
        assert initial.json() == {
            "runId": str(run_id),
            "shareable": True,
            "active": False,
            "share": None,
        }

        # 4. Owner creates a high-entropy share token; second POST without rotate is idempotent.
        created = await owner_client.post(f"/api/runs/{run_id}/share")
        assert created.status_code == 201
        assert created.headers.get("cache-control") == "no-store"
        created_json = created.json()
        assert created_json["active"] is True
        assert created_json["shareable"] is True
        token_1 = created_json["share"]["token"]
        assert len(token_1) >= 40
        assert created_json["share"]["sharePath"] == f"/share/{token_1}"

        idempotent = await owner_client.post(f"/api/runs/{run_id}/share")
        assert idempotent.status_code == 200
        assert idempotent.json()["share"]["token"] == token_1

        # Admin can inspect the owner's share status too.
        admin_check = await admin_client.get(f"/api/runs/{run_id}/share")
        assert admin_check.status_code == 200
        assert admin_check.json()["share"]["token"] == token_1

        # 5. Public unauthenticated caller reads the sanitized shared report.
        shared_resp = await anon_client.get(f"/api/share/{token_1}")
        assert shared_resp.status_code == 200
        assert shared_resp.headers.get("cache-control") == "no-store"
        assert shared_resp.headers.get("x-robots-tag") == "noindex, nofollow"
        shared = shared_resp.json()

        assert shared["title"]
        assert shared["summary"]
        assert shared["question"] == "How does Postgres replay a WAL record after a crash?"
        assert shared["citationCoverage"]["cited"] > 0
        assert len(shared["sources"]) >= 1
        assert all("provenance" in src for src in shared["sources"])
        assert any(src["provenance"]["evidence"] for src in shared["sources"])
        assert shared["critic"] is not None
        assert shared["critic"]["verdictCounts"]["supported"] >= 1
        assert shared["approvalAudit"] is not None
        assert shared["approvalAudit"]["snapshotHash"]
        assert shared["approvalAudit"]["note"] == "Approved for external sharing."

        # Excluded source is NOT leaked into the shared report.
        returned_source_ids = {src["id"] for src in shared["sources"]}
        for excluded_id in excluded_source_ids:
            assert excluded_id not in returned_source_ids

        # Private account/user/session/run identifiers are strictly absent from the public payload.
        assert "runId" not in shared
        assert "userId" not in shared
        assert "user" not in shared
        assert "email" not in shared
        assert "session" not in shared
        assert "createdByUserId" not in shared
        serialized = json.dumps(shared)
        assert owner_email not in serialized
        assert str(owner.id) not in serialized
        assert str(run_id) not in serialized
        assert "untrusted_question" not in serialized

        # Private routes remain strictly protected even with a valid share link active.
        assert (await anon_client.get(f"/api/runs/{run_id}")).status_code == 401
        assert (await anon_client.get(f"/api/runs/{run_id}/trace")).status_code == 401

        # 6. Resolved Markdown export works identically on private and public download endpoints,
        # while internal DB storage & JSON report preserve {{source-uuid}} tokens.
        owner_download = await owner_client.get(f"/api/runs/{run_id}/report/download")
        public_download = await anon_client.get(f"/api/share/{token_1}/download")
        assert owner_download.status_code == 200
        assert public_download.status_code == 200
        assert "text/markdown" in owner_download.headers["content-type"]
        assert "text/markdown" in public_download.headers["content-type"]
        assert public_download.headers.get("cache-control") == "no-store"
        assert public_download.headers.get("x-robots-tag") == "noindex, nofollow"
        assert owner_download.text == public_download.text

        # No raw {{uuid}} tokens in exported Markdown; clean numbered links + References footer present.
        assert _RAW_CITE.findall(owner_download.text) == []
        assert "## References" in owner_download.text
        first_source = shared["sources"][0]
        assert f"[1]({first_source['url']})" in owner_download.text
        assert f"1. [{first_source['title']}]({first_source['url']})" in owner_download.text
        for excluded_id in excluded_source_ids:
            assert excluded_id not in owner_download.text

        # Stored DB report.markdown and JSON report still preserve {{source-uuid}} for UI rendering.
        owner_report = (await owner_client.get(f"/api/runs/{run_id}/report")).json()
        assert owner_report["critic"] is not None
        assert _RAW_CITE.search(owner_report["summary"]) is not None
        maker = get_sessionmaker()
        async with maker() as session:
            stored_run = await ResearchRepository(session).get_run(run_id)
            assert stored_run.final_report_id is not None
            stored_report = await session.get(Report, stored_run.final_report_id)
            assert stored_report is not None
            assert _RAW_CITE.search(stored_report.markdown) is not None

        # 7. Rotating the token invalidates token_1 immediately and activates token_2.
        rotated = await owner_client.post(f"/api/runs/{run_id}/share", json={"rotate": True})
        assert rotated.status_code == 201
        token_2 = rotated.json()["share"]["token"]
        assert token_2 != token_1
        assert (await anon_client.get(f"/api/share/{token_1}")).status_code == 404
        assert (await anon_client.get(f"/api/share/{token_1}/download")).status_code == 404
        assert (await anon_client.get(f"/api/share/{token_2}")).status_code == 200

        # 8. Revoking invalidates token_2 immediately; repeated DELETE is idempotent.
        revoked = await owner_client.delete(f"/api/runs/{run_id}/share")
        assert revoked.status_code == 200
        assert revoked.json()["active"] is False
        assert revoked.json()["revoked"] is True
        assert revoked.json()["revokedAt"] is not None

        assert (await anon_client.get(f"/api/share/{token_2}")).status_code == 404
        assert (await anon_client.get(f"/api/share/{token_2}/download")).status_code == 404

        revoked_again = await owner_client.delete(f"/api/runs/{run_id}/share")
        assert revoked_again.status_code == 200
        assert revoked_again.json()["revoked"] is False

        # Re-creating after revoke produces a third distinct token while old tokens stay 404.
        recreated = await admin_client.post(f"/api/runs/{run_id}/share")
        assert recreated.status_code == 201
        token_3 = recreated.json()["share"]["token"]
        assert token_3 not in {token_1, token_2}
        assert (await anon_client.get(f"/api/share/{token_3}")).status_code == 200
        assert (await anon_client.get(f"/api/share/{token_1}")).status_code == 404
        assert (await anon_client.get(f"/api/share/{token_2}")).status_code == 404

        # Unknown / malformed tokens always return 404.
        assert (await anon_client.get("/api/share/nonexistent-token-xyz")).status_code == 404
        assert (await anon_client.get("/api/share/nonexistent-token-xyz/download")).status_code == 404
