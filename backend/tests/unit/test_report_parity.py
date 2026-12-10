"""Canonical 6-section outline, markdown-to-blocks parity, and citation coverage."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.agents.synthesizer import _OUTLINE, _coverage, compose_draft, demo_report
from app.domain.citations import ReportValidationError


def _source(source_id: str, title: str, url: str = "https://example.org/doc") -> SimpleNamespace:
    return SimpleNamespace(
        id=source_id,
        title=title,
        url=url,
        domain="example.org",
        publisher="example.org",
        excerpt="Stored source excerpt.",
    )


def _evidence(
    source_id: str,
    passage: str,
    *,
    claim: str = "Memory claim",
    support_status: str = "supported",
) -> SimpleNamespace:
    return SimpleNamespace(
        source_id=source_id,
        claim=claim,
        passage=passage,
        support_status=support_status,
    )


def _outline_headings(blocks: list[dict[str, object]]) -> list[tuple[str, str]]:
    return [
        (str(block.get("id") or ""), str(block.get("text") or ""))
        for block in blocks
        if block.get("type") == "heading" and block.get("level") != 3
    ]


class _SequenceProvider:
    def __init__(self, payloads: list[object]) -> None:
        self._payloads = payloads
        self.calls = 0
        self.messages: list[list[dict[str, str]]] = []

    def complete_structured(self, schema: object, messages: list[dict[str, str]], *, fault: str | None = None):
        del schema, fault
        self.calls += 1
        self.messages.append(list(messages))
        return self._payloads[min(self.calls - 1, len(self._payloads) - 1)]


def test_demo_report_emits_all_six_outline_sections_with_parity_and_coverage() -> None:
    sources = [_source("src-1", "Episodic Memory Paper"), _source("src-2", "Hierarchical Memory Note")]
    evidence = [
        _evidence("src-1", "Episodic stores record interaction trajectories."),
        _evidence("src-2", "Hierarchical tiers reduce retrieval fan-out."),
    ]
    draft = demo_report(
        "How do episodic and hierarchical memory compare?",
        evidence,
        sources,
        ["Benchmarks differ on long-horizon tasks."],
        simulated=True,
    )
    assert _outline_headings(draft.blocks) == [(item["id"], item["label"]) for item in _OUTLINE]
    for item in _OUTLINE:
        assert f"## {item['label']}" in draft.markdown
    for block in draft.blocks:
        if block["type"] == "paragraph":
            assert str(block["text"]) in draft.markdown
        elif block["type"] == "callout":
            assert str(block["body"]) in draft.markdown
        elif block["type"] == "list":
            for entry in block["items"]:
                assert f"- {entry}" in draft.markdown
    coverage = _coverage(draft)
    assert coverage["claims"] > 0
    assert 0 < coverage["cited"] <= coverage["claims"]


def test_uncited_divergent_markdown_triggers_repair_and_converges_to_six_sections() -> None:
    sources = [
        _source("src-1", "H-MEM Paper"),
        _source("src-2", "Episodic vs Semantic Survey"),
    ]
    evidence = [
        _evidence("src-1", "H-MEM uses a four-level hierarchy for retrieval efficiency."),
        _evidence("src-2", "Episodic memory preserves events while semantic memory distills facts."),
    ]
    bad_single_paper = {
        "title": "Hierarchical Memory Architecture",
        "summary": "H-MEM uses four levels.",
        "markdown": (
            "# Hierarchical Memory Architecture\n\n"
            "## Key Contributions\n"
            "- Four-level hierarchy without citations.\n"
        ),
        "blocks": [{"type": "paragraph", "text": "H-MEM uses four levels."}],
        "limitations": [],
    }
    good_six_sections = {
        "title": "Memory Architectures in Long-Horizon LLM Agents",
        "summary": (
            "Episodic, semantic, and hierarchical memories trade off event fidelity against retrieval cost "
            "{{src-1}} {{src-2}}."
        ),
        "sections": [
            {
                "id": "summary",
                "heading": "Executive summary",
                "paragraphs": [
                    "Episodic, semantic, and hierarchical memories trade off event fidelity against retrieval cost {{src-1}} {{src-2}}."
                ],
            },
            {
                "id": "findings",
                "heading": "Findings",
                "items": [
                    "Hierarchical layouts lower retrieval load on long dialogues {{src-1}}.",
                    "Episodic stores preserve temporal order while semantic stores generalize facts {{src-2}}.",
                ],
            },
            {
                "id": "evidence",
                "heading": "Evidence",
                "paragraphs": [
                    "H-MEM reports lower retrieval overhead via four-level indexing {{src-1}}.",
                    "Survey comparisons distinguish episodic event traces from semantic summaries {{src-2}}.",
                ],
            },
            {
                "id": "conflict",
                "heading": "Disagreements and uncertainties",
                "paragraphs": ["Long-horizon benchmarks vary in how they measure retrieval cost {{src-2}}."],
            },
            {
                "id": "limits",
                "heading": "Limitations",
                "items": ["Only two sources were collected in this unit test."],
            },
            {
                "id": "sources",
                "heading": "Sources",
                "items": ["H-MEM Paper {{src-1}}", "Episodic vs Semantic Survey {{src-2}}"],
            },
        ],
        "limitations": ["Only two sources were collected in this unit test."],
    }

    provider = _SequenceProvider([bad_single_paper, good_six_sections])
    question = "How do episodic, semantic, and hierarchical memory architectures compare?"
    draft = compose_draft(
        provider,
        evidence=evidence,
        sources=sources,
        issues=[],
        simulated=False,
        question=question,
    )
    assert provider.calls == 2
    assert question in provider.messages[0][1]["content"]
    assert "H-MEM Paper" in provider.messages[0][1]["content"]
    assert "Validation errors" in provider.messages[1][1]["content"]
    assert _outline_headings(draft.blocks) == [(item["id"], item["label"]) for item in _OUTLINE]
    for item in _OUTLINE:
        assert f"## {item['label']}" in draft.markdown
    assert "- Hierarchical layouts lower retrieval load on long dialogues {{src-1}}." in draft.markdown
    assert "Key Contributions" not in draft.markdown
    coverage = _coverage(draft)
    assert coverage["cited"] == coverage["claims"]
    assert coverage["cited"] >= 5


def test_markdown_only_live_output_parses_into_blocks_with_full_parity() -> None:
    sources = [_source("src-1", "Memory Benchmark")]
    evidence = [_evidence("src-1", "Hierarchical indexing scales sub-linearly with episode count.")]
    md_only = {
        "title": "Scaling Agent Memory",
        "summary": "Hierarchical indexing scales well {{src-1}}.",
        "markdown": (
            "# Scaling Agent Memory\n\n"
            "## Executive summary\n\n"
            "Hierarchical indexing scales well {{src-1}}.\n\n"
            "## Findings\n\n"
            "- Sub-linear lookup cost across long horizons {{src-1}}.\n"
            "- Preserves recall under larger contexts {{src-1}}.\n"
        ),
        "limitations": ["Single benchmark covered."],
    }
    provider = _SequenceProvider([md_only])
    draft = compose_draft(
        provider,
        evidence=evidence,
        sources=sources,
        issues=[],
        simulated=False,
        question="How does hierarchical memory scale?",
    )
    assert provider.calls == 1
    assert _outline_headings(draft.blocks) == [(item["id"], item["label"]) for item in _OUTLINE]
    list_blocks = [block for block in draft.blocks if block["type"] == "list"]
    assert any(
        "Sub-linear lookup cost across long horizons {{src-1}}." in block["items"]
        for block in list_blocks
    )
    assert "- Sub-linear lookup cost across long horizons {{src-1}}." in draft.markdown
    coverage = _coverage(draft)
    assert coverage["claims"] > 0
    assert coverage["cited"] == coverage["claims"]


def test_uncited_report_fails_after_two_attempts_when_sources_exist() -> None:
    sources = [_source("src-1", "Memory Paper")]
    evidence = [_evidence("src-1", "Hierarchical memory reduces latency.")]
    uncited = {
        "title": "Uncited",
        "summary": "No citations here.",
        "blocks": [{"type": "paragraph", "text": "No citations here."}],
        "limitations": [],
    }
    provider = _SequenceProvider([uncited, uncited])
    with pytest.raises(ReportValidationError, match="cite at least one stored source"):
        compose_draft(
            provider,
            evidence=evidence,
            sources=sources,
            issues=[],
            simulated=False,
        )
    assert provider.calls == 2
