from app.domain.budgets import ErrorClass
from app.tools.fetch import fetch_page

FIXTURE_URL = "https://example.org/docs/checkpoint-replay"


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
    from app.tools.fetch import HttpResponse

    def resolver(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34"]

    def transport(_url: str, _timeout: float) -> HttpResponse:
        return HttpResponse(200, {"content-type": "application/pdf"}, b"%PDF")

    result = fetch_page(
        "http://allowed.example/file.pdf",
        demo_mode=False,
        resolver=resolver,
        transport=transport,
    )
    assert result.fetch_status == "unsupported_type"
    assert result.error_class is ErrorClass.PERMANENT
