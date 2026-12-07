from app.domain.citations import check_citation

_URL = "https://example.org/docs/a"
_WHEN = "2026-12-07T00:00:00Z"


def _check(**overrides: object):
    payload = {
        "passage": "the real quote",
        "excerpt": "the real quote",
        "evidence_url": _URL,
        "source_url": _URL,
        "source_in_run": True,
        "content_hash": "abc",
        "retrieved_at": _WHEN,
    }
    payload.update(overrides)
    return check_citation(**payload)


def test_a_passage_outside_the_excerpt_is_unsupported() -> None:
    result = _check(passage="not in the excerpt")
    assert result.support_status == "unsupported"
    assert any("passage" in issue for issue in result.issues)


def test_a_matching_quote_is_supported() -> None:
    result = _check()
    assert result.support_status == "supported"
    assert result.issues == ()
    assert result.ok


def test_token_overlap_of_half_is_supported() -> None:
    result = _check(passage="alpha beta gamma delta", excerpt="alpha beta")
    assert result.support_status == "supported"


def test_a_mismatched_url_fails() -> None:
    result = _check(evidence_url="https://example.org/other")
    assert result.support_status == "unsupported"
    assert any("url" in issue for issue in result.issues)


def test_a_missing_hash_fails() -> None:
    result = _check(content_hash="")
    assert result.support_status == "unsupported"
    assert any("hash" in issue for issue in result.issues)
    assert result.ok is False
