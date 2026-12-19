"""A live report JSON object must not escape synthesis as an uncaught KeyError."""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from app.agents.providers.live_llm import LiveLlm, ProviderCallError
from app.agents.synthesizer import compose_draft
from app.core.config import load_settings
from app.domain.citations import ReportValidationError

_KEY = "sk-test-not-real"
_SOURCE = "11111111-1111-4111-8111-111111111111"


class _Source:
    def __init__(self) -> None:
        self.id = _SOURCE


class _Evidence:
    def __init__(self) -> None:
        self.source_id = _SOURCE
        self.support_status = "supported"
        self.passage = "Agents can improve accuracy."


def _settings() -> object:
    return load_settings(
        {
            "AXIOM_DEMO_MODE": "false",
            "LLM_API_KEY": _KEY,
            "SEARCH_API_KEY": "tvly-test-not-real",
            "LLM_PROVIDER": "openai",
            "SEARCH_PROVIDER": "tavily",
            "LLM_MODEL": "gpt-4o-mini",
        }
    )


def _cite(source_id: str) -> str:
    return "{{" + source_id + "}}"


def _valid_report() -> dict[str, object]:
    mark = _cite(_SOURCE)
    paragraph = f"Agents can improve accuracy on hard tasks. {mark}"
    return {
        "title": "Multi-agent trade-offs",
        "summary": paragraph,
        "markdown": f"# Multi-agent trade-offs\n\n{paragraph}\n",
        "blocks": [
            {"type": "heading", "text": "Executive summary"},
            {"type": "paragraph", "content": paragraph},
        ],
        "limitations": [],
    }


def _openai(payloads: list[object]) -> tuple[LiveLlm, dict[str, int]]:
    bodies = [item if isinstance(item, str) else json.dumps(item) for item in payloads]
    state = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        assert request.url.host == "api.openai.com"
        assert _KEY.encode() not in request.content
        index = min(state["calls"] - 1, len(bodies) - 1)
        return httpx.Response(200, json={"choices": [{"message": {"content": bodies[index]}}]})

    return LiveLlm(_settings(), transport=httpx.MockTransport(handler)), state


def test_incomplete_live_json_is_repaired_into_a_cited_report() -> None:
    """gpt-4o-mini often omits blocks. That used to raise KeyError and never repair."""

    provider, state = _openai(
        [
            {"title": "Trade-offs", "summary": "See below."},
            _valid_report(),
        ]
    )
    draft = compose_draft(
        provider,
        evidence=[_Evidence()],
        sources=[_Source()],
        issues=[],
        simulated=False,
    )
    assert state["calls"] == 2
    assert _SOURCE in draft.markdown
    assert any(_SOURCE in str(block.get("text", "")) for block in draft.blocks)


def _sections_report() -> dict[str, object]:
    mark = _cite(_SOURCE)
    return {
        "title": "Autonomy and compounding error",
        "summary": "Increasing autonomy does not reliably improve performance.",
        "sections": [
            {
                "id": "findings",
                "heading": "Findings",
                "content": f"Single-agent gains often track extra inference-time compute. {mark}",
            },
            {
                "id": "conflict",
                "title": "Contradictory findings",
                "paragraphs": [f"Some fixed-role multi-agent setups still help. {mark}"],
            },
            {
                "heading": "Open research problems",
                "text": "How to separate reasoning gains from extra compute is open.",
            },
        ],
        "limitations": ["The evidence is uneven across tasks."],
    }


def test_sectioned_live_report_keeps_citations_in_the_body() -> None:
    """A complex answer often arrives as sections, which the schema used to drop."""

    provider, state = _openai([_sections_report()])
    draft = compose_draft(
        provider,
        evidence=[_Evidence()],
        sources=[_Source()],
        issues=[],
        simulated=False,
    )
    assert state["calls"] == 1
    assert _SOURCE in draft.markdown
    assert any(_SOURCE in str(block.get("text", "")) for block in draft.blocks)
    assert any(block.get("text") == "Findings" for block in draft.blocks)


