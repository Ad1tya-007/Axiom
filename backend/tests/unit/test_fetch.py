from __future__ import annotations

import io

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.domain.budgets import ErrorClass
from app.tools.fetch import (
    HttpResponse,
    PdfExtractionError,
    extract_pdf,
    fetch_page,
)

FIXTURE_URL = "https://example.org/docs/checkpoint-replay"


def _make_pdf(
    pages: list[str],
    *,
    title: str | None = None,
    password: str | None = None,
) -> bytes:
    """Build a valid multi-page PDF with Helvetica text streams using pypdf."""

    writer = PdfWriter()
    for text in pages:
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
    if title is not None:
        writer.add_metadata({"/Title": title})
    if password is not None:
        writer.encrypt(password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_demo_fixture_is_stable_and_strips_script() -> None:
    first = fetch_page(FIXTURE_URL, demo_mode=True)
    second = fetch_page(FIXTURE_URL, demo_mode=True)
    assert first.fetch_status == "ok"
    assert first.simulated is True
    assert first.title == "Checkpoint replay after a worker dies"
    assert first.canonical_url == FIXTURE_URL
    assert first.text
    assert "<script>" not in first.text
    assert "alert(1)" not in first.text
    assert first.content_hash == second.content_hash
    assert len(first.content_hash) == 64


def test_demo_unknown_host_is_blocked_without_a_resolver() -> None:
    def resolver(_host: str, _port: int) -> list[str]:
        raise AssertionError("demo mode must not resolve")

    result = fetch_page(
        "https://evil.example/secret",
        demo_mode=True,
        resolver=resolver,
    )
    assert result.fetch_status == "blocked"
    assert result.error_class is ErrorClass.PERMANENT
    assert result.simulated is True


def test_unsupported_content_type_is_permanent() -> None:
    def resolver(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34"]

    def transport(_url: str, _timeout: float) -> HttpResponse:
        return HttpResponse(200, {"content-type": "application/octet-stream"}, b"\x00\x01\x02")

    result = fetch_page(
        "http://allowed.example/blob.bin",
        demo_mode=False,
        resolver=resolver,
        transport=transport,
    )
    assert result.fetch_status == "unsupported_type"
    assert result.error_class is ErrorClass.PERMANENT


def test_fetch_page_extracts_valid_pdf_primary_source() -> None:
    pdf_bytes = _make_pdf(
        [
            "PostgreSQL writes WAL records before dirty data pages reach disk.",
            "During crash recovery redo starts at the latest checkpoint LSN.",
        ],
        title="Postgres WAL Recovery Paper",
    )

    def resolver(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34"]

    def transport(_url: str, _timeout: float) -> HttpResponse:
        return HttpResponse(200, {"Content-Type": "application/pdf; charset=binary"}, pdf_bytes)

    result = fetch_page(
        "https://arxiv.org/pdf/2501.00001.pdf",
        demo_mode=False,
        resolver=resolver,
        transport=transport,
    )
    assert result.fetch_status == "ok"
    assert result.error_class is None
    assert result.simulated is False
    assert result.title == "Postgres WAL Recovery Paper"
    assert result.canonical_url == "https://arxiv.org/pdf/2501.00001.pdf"
    assert "WAL records" in result.text
    assert "checkpoint LSN" in result.text
    assert len(result.content_hash) == 64


def test_fetch_page_handles_corrupt_pdf_as_permanent_error() -> None:
    def resolver(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34"]

    def transport(_url: str, _timeout: float) -> HttpResponse:
        return HttpResponse(200, {"content-type": "application/pdf"}, b"%PDF-1.4\ncorrupt-body")

    result = fetch_page(
        "https://allowed.example/broken.pdf",
        demo_mode=False,
        resolver=resolver,
        transport=transport,
    )
    assert result.fetch_status == "error"
    assert result.error_class is ErrorClass.PERMANENT
    assert result.error_message


def test_extract_pdf_enforces_page_char_byte_and_encryption_bounds() -> None:
    multi = _make_pdf([f"Page {i} content token-{i}" for i in range(1, 6)])
    title, text, page_count = extract_pdf(multi, max_pages=2, max_chars=40)
    assert title == ""
    assert page_count == 5
    assert "Page 1" in text
    assert "Page 3" not in text
    assert len(text) <= 40

    with pytest.raises(PdfExtractionError, match="limit"):
        extract_pdf(multi, max_bytes=32)

    encrypted = _make_pdf(["Secret report text"], password="top-secret-password")
    with pytest.raises(PdfExtractionError, match="[Ee]ncrypted"):
        extract_pdf(encrypted)

    blank_writer = PdfWriter()
    blank_writer.add_blank_page(width=612, height=792)
    blank_buf = io.BytesIO()
    blank_writer.write(blank_buf)
    with pytest.raises(PdfExtractionError, match="no extractable text"):
        extract_pdf(blank_buf.getvalue())


def test_fetch_page_extracts_markdown_title_and_text() -> None:
    def resolver(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34"]

    def transport(_url: str, _timeout: float) -> HttpResponse:
        body = b"# Replication Guide\n\nSynchronous replication waits for standby flush.\n"
        return HttpResponse(200, {"content-type": "text/markdown; charset=utf-8"}, body)

    result = fetch_page(
        "https://docs.example.org/replication.md",
        demo_mode=False,
        resolver=resolver,
        transport=transport,
    )
    assert result.fetch_status == "ok"
    assert result.title == "Replication Guide"
    assert "Synchronous replication" in result.text
