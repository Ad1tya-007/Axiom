"""API and pipeline coverage for seed URLs and uploaded documents."""

from __future__ import annotations

import asyncio
import io
import subprocess
import sys
import uuid
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.main import app
from app.orchestration.coordinator import plan_claimed, run_research
from app.persistence import session as session_module
from app.persistence.repositories import ResearchRepository
from app.persistence.session import get_sessionmaker
from tests.auth_helpers import authenticate_client

BACKEND = Path(__file__).resolve().parents[2]


def _upgrade() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


async def _close_pool() -> None:
    if session_module._shared is not None:
        await session_module._shared.kw["bind"].dispose()
        session_module._shared = None


def _make_pdf(text: str) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1"))
    stream_ref = writer._add_object(stream)
    page[NameObject("/Contents")] = stream_ref
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
    )
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_extract_upload_and_create_run_with_seeds() -> None:
    _upgrade()
    asyncio.run(_extract_and_create())


async def _extract_and_create() -> None:
    try:
        await _extract_and_create_body()
    finally:
        await _close_pool()


async def _extract_and_create_body() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        markdown = await client.post(
            "/api/runs/seed-documents/extract",
            files={"file": ("notes.md", b"# Seed note\nUploaded WAL notes.", "text/markdown")},
        )
        assert markdown.status_code == 200
        document = markdown.json()
        assert document["filename"] == "notes.md"
        assert "Uploaded WAL notes" in document["text"]

        pdf = await client.post(
            "/api/runs/seed-documents/extract",
            files={"file": ("paper.pdf", _make_pdf("Primary PDF notes"), "application/pdf")},
        )
        assert pdf.status_code == 200
        assert "Primary PDF notes" in pdf.json()["text"]

        rejected = await client.post(
            "/api/runs/seed-documents/extract",
            files={"file": ("payload.bin", b"nope", "application/octet-stream")},
        )
        assert rejected.status_code == 422

        created = await client.post(
            "/api/runs",
            json={
                "question": "How does Postgres replay a WAL record after a crash?",
                "config": {
                    "depth": "survey",
                    "sources": "mixed",
                    "budget": "standard",
                    "requirePlanApproval": True,
                    "seedUrls": ["https://example.org/docs/checkpoint-replay"],
                    "seedDocuments": [document],
                },
            },
        )
        assert created.status_code == 201
        body = created.json()
        assert body["config"]["seedUrls"] == ["https://example.org/docs/checkpoint-replay"]
        assert body["config"]["seedDocuments"][0]["filename"] == "notes.md"
        assert "text" not in body["config"]["seedDocuments"][0]
        run_id = body["id"]

        maker = get_sessionmaker()
        async with maker() as session:
            claimed = await ResearchRepository(session).claim_created(uuid.UUID(run_id))
            assert claimed is not None
            await plan_claimed(
                session,
                claimed.id,
                claimed.version,
                claimed.question,
                dict(claimed.configuration),
            )
        detail = await client.get(f"/api/runs/{run_id}")
        approval = detail.json()["approval"]
        assert approval["seedUrls"] == ["https://example.org/docs/checkpoint-replay"]
        assert approval["seedDocuments"][0]["id"] == document["id"]
        assert "text" not in approval["seedDocuments"][0]

        approved = await client.post(
            f"/api/runs/{run_id}/plan/approve",
            json={
                "note": "",
                "planSnapshotHash": approval.get("planSnapshotHash"),
                "seedUrls": ["https://example.org/docs/checkpoint-replay"],
                "seedDocuments": [
                    {
                        "id": document["id"],
                        "filename": document["filename"],
                        "mediaType": document["mediaType"],
                        "charCount": document["charCount"],
                    }
                ],
            },
        )
        assert approved.status_code == 200

        async with maker() as session:
            await run_research(session, uuid.UUID(run_id))
            repo = ResearchRepository(session)
            sources = await repo.list_sources(uuid.UUID(run_id))
            evidence = await repo.list_evidence(uuid.UUID(run_id))
            stored = await repo.get_run(uuid.UUID(run_id))
        seed_docs = [
            source
            for source in sources
            if source.fetch_status == "uploaded" and source.url.startswith("seed://document/")
        ]
        seed_urls = [
            source
            for source in sources
            if isinstance(source.metadata_json, dict) and source.metadata_json.get("seed_kind") == "url"
        ]
        assert seed_docs
        assert "Uploaded WAL notes" in seed_docs[0].excerpt
        assert seed_urls
        assert evidence
        assert stored.configuration["seedDocuments"][0]["text"]
        cited = {item.source_id for item in evidence}
        assert seed_docs[0].id in cited


def test_blocked_seed_url_is_fetched_once() -> None:
    _upgrade()
    asyncio.run(_blocked_seed_url_once())


async def _blocked_seed_url_once() -> None:
    try:
        await _blocked_seed_url_once_body()
    finally:
        await _close_pool()


async def _blocked_seed_url_once_body() -> None:
    transport = ASGITransport(app=app)
    blocked_url = "https://www.postgresql.org/docs/current/wal.html"
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await authenticate_client(client, role="admin")
        created = await client.post(
            "/api/runs",
            json={
                "question": "How does Postgres replay a WAL record after a crash?",
                "config": {
                    "depth": "survey",
                    "sources": "mixed",
                    "budget": "standard",
                    "requirePlanApproval": True,
                    "seedUrls": [blocked_url],
                },
            },
        )
        assert created.status_code == 201
        run_id = created.json()["id"]

        maker = get_sessionmaker()
        async with maker() as session:
            claimed = await ResearchRepository(session).claim_created(uuid.UUID(run_id))
            assert claimed is not None
            await plan_claimed(
                session,
                claimed.id,
                claimed.version,
                claimed.question,
                dict(claimed.configuration),
            )
        detail = await client.get(f"/api/runs/{run_id}")
        approval = detail.json()["approval"]
        approved = await client.post(
            f"/api/runs/{run_id}/plan/approve",
            json={
                "note": "",
                "planSnapshotHash": approval.get("planSnapshotHash"),
                "seedUrls": [blocked_url],
            },
        )
        assert approved.status_code == 200

        async with maker() as session:
            await run_research(session, uuid.UUID(run_id))
            repo = ResearchRepository(session)
            sources = await repo.list_sources(uuid.UUID(run_id))
            tool_calls = await repo.list_tool_calls(uuid.UUID(run_id))

        blocked_sources = [
            source
            for source in sources
            if source.url.rstrip("/") == blocked_url.rstrip("/")
            or (source.canonical_url or "").rstrip("/") == blocked_url.rstrip("/")
        ]
        assert blocked_sources
        assert blocked_sources[0].fetch_status == "blocked"
        seed_fetches = [
            call
            for call in tool_calls
            if call.tool_name == "fetch_page"
            and isinstance(call.request_json, dict)
            and str(call.request_json.get("url") or "").rstrip("/") == blocked_url.rstrip("/")
        ]
        assert len(seed_fetches) == 1