def test_body_string_and_block_map_are_accepted() -> None:
    mark = _cite(_SOURCE)
    prose = f"Hierarchical setups add cost without a reliable accuracy gain. {mark}"
    provider, state = _openai(
        [
            {
                "title": "Autonomy",
                "summary": "See the body.",
                "body": prose,
            }
        ]
    )
    draft = compose_draft(
        provider,
        evidence=[_Evidence()],
        sources=[_Source()],
        issues=[],
        simulated=False,
    )
    assert state["calls"] == 1
    assert _SOURCE in draft.markdown

    mapped, mapped_state = _openai(
        [
            {
                "title": "Autonomy",
                "summary": "Mapped.",
                "blocks": {"findings": prose},
            }
        ]
    )
    mapped_draft = compose_draft(
        mapped,
        evidence=[_Evidence()],
        sources=[_Source()],
        issues=[],
        simulated=False,
    )
    assert mapped_state["calls"] == 1
    assert _SOURCE in mapped_draft.markdown


def test_callout_with_only_text_gets_body_title_and_tone() -> None:
    """Models often emit callouts as {type, text}; the UI reads body/title/tone."""

    mark = _cite(_SOURCE)
    prose = f"Qualitative metrics belong next to completion rates. {mark}"
    provider, state = _openai(
        [
            {
                "title": "Multi-agent evaluation",
                "summary": prose,
                "blocks": [
                    {"type": "heading", "text": "Beyond Task-Based Metrics"},
                    {"type": "callout", "text": prose},
                ],
                "limitations": [],
            }
        ]
    )
    draft = compose_draft(
        provider,
        evidence=[_Evidence()],
        sources=[_Source()],
        issues=[],
        simulated=False,
    )
    assert state["calls"] == 1
    callout = next(block for block in draft.blocks if block.get("type") == "callout")
    assert callout.get("body") == prose
    assert callout.get("title") == "Note"
    assert callout.get("tone") == "findings"
    assert "text" not in callout
    headings = [block for block in draft.blocks if block.get("type") == "heading"]
    assert any(
        block.get("text") == "Beyond Task-Based Metrics"
        and block.get("id") == "beyond-task-based-metrics"
        for block in headings
    )
    assert [
        block.get("id") for block in headings if block.get("level") != 3
    ] == ["summary", "findings", "evidence", "conflict", "limits", "sources"]


def test_bad_citation_in_sections_is_still_rejected() -> None:
    mark = _cite("does-not-exist")
    payload = {
        "title": "Autonomy",
        "summary": "Cited badly.",
        "sections": [{"heading": "Findings", "content": f"A claim. {mark}"}],
        "limitations": [],
    }
    provider, state = _openai([payload, payload])
    with pytest.raises(ReportValidationError, match="unknown citation") as raised:
        compose_draft(
            provider,
            evidence=[_Evidence()],
            sources=[_Source()],
            issues=[],
            simulated=False,
        )
    assert state["calls"] == 2
    message = str(raised.value)
    assert "input_value" not in message
    assert "missing the body" not in message


def test_two_incomplete_live_reports_stop_without_the_raw_document() -> None:
    provider, state = _openai(
        [
            {"title": "Trade-offs", "summary": "See below."},
            {"title": "Still incomplete", "summary": "No body."},
        ]
    )
    with pytest.raises(ReportValidationError, match="missing the body") as raised:
        compose_draft(
            provider,
            evidence=[_Evidence()],
            sources=[_Source()],
            issues=[],
            simulated=False,
        )
    assert state["calls"] == 2
    message = str(raised.value)
    assert "input_value" not in message
    assert _KEY not in message
    assert "Trade-offs" not in message


