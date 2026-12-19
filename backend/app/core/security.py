"""HTTP address and domain policy checks used before a page fetch opens a connection."""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Sequence
from urllib.parse import urlsplit

_HOST_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_MAX_DOMAINS = 50


class AddressBlocked(Exception):
    """The URL's scheme or resolved addresses are not allowed."""


class DomainPolicyBlocked(AddressBlocked):
    """The URL's hostname violates the run's configured domain allowlist or blocklist."""


def parse_http_url(url: str):
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise AddressBlocked("only http and https URLs are allowed")
    return parsed


def normalize_domains(domains: Sequence[str] | None) -> list[str]:
    """Normalize and validate user-supplied domain rules into unique lowercase hostnames."""

    if not domains:
        return []
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in domains:
        if not isinstance(raw, str):
            raise ValueError("domain entries must be strings")
        candidate = raw.strip().lower()
        if not candidate:
            continue
        if "://" in candidate:
            parsed = urlsplit(candidate)
            candidate = (parsed.hostname or "").lower()
        else:
            candidate = candidate.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
            if ":" in candidate and not candidate.startswith("["):
                candidate = candidate.split(":", 1)[0]
        if candidate.startswith("*."):
            candidate = candidate[2:]
        candidate = candidate.strip(".")
        if not candidate or len(candidate) > 253:
            raise ValueError(f"invalid domain rule: {raw!r}")
        labels = candidate.split(".")
        if any(not _HOST_LABEL.fullmatch(label) for label in labels):
            raise ValueError(f"invalid domain rule: {raw!r}")
        if candidate not in seen:
            seen.add(candidate)
            cleaned.append(candidate)
    if len(cleaned) > _MAX_DOMAINS:
        raise ValueError(f"at most {_MAX_DOMAINS} domain rules are allowed")
    return cleaned


def _host_matches(host: str, rule: str) -> bool:
    normalized_host = host.rstrip(".").lower()
    normalized_rule = rule.rstrip(".").lower()
    return normalized_host == normalized_rule or normalized_host.endswith(f".{normalized_rule}")


def is_domain_allowed(
    url: str,
    *,
    allowed_domains: Sequence[str] | None = None,
    blocked_domains: Sequence[str] | None = None,
) -> bool:
    try:
        assert_domain_allowed(
            url,
            allowed_domains=allowed_domains,
            blocked_domains=blocked_domains,
        )
    except AddressBlocked:
        return False
    return True


def assert_domain_allowed(
    url: str,
    *,
    allowed_domains: Sequence[str] | None = None,
    blocked_domains: Sequence[str] | None = None,
) -> None:
    """Enforce run-configured domain allowlist and blocklist (blocklist takes precedence)."""

    if not allowed_domains and not blocked_domains:
        return
    parsed = parse_http_url(url)
    host = (parsed.hostname or "").rstrip(".").lower()
    if blocked_domains:
        for rule in blocked_domains:
            if _host_matches(host, rule):
                raise DomainPolicyBlocked(f"Domain '{host}' is blocked by run policy.")
    if allowed_domains:
        if not any(_host_matches(host, rule) for rule in allowed_domains):
            raise DomainPolicyBlocked(f"Domain '{host}' is not in the run's allowed domains.")


def is_blocked_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return True
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    return (
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
        or address.is_unspecified
    )


def assert_addresses_allowed(addresses: list[str]) -> None:
    if not addresses or any(is_blocked_ip(item) for item in addresses):
        raise AddressBlocked("resolved address is not allowed")


def default_resolve(host: str, port: int) -> list[str]:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return [host]
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses: list[str] = []
    for info in infos:
        ip = info[4][0]
        if ip not in addresses:
            addresses.append(ip)
    return addresses
