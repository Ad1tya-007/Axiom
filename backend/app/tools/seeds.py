"""Seed URL and uploaded-document helpers. Extraction stays bounded and local."""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from urllib.parse import urlsplit

MAX_SEED_URLS = 10
MAX_SEED_DOCUMENTS = 5
MAX_SEED_UPLOAD_BYTES = 5_000_000
MAX_SEED_TEXT_CHARS = 20_000
SEED_DOCUMENT_SCHEME = "seed"
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_PDF_TYPES = frozenset({"application/pdf", "application/x-pdf"})
_MARKDOWN_TYPES = frozenset({"text/markdown", "text/x-markdown", "text/plain"})
_PDF_SUFFIXES = frozenset({".pdf"})
_MARKDOWN_SUFFIXES = frozenset({".md", ".markdown", ".txt"})


class SeedDocumentError(ValueError):
    """An uploaded seed document could not be accepted."""


def seed_document_url(doc_id: str) -> str:
    return f"{SEED_DOCUMENT_SCHEME}://document/{doc_id}"


def is_seed_document_url(url: str) -> bool:
    parsed = urlsplit(url.strip())
    return parsed.scheme == SEED_DOCUMENT_SCHEME and parsed.netloc == "document" and bool(parsed.path.strip("/"))


def normalize_seed_url(url: str) -> str:
    raw = url.strip()
    if len(raw) > 2000:
        raise ValueError("seed URL must be at most 2000 characters")
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("seed URL must be an http or https URL")
    path = parsed.path.rstrip("/")
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{path}{query}"


def normalize_seed_urls(urls: list[str] | None) -> list[str]:
    if not urls:
        return []
    if len(urls) > MAX_SEED_URLS:
        raise ValueError(f"at most {MAX_SEED_URLS} seed URLs are allowed")
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in urls:
        normalized = normalize_seed_url(str(item))
        key = normalized.rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(normalized)
    return cleaned


def sanitize_seed_filename(filename: str) -> str:
    name = Path(filename.replace("\\", "/")).name.strip()
    if not name or name in {".", ".."}:
        raise SeedDocumentError("Uploaded file needs a filename.")
    return name[:255]


def new_seed_document_id() -> str:
    return uuid.uuid4().hex


def require_seed_document_id(value: str) -> str:
    cleaned = value.strip()
    if not _SAFE_ID.fullmatch(cleaned):
        raise ValueError("seed document id is invalid")
    return cleaned


def _kind_for_upload(filename: str, media_type: str, data: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    lowered = media_type.split(";", 1)[0].strip().lower()
    if data.startswith(b"%PDF-") or lowered in _PDF_TYPES or suffix in _PDF_SUFFIXES:
        return "pdf"
    if lowered in _MARKDOWN_TYPES or suffix in _MARKDOWN_SUFFIXES:
        return "markdown"
    raise SeedDocumentError("Upload a PDF or Markdown document.")


def extract_uploaded_seed_document(
    *,
    filename: str,
    media_type: str,
    data: bytes,
) -> dict[str, object]:
    """Extract bounded text from an uploaded PDF or Markdown/plain-text file."""

    safe_name = sanitize_seed_filename(filename)
    if not data:
        raise SeedDocumentError("Uploaded file is empty.")
    if len(data) > MAX_SEED_UPLOAD_BYTES:
        raise SeedDocumentError(f"Uploaded file exceeds the {MAX_SEED_UPLOAD_BYTES}-byte limit.")
    from app.tools.fetch import PdfExtractionError, extract_markdown_title, extract_pdf

    kind = _kind_for_upload(safe_name, media_type, data)
    page_count: int | None = None
    if kind == "pdf":
        try:
            title, text, page_count = extract_pdf(
                data,
                max_bytes=MAX_SEED_UPLOAD_BYTES,
                max_chars=MAX_SEED_TEXT_CHARS,
            )
        except PdfExtractionError as exc:
            raise SeedDocumentError(str(exc)) from exc
        resolved_type = "application/pdf"
        resolved_title = title or Path(safe_name).stem
    else:
        try:
            decoded = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise SeedDocumentError("Markdown uploads must be valid UTF-8.") from exc
        text = " ".join(decoded.split())
        if len(text) > MAX_SEED_TEXT_CHARS:
            text = text[:MAX_SEED_TEXT_CHARS].rstrip()
        if not text:
            raise SeedDocumentError("Uploaded document contains no extractable text.")
        resolved_type = "text/markdown" if Path(safe_name).suffix.lower() in {".md", ".markdown"} else "text/plain"
        resolved_title = extract_markdown_title(decoded) or Path(safe_name).stem
    return {
        "id": new_seed_document_id(),
        "filename": safe_name,
        "mediaType": resolved_type,
        "charCount": len(text),
        "pageCount": page_count,
        "title": resolved_title[:500],
        "text": text,
    }


def public_seed_document(document: dict[str, object]) -> dict[str, object]:
    return {
        key: document[key]
        for key in ("id", "filename", "mediaType", "charCount", "pageCount", "title")
        if key in document and document[key] is not None
    }