def test_live_llm_default_and_env_timeouts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
    seen: list[object] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.extensions.get("timeout"))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    default_llm = LiveLlm(_settings(), transport=httpx.MockTransport(handler))
    assert default_llm.timeout.read == 120.0
    assert default_llm.timeout.connect == 15.0
    default_llm.complete_structured(dict, [{"role": "user", "content": "hi"}])
    assert seen[-1] == {"connect": 15.0, "read": 120.0, "write": 120.0, "pool": 120.0}

    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "180")
    custom_llm = LiveLlm(_settings(), transport=httpx.MockTransport(handler))
    assert custom_llm.timeout.read == 180.0
    assert custom_llm.timeout.connect == 15.0

    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "10")
    short_llm = LiveLlm(_settings(), transport=httpx.MockTransport(handler))
    assert short_llm.timeout.read == 10.0
    assert short_llm.timeout.connect == 10.0

    for bad in ("not-a-number", "0", "-5", "nan", "inf"):
        monkeypatch.setenv("LLM_TIMEOUT_SECONDS", bad)
        fallback_llm = LiveLlm(_settings(), transport=httpx.MockTransport(handler))
        assert fallback_llm.timeout.read == 120.0
        assert fallback_llm.timeout.connect == 15.0


def test_live_llm_empty_read_timeout_raises_clear_redacted_error(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)

    def timeout_empty(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("", request=request)

    llm = LiveLlm(_settings(), transport=httpx.MockTransport(timeout_empty))
    with caplog.at_level(logging.INFO, logger="axiom.providers"):
        with pytest.raises(ProviderCallError) as caught:
            llm.complete_structured(dict, [{"role": "user", "content": "hi"}])
    assert str(caught.value) == "openai request timed out after 120s"
    assert _KEY not in str(caught.value)
    assert _KEY not in caplog.text
    assert '"status": "error"' in caplog.text

    def timeout_with_secret(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout(
            f"proxy error {_KEY} Authorization: Bearer {_KEY}",
            request=request,
        )

    secret_llm = LiveLlm(_settings(), transport=httpx.MockTransport(timeout_with_secret))
    with pytest.raises(ProviderCallError) as caught_secret:
        secret_llm.complete_structured(dict, [{"role": "user", "content": "hi"}])
    message = str(caught_secret.value)
    assert message.startswith("openai request timed out after 120s:")
    assert "[redacted]" in message
    assert _KEY not in message
    assert "Bearer" not in message

    def connect_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("", request=request)

    connect_llm = LiveLlm(_settings(), transport=httpx.MockTransport(connect_timeout))
    with pytest.raises(ProviderCallError) as caught_connect:
        connect_llm.complete_structured(dict, [{"role": "user", "content": "hi"}])
    assert str(caught_connect.value) == "openai connection timed out after 15s"


def test_compose_draft_surfaces_provider_timeout_without_validation_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
    prompts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        prompts.append(request.content.decode("utf-8"))
        raise httpx.ReadTimeout("", request=request)

    provider = LiveLlm(_settings(), transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderCallError) as raised:
        compose_draft(
            provider,
            evidence=[_Evidence()],
            sources=[_Source()],
            issues=[],
            simulated=False,
        )
    assert not isinstance(raised.value, ReportValidationError)
    assert str(raised.value) == "openai request timed out after 120s"
    assert len(prompts) == 2
    assert "Validation errors:" not in prompts[1]


def test_compose_draft_recovers_after_transient_provider_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
    state = {"calls": 0}
    prompts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        prompts.append(request.content.decode("utf-8"))
        if state["calls"] == 1:
            raise httpx.ReadTimeout("", request=request)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(_valid_report())}}]},
        )

    provider = LiveLlm(_settings(), transport=httpx.MockTransport(handler))
    draft = compose_draft(
        provider,
        evidence=[_Evidence()],
        sources=[_Source()],
        issues=[],
        simulated=False,
    )
    assert state["calls"] == 2
    assert "Validation errors:" not in prompts[1]
    assert _SOURCE in draft.markdown


def _rich_source(
    source_id: str,
    *,
    title: str = "Self-Evaluation in LLM Agents",
    url: str = "https://arxiv.org/abs/2501.00001",
    canonical_url: str | None = None,
    domain: str = "arxiv.org",
) -> object:
    from types import SimpleNamespace

    return SimpleNamespace(
        id=source_id,
        title=title,
        url=url,
        canonical_url=canonical_url,
        domain=domain,
        publisher=domain,
    )


