"""Seed URL normalization and uploaded PDF/Markdown extraction."""

from __future__ import annotations

import io

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.domain.schemas import CreateRunRequest, parse_run_config, public_run_configuration
from app.tools.seeds import (
    SeedDocumentError,
    extract_uploaded_seed_document,
    normalize_seed_urls,
    seed_document_url,
)


def _make_pdf(text: str, *, title: str | None = None) -> bytes:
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
    if title:
        writer.add_metadata({"/Title": title})
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_normalize_seed_urls_deduplicates_and_rejects_non_http() -> None:
    urls = normalize_seed_urls(
        [
            "https://Example.org/docs/wal/",
            "https://example.org/docs/wal",
            "https://arxiv.org/abs/1",
        ]
    )
    assert urls == ["https://example.org/docs/wal", "https://arxiv.org/abs/1"]
    with pytest.raises(ValueError, match="http or https"):
        normalize_seed_urls(["file:///etc/passwd"])


def test_extract_markdown_and_pdf_uploads() -> None:
    markdown = extract_uploaded_seed_document(
        filename="notes.md",
        media_type="text/markdown",
        data=b"# WAL replay\n\nPostgres replays WAL after a crash.\n",
    )
    assert markdown["filename"] == "notes.md"
    assert markdown["mediaType"] == "text/markdown"
    assert "WAL replay" in str(markdown["text"])
    assert markdown["charCount"] == len(str(markdown["text"]))

    pdf = extract_uploaded_seed_document(
        filename="paper.pdf",
        media_type="application/pdf",
        data=_make_pdf("Checkpoint replay notes", title="Replay paper"),
    )
    assert pdf["mediaType"] == "application/pdf"
    assert "Checkpoint replay notes" in str(pdf["text"])
    assert pdf["pageCount"] == 1


def test_extract_rejects_empty_and_unsupported_uploads() -> None:
    with pytest.raises(SeedDocumentError, match="empty"):
        extract_uploaded_seed_document(filename="notes.md", media_type="text/markdown", data=b"")
    with pytest.raises(SeedDocumentError, match="PDF or Markdown"):
        extract_uploaded_seed_document(
            filename="payload.bin",
            media_type="application/octet-stream",
            data=b"not a document",
        )


def test_create_run_accepts_seed_urls_and_documents() -> None:
    extracted = extract_uploaded_seed_document(
        filename="notes.md",
        media_type="text/markdown",
        data=b"# Seed\nGround this run on the uploaded note.",
    )
    request = CreateRunRequest.model_validate(
        {
            "question": "How does Postgres replay a WAL record?",
            "config": {
                "depth": "survey",
                "sources": "mixed",
                "budget": "tight",
                "seedUrls": ["https://example.org/docs/checkpoint-replay"],
                "seedDocuments": [extracted],
            },
        }
    )
    assert request.config.seed_urls == ["https://example.org/docs/checkpoint-replay"]
    assert request.config.seed_documents is not None
    stored = request.config.model_dump(by_alias=True, exclude_none=True)
    public = public_run_configuration(stored)
    assert "text" not in public["seedDocuments"][0]
    parsed = parse_run_config(stored)
    assert parsed.seed_documents is not None
    assert parsed.seed_documents[0].text
    assert seed_document_url(str(extracted["id"])).startswith("seed://document/")
