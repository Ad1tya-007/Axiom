import pytest

from app.core.security import DomainPolicyBlocked, assert_domain_allowed, is_blocked_ip, is_domain_allowed, normalize_domains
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


def test_domain_policy_allowlist_blocklist_and_precedence() -> None:
    assert normalize_domains(["HTTPS://Docs.Example.ORG/path", "example.org."]) == [
        "docs.example.org",
        "example.org",
    ]
    assert is_domain_allowed("https://docs.postgresql.org/current", allowed_domains=["postgresql.org"])
    assert not is_domain_allowed("https://evilpostgresql.org/page", allowed_domains=["postgresql.org"])
    assert not is_domain_allowed(
        "https://blog.postgresql.org/post",
        allowed_domains=["postgresql.org"],
        blocked_domains=["blog.postgresql.org"],
    )
    with pytest.raises(DomainPolicyBlocked):
        assert_domain_allowed("https://medium.com/post", blocked_domains=["medium.com"])


def test_fetch_page_blocks_disallowed_domain_and_redirect_hop() -> None:
    calls = {"transport": 0}

    def public_resolver(_host: str, _port: int) -> list[str]:
        return [PUBLIC]

    def transport(url: str, _timeout: float) -> HttpResponse:
        calls["transport"] += 1
        if url.startswith("https://allowed.example/"):
            return HttpResponse(302, {"location": "https://blocked.example/secret"}, b"")
        raise AssertionError("disallowed URL must not be fetched")

    blocked = fetch_page(
        "https://blocked.example/page",
        demo_mode=False,
        resolver=public_resolver,
        transport=transport,
        allowed_domains=["allowed.example"],
    )
    assert blocked.fetch_status == "blocked"
    assert blocked.policy_blocked is True
    assert blocked.error_class is ErrorClass.PERMANENT
    assert calls["transport"] == 0

    redirected = fetch_page(
        "https://allowed.example/start",
        demo_mode=False,
        resolver=public_resolver,
        transport=transport,
        allowed_domains=["allowed.example"],
    )
    assert redirected.fetch_status == "blocked"
    assert redirected.policy_blocked is True
    assert redirected.error_class is ErrorClass.PERMANENT
    assert calls["transport"] == 1