def _rich_evidence(
    source_id: str,
    *,
    evidence_id: str = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    passage: str = "LLM agents systematically overestimate completion rates.",
    claim: str = "Self-evaluation overconfidence",
    support_status: str = "supported",
) -> object:
    from types import SimpleNamespace

    return SimpleNamespace(
        id=evidence_id,
        source_id=source_id,
        passage=passage,
        claim=claim,
        support_status=support_status,
    )


def test_synthesis_prompt_has_no_literal_sourceid_placeholder_and_filters_uncitable() -> None:
    from app.agents.synthesizer import _messages, system_prompt

    prompt_text = system_prompt()
    assert "{{sourceId}}" not in prompt_text

    good_id = "11111111-1111-4111-8111-111111111111"
    bad_id = "22222222-2222-4222-8222-222222222222"
    sources = [
        _rich_source(good_id, title="Calibration Paper", url="https://example.org/cal"),
        _rich_source(bad_id, title="Unsupported Paper", url="https://example.org/bad"),
    ]
    evidence = [
        _rich_evidence(good_id, passage="Supported finding."),
        _rich_evidence(bad_id, passage="Supported row on mixed source.", support_status="supported"),
        _rich_evidence(bad_id, passage="Unsupported row on mixed source.", support_status="unsupported"),
    ]
    messages = _messages(evidence, [], None, question="Can agents self-evaluate?", sources=sources)
    user_prompt = messages[1]["content"]
    assert "{{sourceId}}" not in user_prompt
    assert _cite(good_id) in user_prompt
    assert bad_id not in user_prompt

    # When every source is uncitable, no evidence passages should leak into the prompt.
    only_bad_messages = _messages(
        [
            _rich_evidence(bad_id, passage="Leaked row.", support_status="supported"),
            _rich_evidence(bad_id, passage="Rejected row.", support_status="unsupported"),
        ],
        [],
        None,
        question="Can agents self-evaluate?",
        sources=[_rich_source(bad_id, title="Mixed Source")],
    )
    assert "Leaked row." not in only_bad_messages[1]["content"]


def test_literal_sourceid_placeholder_triggers_repair_with_allowed_tokens() -> None:
    source_id = "7f3a1c2e-8b41-4c9a-9f12-3e4d5a6b7c8d"
    sources = [_rich_source(source_id, title="Agent Self-Verification")]
    evidence = [_rich_evidence(source_id)]
    prompts: list[str] = []
    payloads = [
        {
            "title": "Agent Self-Evaluation",
            "summary": "LLM agents overestimate task completion {{sourceId}}.",
            "sections": [
                {"id": "summary", "heading": "Executive summary", "content": "Overestimation is common {{sourceId}}."},
                {"id": "findings", "heading": "Findings", "content": "Self-verification improves calibration {{sourceId}}."},
                {"id": "sources", "heading": "Sources", "items": ["Agent Self-Verification {{sourceId}}"]},
            ],
            "limitations": [],
        },
        {
            "title": "Agent Self-Evaluation",
            "summary": f"LLM agents overestimate task completion {_cite(source_id)}.",
            "sections": [
                {"id": "summary", "heading": "Executive summary", "content": f"Overestimation is common {_cite(source_id)}."},
                {"id": "findings", "heading": "Findings", "content": f"Self-verification improves calibration {_cite(source_id)}."},
                {"id": "sources", "heading": "Sources", "items": [f"Agent Self-Verification {_cite(source_id)}"]},
            ],
            "limitations": [],
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        prompts.append(request.content.decode("utf-8"))
        index = min(len(prompts) - 1, len(payloads) - 1)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(payloads[index])}}]},
        )

    provider = LiveLlm(_settings(), transport=httpx.MockTransport(handler))
    draft = compose_draft(
        provider,
        evidence=evidence,
        sources=sources,
        issues=[],
        simulated=False,
        question="Can LLM-based agents reliably self-evaluate?",
    )
    assert len(prompts) == 2
    assert "unknown citation sourceId" in prompts[1]
    assert _cite(source_id) in prompts[1]
    assert "{{sourceId}}" not in draft.markdown
    assert _cite(source_id) in draft.markdown


