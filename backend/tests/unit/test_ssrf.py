import pytest

from app.core.security import is_blocked_ip
from app.domain.budgets import ErrorClass
from app.tools.fetch import HttpResponse, fetch_page

PUBLIC = "93.184.216.34"


def _resolve_public(host: str, _port: int) -> list[str]:
    if host in {"127.0.0.1", "::1", "localhost"}:
        return ["127.0.0.1"]
    try:
        if is_blocked_ip(host):
            return [host]
    except Exception:
        pass
    return [PUBLIC]


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://localhost/",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.1/",
        "http://192.168.1.1/",
        "http://[::1]/",
        "file:///etc/passwd",
    ],
)
def test_blocked_targets(url: str) -> None:
    calls = {"transport": 0}

    def transport(_url: str, _timeout: float) -> HttpResponse:
        calls["transport"] += 1
        raise AssertionError("blocked URL must not be fetched")

    result = fetch_page(url, demo_mode=False, resolver=_resolve_public, transport=transport)
    assert result.fetch_status == "blocked"
    assert result.error_class is ErrorClass.PERMANENT
    assert calls["transport"] == 0


def test_redirect_to_loopback_is_blocked() -> None:
    def resolver(host: str, _port: int) -> list[str]:
        if host == "127.0.0.1":
            return ["127.0.0.1"]
        return [PUBLIC]

    def transport(url: str, _timeout: float) -> HttpResponse:
        assert url.startswith("http://allowed.example/")
        return HttpResponse(302, {"location": "http://127.0.0.1/secret"}, b"")

    result = fetch_page(
        "http://allowed.example/start",
        demo_mode=False,
        resolver=resolver,
        transport=transport,
    )
    assert result.fetch_status == "blocked"
    assert result.error_class is ErrorClass.PERMANENT


def test_dns_rebinding_blocks_the_second_resolution() -> None:
    calls = {"n": 0, "transport": 0}

    def resolver(_host: str, _port: int) -> list[str]:
        calls["n"] += 1
        if calls["n"] == 1:
            return [PUBLIC]
        return ["127.0.0.1"]

    def transport(_url: str, _timeout: float) -> HttpResponse:
        calls["transport"] += 1
        raise AssertionError("rebinding must be blocked before connect")

    result = fetch_page(
        "http://example.test/secret",
        demo_mode=False,
        resolver=resolver,
        transport=transport,
    )
    assert result.fetch_status == "blocked"
    assert result.error_class is ErrorClass.PERMANENT
    assert calls["transport"] == 0
    assert calls["n"] >= 2
