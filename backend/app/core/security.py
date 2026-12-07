"""HTTP address checks used before a page fetch opens a connection."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit


class AddressBlocked(Exception):
    """The URL's scheme or resolved addresses are not allowed."""


def parse_http_url(url: str):
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise AddressBlocked("only http and https URLs are allowed")
    return parsed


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