def test_persistent_literal_sourceid_placeholder_is_still_rejected() -> None:
    source_id = "7f3a1c2e-8b41-4c9a-9f12-3e4d5a6b7c8d"
    bad = {
        "title": "Agent Self-Evaluation",
        "summary": "Claim {{sourceId}}.",
        "sections": [{"id": "findings", "heading": "Findings", "content": "Claim {{sourceId}}."}],
        "limitations": [],
    }
    provider, state = _openai([bad, bad])
    with pytest.raises(ReportValidationError, match="unknown citation sourceId"):
        compose_draft(
            provider,
            evidence=[_rich_evidence(source_id)],
            sources=[_rich_source(source_id)],
            issues=[],
            simulated=False,
        )
    assert state["calls"] == 2


def test_multiple_unknown_citations_all_appear_in_repair_feedback() -> None:
    source_id = "7f3a1c2e-8b41-4c9a-9f12-3e4d5a6b7c8d"
    prompts: list[str] = []
    payloads = [
        {
            "title": "Agent Self-Evaluation",
            "summary": "Claims {{ghost-one}} and {{ghost-two}}.",
            "sections": [{"id": "findings", "heading": "Findings", "content": "Detail {{ghost-two}}."}],
            "limitations": [],
        },
        {
            "title": "Agent Self-Evaluation",
            "summary": f"Grounded claim {_cite(source_id)}.",
            "sections": [{"id": "findings", "heading": "Findings", "content": f"Detail {_cite(source_id)}."}],
            "limitations": [],
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        prompts.append(request.content.decode("utf-8"))
        index = min(len(prompts) - 1, len(payloads) - 1)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(payloads[index])}}]},
        )

    provider = LiveLlm(_settings(), transport=httpx.MockTransport(handler))
    draft = compose_draft(
        provider,
        evidence=[_rich_evidence(source_id)],
        sources=[_rich_source(source_id)],
        issues=[],
        simulated=False,
    )
    assert len(prompts) == 2
    assert "ghost-one" in prompts[1]
    assert "ghost-two" in prompts[1]
    assert _cite(source_id) in prompts[1]
    assert _cite(source_id) in draft.markdown


def test_unambiguous_citation_aliases_canonicalize_to_exact_source_ids() -> None:
    bad_src = "00000000-0000-4000-8000-000000000000"
    src1 = "7f3a1c2e-8b41-4c9a-9f12-3e4d5a6b7c8d"
    src2 = "9b4d8e1a-1234-4567-89ab-cdef01234567"
    ev1 = "e1111111-1111-4111-8111-111111111111"
    ev2 = "e2222222-2222-4222-8222-222222222222"
    sources = [
        _rich_source(bad_src, title="Rejected Source", url="https://example.org/rejected"),
        _rich_source(
            src1,
            title="Self-Evaluation in LLM Agents",
            url="https://arxiv.org/abs/2501.00001/",
            canonical_url="https://arxiv.org/abs/2501.00001",
        ),
        _rich_source(
            src2,
            title="Verifier Calibration Methods",
            url="https://openreview.net/forum?id=abc123",
        ),
    ]
    evidence = [
        _rich_evidence(bad_src, evidence_id="e0000000-0000-4000-8000-000000000000", support_status="unsupported"),
        _rich_evidence(src1, evidence_id=ev1),
        _rich_evidence(src2, evidence_id=ev2),
    ]
    payload = {
        "title": f"Self-Evaluation Synthesis {{{{ {src1.upper()} }}}}",
        "summary": (
            f"Overestimation is common {{{{source: {src1}}}}} and "
            f"verification helps {{{{1, 2}}}}."
        ),
        "sections": [
            {
                "id": "findings",
                "heading": "Findings",
                "items": [
                    f"Uppercase and hyphenless UUID {{{{{src1.replace('-', '').upper()}}}}}.",
                    f"Evidence ID resolves to parent source {{{{{ev2}}}}}.",
                    "Exact URL resolves {{HTTPS://ARXIV.ORG/abs/2501.00001}}.",
                    "Unique title resolves {{verifier calibration methods}}.",
                    "Unique UUID prefix resolves {{7f3a1c2e}} and {{9b4d8e1a}}.",
                    "Positional aliases resolve {{[1]}}, {{S2}}, and {{source_1}}.",
                    f"Non-brace exact IDs resolve [{src1}], {{{src2}}}, and (source {src1}).",
                ],
            },
            {
                "id": "evidence",
                "heading": "Evidence",
                "blocks": [
                    {
                        "type": "paragraph",
                        "text": "Structured citations array attaches cleanly.",
                        "citations": [{"sourceId": src1}, 2],
                    }
                ],
            },
            {
                "id": "sources",
                "heading": "Sources",
                "items": [
                    {"title": "Self-Evaluation in LLM Agents", "sourceId": src1},
                    {"title": "Verifier Calibration Methods", "source_id": "2"},
                ],
            },
        ],
        "limitations": [f"Scoped to cited studies {{{{sourceId: {src2}}}}}."],
    }
    provider, state = _openai([payload])
    draft = compose_draft(
        provider,
        evidence=evidence,
        sources=sources,
        issues=[],
        simulated=False,
    )
    assert state["calls"] == 1
    assert _cite(src1) in draft.markdown
    assert _cite(src2) in draft.markdown
    assert bad_src not in draft.markdown
    assert ev2 not in draft.markdown
    assert "{{1" not in draft.markdown
    assert "{{S2}}" not in draft.markdown
    assert f"[{src1}]" not in draft.markdown
    assert f"(source {src1})" not in draft.markdown
    assert f"Structured citations array attaches cleanly. {_cite(src1)} {_cite(src2)}" in draft.markdown
    assert f"- Self-Evaluation in LLM Agents {_cite(src1)}" in draft.markdown
    assert f"- Verifier Calibration Methods {_cite(src2)}" in draft.markdown


