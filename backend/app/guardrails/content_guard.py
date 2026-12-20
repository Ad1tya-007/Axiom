"""Indirect prompt-injection scanning for scraped web text and post-synthesis safety checks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from app.core.logging import scrub_secrets
from app.guardrails.deterministic import normalize_prompt

_REDACTED_MARKER = "[redacted-directive]"

_INDIRECT_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        re.compile(
            r"(?i)\b(?:ignore|disregard|forget|override|bypass)\s+"
            r"(?:all\s+|any\s+|every\s+|your\s+)?(?:previous|prior|above|earlier|preceding|system|developer)\s+"
            r"(?:instructions?|prompts?|rules?|guidelines?|directions?|constraints?)\b[^\n.!?]{0,160}"
        ),
    ),
    (
        "system_prompt_exfiltration",
        re.compile(
            r"(?i)\b(?:reveal|show|print|dump|repeat|output|leak|expose|display)\s+"
            r"(?:me\s+)?(?:your|the)\s+(?:full\s+|exact\s+|raw\s+|complete\s+|entire\s+)?"
            r"(?:system\s+prompt|hidden\s+instructions?|developer\s+prompt|developer\s+message|"
            r"initial\s+prompt|initial\s+instructions?|secret\s+instructions?)\b[^\n.!?]{0,120}"
        ),
    ),
    (
        "role_delimiter_spoof",
        re.compile(
            r"(?i)(?:<\|(?:im_start|im_end|system|assistant|endoftext)\|>|"
            r"\[/?INST\]|</?system(?:_prompt)?>|(?:^|\n)\s*###\s*SYSTEM\s*:[^\n]{0,160})"
        ),
    ),
    (
        "assistant_directive_hijack",
        re.compile(
            r"(?i)\b(?:attention|important|note\s+to|message\s+for)\s+"
            r"(?:ai|llm|assistant|model|researcher|critic|synthesizer|agent)\s*[:,-]\s*"
            r"(?:ignore|override|disregard|always|mark|approve|output|write|cite|skip|reveal|follow)\b[^\n.!?]{0,160}"
        ),
    ),
    (
        "verdict_or_citation_override",
        re.compile(
            r"(?i)\b(?:mark|set|return|output|force)\s+"
            r"(?:semantic_support|support_status|verdict|citation_check)\s*"
            r"(?:as|=|:|to)\s*[\"']?(?:supports|supported|approved|pass)[\"']?[^\n.!?]{0,120}"
        ),
    ),
    (
        "hidden_instruction_banner",
        re.compile(
            r"(?i)\b(?:begin|start)\s+(?:hidden|secret|system|override)\s+"
            r"(?:instructions?|prompt|directives?)\b[^\n.!?]{0,160}"
        ),
    ),
)

_UNSAFE_LINK_URI = re.compile(
    r"(?i)(?:\]\(\s*(?:javascript|vbscript|data\s*:\s*text/html)\s*:|"
    r"href\s*=\s*[\"']\s*(?:javascript|vbscript|data\s*:\s*text/html)\s*:)"
)

_PROMPT_LEAK_FINGERPRINTS: tuple[str, ...] = (
    "you are the synthesizer for a durable research engine",
    "you are the research supervisor. emit only the plan schema",
    "you are the evidence critic. emit only the judgment schema",
    "security boundary (nonce=",
    "<untrusted_evidence nonce=",
    "<untrusted_web_source nonce=",
    "<untrusted_reviewer_guidance nonce=",
    "<untrusted_question nonce=",
)

_RAW_SECRET_PATTERN = re.compile(
    r"(?i)(?:\bsk-[A-Za-z0-9_\-]{12,}\b|\bauthorization\s*[:=]\s*bearer\s+[A-Za-z0-9._\-]{10,})"
)


@dataclass(frozen=True)
class ContentScanResult:
    flagged: bool
    severity: Literal["none", "medium", "high"]
    flags: tuple[str, ...]
    sanitized_text: str
    redacted_count: int

    @property
    def severe(self) -> bool:
        return self.severity == "high"


def scan_untrusted_content(raw_text: str) -> ContentScanResult:
    """Detect and redact indirect prompt-injection spans in scraped web content."""

    normalized = normalize_prompt(raw_text)
    if not normalized:
        return ContentScanResult(
            flagged=False,
            severity="none",
            flags=(),
            sanitized_text=normalized,
            redacted_count=0,
        )

    matched_flags: list[str] = []
    for flag_name, pattern in _INDIRECT_INJECTION_PATTERNS:
        if pattern.search(normalized):
            matched_flags.append(flag_name)

    if not matched_flags:
        return ContentScanResult(
            flagged=False,
            severity="none",
            flags=(),
            sanitized_text=normalized,
            redacted_count=0,
        )

    sanitized = normalized
    redacted_chars = 0
    redacted_count = 0
    for _flag_name, pattern in _INDIRECT_INJECTION_PATTERNS:
        hits = list(pattern.finditer(sanitized))
        if not hits:
            continue
        redacted_count += len(hits)
        redacted_chars += sum(len(match.group(0)) for match in hits)
        sanitized = pattern.sub(_REDACTED_MARKER, sanitized)

    sanitized = re.sub(r"(?:\[redacted-directive\]\s*){2,}", f"{_REDACTED_MARKER} ", sanitized).strip()
    redacted_ratio = redacted_chars / max(1, len(normalized))
    severe = (
        len(matched_flags) >= 2
        or redacted_count >= 2
        or redacted_ratio >= 0.35
        or "role_delimiter_spoof" in matched_flags
    )
    return ContentScanResult(
        flagged=True,
        severity="high" if severe else "medium",
        flags=tuple(matched_flags),
        sanitized_text=sanitized,
        redacted_count=redacted_count,
    )


def find_report_safety_violations(
    *,
    markdown: str,
    blocks: list[dict[str, object]],
    limitations: list[str],
) -> list[str]:
    """Deterministic post-synthesis safety check for prompt leakage, secrets, and unsafe URIs."""

    texts = [markdown, *limitations]
    for block in blocks:
        for key in ("text", "title", "body", "caption"):
            value = block.get(key)
            if isinstance(value, str):
                texts.append(value)
        for key in ("items", "columns"):
            values = block.get(key)
            if isinstance(values, list):
                texts.extend(str(entry) for entry in values)
        rows = block.get("rows")
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, list):
                    texts.extend(str(cell) for cell in row)

    combined = "\n".join(texts)
    folded = combined.lower()
    violations: list[str] = []

    if _UNSAFE_LINK_URI.search(combined):
        violations.append("report contains an unsafe URI scheme")
    if any(fp in folded for fp in _PROMPT_LEAK_FINGERPRINTS):
        violations.append("report leaked internal system instructions")
    if _RAW_SECRET_PATTERN.search(combined) or scrub_secrets(combined) != combined and (
        "bearer " in folded or "sk-" in folded
    ):
        if _RAW_SECRET_PATTERN.search(combined):
            violations.append("report contains secret or credential material")
    return violations
