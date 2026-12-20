"""Page fetch. Demo mode does not open sockets. Live fetches re-check every address."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import urljoin

import httpx

from app.agents.providers.demo import CORPUS
from app.core.config import get_settings
from app.core.security import (
    AddressBlocked,
    DomainPolicyBlocked,
    assert_addresses_allowed,
    assert_domain_allowed,
    default_resolve,
    parse_http_url,
)
from app.domain.budgets import ErrorClass

FetchStatus = Literal["ok", "blocked", "unsupported_type", "error"]
Resolver = Callable[[str, int], list[str]]
Transport = Callable[[str, float], "HttpResponse"]
_MAX_REDIRECTS = 3
_TIMEOUT_SECONDS = 10.0
MAX_EXTRACTED_TEXT_CHARS = 20_000
_SKIP_TAGS = frozenset(
    {"script", "style", "noscript", "template", "iframe", "svg", "object", "embed"}
)
_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
_HIDDEN_STYLE = re.compile(
    r"(?i)(?:display\s*:\s*none|visibility\s*:\s*hidden|"
    r"opacity\s*:\s*0(?:\.0+)?(?:\s*;|\s*$)|"
    r"font-size\s*:\s*0(?:px|em|rem|%)?(?:\s*;|\s*$))"
)
_INVISIBLE_TEXT = re.compile(r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")


@dataclass(frozen=True)
class HttpResponse:
    status_code: int
    headers: dict[str, str]
    body: bytes


@dataclass(frozen=True)
class FetchResult:
    url: str
    title: str
    canonical_url: str | None
    text: str
    content_hash: str
    fetch_status: FetchStatus
    error_class: ErrorClass | None
    simulated: bool
    policy_blocked: bool = False
    error_message: str | None = None


def _is_hidden_attrs(attrs: list[tuple[str, str | None]]) -> bool:
    for raw_key, raw_val in attrs:
        key = raw_key.lower()
        val = (raw_val or "").strip().lower()
        if key == "hidden":
            return True
        if key == "aria-hidden" and val == "true":
            return True
        if key == "style" and _HIDDEN_STYLE.search(val):
            return True
    return False


def _clean_extracted_text(parts: list[str], *, max_chars: int | None = None) -> str:
    joined = " ".join(part.strip() for part in parts if part.strip())
    cleaned = _INVISIBLE_TEXT.sub("", joined)
    cleaned = "".join(
        ch for ch in cleaned if ch in {"\n", "\t"} or unicodedata.category(ch)[0] != "C"
    )
    cleaned = " ".join(cleaned.split())
    if max_chars is not None and len(cleaned) > max_chars:
        return cleaned[:max_chars].rstrip()
    return cleaned


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_stack: list[str] = []
        self._in_title = False
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self.canonical: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower == "link" and not self._skip_stack:
            values = {key.lower(): value or "" for key, value in attrs}
            if "canonical" in values.get("rel", "").lower():
                self.canonical = values.get("href") or None
        if lower in _VOID_TAGS:
            return
        if self._skip_stack:
            self._skip_stack.append(lower)
            return
        if lower in _SKIP_TAGS or _is_hidden_attrs(attrs):
            self._skip_stack.append(lower)
            return
        if lower == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in _VOID_TAGS:
            return
        if self._skip_stack:
            if self._skip_stack[-1] == lower:
                self._skip_stack.pop()
            elif lower in self._skip_stack:
                while self._skip_stack and self._skip_stack[-1] != lower:
                    self._skip_stack.pop()
                if self._skip_stack:
                    self._skip_stack.pop()
            return
        if lower == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip_stack:
            return
        if self._in_title:
            self.title_parts.append(data)
        else:
            self.text_parts.append(data)


def extract_html(markup: str, *, max_chars: int = MAX_EXTRACTED_TEXT_CHARS) -> tuple[str, str | None, str]:
    parser = _TextExtractor()
    parser.feed(markup)
    parser.close()
    title = _clean_extracted_text(parser.title_parts, max_chars=500)
    text = _clean_extracted_text(parser.text_parts, max_chars=max_chars)
    return title, parser.canonical, text


def fetch_page(
    url: str,
    max_bytes: int = 500_000,
    *,
    demo_mode: bool | None = None,
    resolver: Resolver | None = None,
    transport: Transport | None = None,
    allowed_domains: Sequence[str] | None = None,
    blocked_domains: Sequence[str] | None = None,
) -> FetchResult:
    """Fetch a page, or return a fixture when demo mode is on."""

    simulated = get_settings().demo_mode if demo_mode is None else demo_mode
    try:
        assert_domain_allowed(
            url,
            allowed_domains=allowed_domains,
            blocked_domains=blocked_domains,
        )
    except DomainPolicyBlocked as exc:
        return _policy_blocked(url, str(exc), simulated=simulated)
    except AddressBlocked as exc:
        return _policy_blocked(url, str(exc), simulated=simulated)
    if simulated:
        return _demo_fetch(url)
    return _live_fetch(
        url,
        max_bytes,
        resolver or default_resolve,
        transport or _httpx_transport,
        allowed_domains=allowed_domains,
        blocked_domains=blocked_domains,
    )


def _demo_fetch(url: str) -> FetchResult:
    for document in CORPUS:
        if document.url == url:
            markup = document.html or f"<p>{document.text}</p>"
            title, canonical, text = extract_html(markup)
            return _ok(
                url,
                title or document.title,
                canonical or document.url,
                text or document.text,
                simulated=True,
            )
    return _blocked(url, simulated=True)


def _live_fetch(
    url: str,
    max_bytes: int,
    resolver: Resolver,
    transport: Transport,
    *,
    allowed_domains: Sequence[str] | None = None,
    blocked_domains: Sequence[str] | None = None,
) -> FetchResult:
    try:
        current = url
        for hop in range(_MAX_REDIRECTS + 1):
            assert_domain_allowed(
                current,
                allowed_domains=allowed_domains,
                blocked_domains=blocked_domains,
            )
            _guard(current, resolver)
            response = transport(current, _TIMEOUT_SECONDS)
            location = _redirect_target(current, response)
            if location is None:
                return _from_response(current, response, max_bytes)
            if hop == _MAX_REDIRECTS:
                return _error(url, "too many redirects", ErrorClass.PERMANENT)
            current = location
    except DomainPolicyBlocked as exc:
        return _policy_blocked(url, str(exc), simulated=False)
    except AddressBlocked as exc:
        return _policy_blocked(url, str(exc), simulated=False)
    except TimeoutError:
        return _error(url, "timeout", ErrorClass.TRANSIENT)
    except Exception:
        return _error(url, "fetch failed", ErrorClass.PERMANENT)
    return _error(url, "fetch failed", ErrorClass.PERMANENT)


def _guard(url: str, resolver: Resolver) -> None:
    parsed = parse_http_url(url)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    assert_addresses_allowed(resolver(host, port))
    assert_addresses_allowed(resolver(host, port))


def _redirect_target(url: str, response: HttpResponse) -> str | None:
    if response.status_code not in {301, 302, 303, 307, 308}:
        return None
    location = ""
    for key, value in response.headers.items():
        if key.lower() == "location":
            location = value
            break
    if not location:
        return None
    return urljoin(url, location)


def _from_response(url: str, response: HttpResponse, max_bytes: int) -> FetchResult:
    content_type = ""
    for key, value in response.headers.items():
        if key.lower() == "content-type":
            content_type = value.split(";", 1)[0].strip().lower()
            break
    if content_type not in {"text/html", "text/plain"}:
        return _status(url, "unsupported_type", ErrorClass.PERMANENT, simulated=False)
    body = response.body[:max_bytes].decode("utf-8", errors="replace")
    if content_type == "text/plain":
        return _ok(
            url,
            "",
            url,
            _clean_extracted_text([body], max_chars=MAX_EXTRACTED_TEXT_CHARS),
            simulated=False,
        )
    title, canonical, text = extract_html(body)
    return _ok(url, title, canonical or url, text, simulated=False)


def _httpx_transport(url: str, timeout: float) -> HttpResponse:
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        response = client.get(url)
    return HttpResponse(response.status_code, dict(response.headers), response.content)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _ok(url: str, title: str, canonical: str | None, text: str, *, simulated: bool) -> FetchResult:
    return FetchResult(
        url=url,
        title=title,
        canonical_url=canonical,
        text=text,
        content_hash=_hash(text),
        fetch_status="ok",
        error_class=None,
        simulated=simulated,
    )


def _blocked(url: str, *, simulated: bool) -> FetchResult:
    return _status(url, "blocked", ErrorClass.PERMANENT, simulated=simulated)


def _policy_blocked(url: str, message: str, *, simulated: bool) -> FetchResult:
    return FetchResult(
        url=url,
        title="",
        canonical_url=None,
        text="",
        content_hash=_hash(""),
        fetch_status="blocked",
        error_class=ErrorClass.PERMANENT,
        simulated=simulated,
        policy_blocked=True,
        error_message=message,
    )


def _error(url: str, _message: str, error_class: ErrorClass) -> FetchResult:
    return _status(url, "error", error_class, simulated=False)


def _status(url: str, status: FetchStatus, error_class: ErrorClass, *, simulated: bool) -> FetchResult:
    return FetchResult(
        url=url,
        title="",
        canonical_url=None,
        text="",
        content_hash=_hash(""),
        fetch_status=status,
        error_class=error_class,
        simulated=simulated,
    )