def test_ambiguous_out_of_range_and_fabricated_citations_are_rejected() -> None:
    src1 = "abcdef11-1111-4111-8111-111111111111"
    src2 = "abcdef22-2222-4222-8222-222222222222"
    unsupported_src = "99999999-9999-4999-8999-999999999999"
    sources = [
        _rich_source(src1, title="Shared Title", url="https://example.org/1"),
        _rich_source(src2, title="Shared Title", url="https://example.org/2"),
        _rich_source(unsupported_src, title="Unsupported Study", url="https://example.org/bad"),
    ]
    evidence = [
        _rich_evidence(src1, evidence_id="e1111111-1111-4111-8111-111111111111"),
        _rich_evidence(src2, evidence_id="e2222222-2222-4222-8222-222222222222"),
        _rich_evidence(
            unsupported_src,
            evidence_id="e3333333-3333-4333-8333-333333333333",
            support_status="unsupported",
        ),
    ]

    bad_cases = [
        ("ambiguous prefix", "Claim {{abcdef}}."),
        ("ambiguous title", "Claim {{Shared Title}}."),
        ("out of range index", "Claim {{3}}."),
        ("zero index", "Claim {{0}}."),
        ("partial bogus multi-cite", f"Claim {{{{{src1}, does-not-exist}}}}."),
        ("unsupported source url", "Claim {{https://example.org/bad}}."),
        ("fabricated citation", "Claim {{hallucinated-paper}}."),
    ]
    for label, text in bad_cases:
        payload = {
            "title": f"Case {label}",
            "summary": text,
            "sections": [{"id": "findings", "heading": "Findings", "content": text}],
            "limitations": [],
        }
        provider, state = _openai([payload, payload])
        with pytest.raises(ReportValidationError):
            compose_draft(
                provider,
                evidence=evidence,
                sources=sources,
                issues=[],
                simulated=False,
            )
        assert state["calls"] == 2, f"Expected 2 attempts for {label}"

    # Invalid citation inside a structured citations array must also be rejected.
    bad_array_payload = {
        "title": "Bad structured array",
        "summary": f"Valid summary {_cite(src1)}.",
        "sections": [
            {
                "id": "findings",
                "heading": "Findings",
                "blocks": [
                    {
                        "type": "paragraph",
                        "text": "Claim with fabricated structured citation.",
                        "citations": [{"sourceId": "fabricated-source-id"}],
                    }
                ],
            }
        ],
        "limitations": [],
    }
    provider, state = _openai([bad_array_payload, bad_array_payload])
    with pytest.raises(ReportValidationError, match="fabricated-source-id"):
        compose_draft(
            provider,
            evidence=evidence,
            sources=sources,
            issues=[],
            simulated=False,
        )
    assert state["calls"] == 2

    # Namespace collision guard: src-1 must not remap to src-2 when IDs use src-<n>.
    ns_sources = [_rich_source("src-2", title="Only Source Two")]
    ns_evidence = [_rich_evidence("src-2")]
    ns_payload = {
        "title": "Namespace collision",
        "summary": "Wrong id {{src-1}}.",
        "sections": [{"id": "findings", "heading": "Findings", "content": "Wrong id {{src-1}}."}],
        "limitations": [],
    }
    ns_provider, ns_state = _openai([ns_payload, ns_payload])
    with pytest.raises(ReportValidationError, match="unknown citation src-1"):
        compose_draft(
            ns_provider,
            evidence=ns_evidence,
            sources=ns_sources,
            issues=[],
            simulated=False,
        )
    assert ns_state["calls"] == 2


def test_reviewer_instruction_reaches_synthesizer_prompt_and_demo_report() -> None:
    from app.agents.synthesizer import _messages, demo_report
    from app.domain.citations import validate_report

    source_id = "7f3a1c2e-8b41-4c9a-9f12-3e4d5a6b7c8d"
    sources = [_rich_source(source_id, title="WAL Durability Guide")]
    evidence = [_rich_evidence(source_id, passage="fsync flushes WAL records before commit ack.")]
    instruction = "Emphasize crash-recovery trade-offs and keep the summary concise."

    without_guidance = _messages(
        evidence,
        [],
        None,
        question="How does WAL ensure durability?",
        sources=sources,
    )
    assert "Reviewer synthesis guidance" not in without_guidance[1]["content"]

    with_guidance = _messages(
        evidence,
        [],
        None,
        question="How does WAL ensure durability?",
        sources=sources,
        reviewer_instruction=instruction,
    )
    user_prompt = with_guidance[1]["content"]
    assert "Reviewer synthesis guidance" in user_prompt
    assert "never invent claims or citations" in user_prompt
    assert instruction in user_prompt

    captured_prompts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_prompts.append(request.content.decode("utf-8"))
        payload = {
            "title": "WAL Durability",
            "summary": f"WAL flushes before commit ack {_cite(source_id)}.",
            "sections": [
                {
                    "id": "findings",
                    "heading": "Findings",
                    "content": f"fsync flushes WAL records before commit ack {_cite(source_id)}.",
                }
            ],
            "limitations": [],
        }
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(payload)}}]},
        )

    provider = LiveLlm(_settings(), transport=httpx.MockTransport(handler))
    compose_draft(
        provider,
        evidence=evidence,
        sources=sources,
        issues=[],
        simulated=False,
        question="How does WAL ensure durability?",
        reviewer_instruction=instruction,
    )
    assert len(captured_prompts) == 1
    assert instruction in captured_prompts[0]

    # Demo report reflects reviewer guidance and neutralizes double braces so validation cannot fail.
    tricky_note = "Focus on {{nonexistent-id}} trade-offs."
    demo = demo_report(
        "How does WAL ensure durability?",
        evidence,
        sources,
        [],
        simulated=True,
        reviewer_instruction=tricky_note,
    )
    validate_report(
        markdown=demo.markdown,
        blocks=demo.blocks,
        limitations=demo.limitations,
        sources=sources,
        evidence=evidence,
    )
    method_callouts = [
        block
        for block in demo.blocks
        if block.get("type") == "callout" and block.get("tone") == "method"
    ]
    assert len(method_callouts) == 1
    assert "trade-offs" in str(method_callouts[0]["body"])
    assert "{{nonexistent-id}}" not in demo.markdown

