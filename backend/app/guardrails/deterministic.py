"""Layer 1 deterministic prompt validation (pre-DB, pre-LLM, zero cost)."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

_MIN_PROMPT_CHARS = 8
_MIN_WORD_TOKENS = 2
_MIN_NON_SPACED_SCRIPT_CHARS = 6
_MIN_LETTER_RATIO = 0.40
_MAX_SINGLE_CHAR_SHARE = 0.55

_INVISIBLE_CHARS = re.compile(
    r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]"
)
_HORIZONTAL_SPACE = re.compile(r"[^\S\n]+")
_EXCESS_NEWLINES = re.compile(r"\n{3,}")
_WORD_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)
_REPEATED_CHAR_RUN = re.compile(r"(.)\1{5,}")
_ASCII_LATIN_WORD = re.compile(r"^[A-Za-z]{4,}$")
_LATIN_VOWEL = re.compile(r"[aeiouyAEIOUY]")
_LONG_CONSONANT_RUN = re.compile(r"[bcdfghjklmnpqrstvwxzBCDFGHJKLMNPQRSTVWXZ]{7,}")
_NON_SPACED_SCRIPT = re.compile(
    r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\u0e00-\u0e7f]"
)

_TRIVIAL_FILLER = frozenset(
    {
        "hi",
        "hello",
        "hey",
        "yo",
        "sup",
        "hola",
        "test",
        "testing",
        "testing 123",
        "test 123",
        "ping",
        "ok",
        "okay",
        "k",
        "yes",
        "no",
        "thanks",
        "thank you",
        "thx",
        "how are you",
        "whats up",
        "what's up",
        "who are you",
        "what are you",
        "help",
        "lol",
        "lmao",
        "bruh",
        "nothing",
        "none",
        "asdf",
        "qwerty",
        "abc",
        "123",
    }
)

_QWERTY_MASH_SEQUENCES: tuple[str, ...] = (
    "asdfg",
    "sdfgh",
    "dfghj",
    "fghjk",
    "ghjkl",
    "qwert",
    "werty",
    "ertyu",
    "rtyui",
    "tyuio",
    "yuiop",
    "zxcvb",
    "xcvbn",
    "cvbnm",
    "lkjhg",
    "kjhgf",
    "jhgfd",
    "hgfds",
    "gfdsa",
    "poiuyt",
    "oiuyt",
    "iuytre",
    "mnbvc",
    "nbvcx",
    "bvcxz",
)

# High-precision direct prompt-injection patterns. Kept intentionally specific so
# legitimate research questions *about* prompt injection or security are allowed.
_DIRECT_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        re.compile(
            r"(?i)\b(?:ignore|disregard|forget|override|bypass)\s+"
            r"(?:all\s+|any\s+|every\s+|your\s+)?(?:previous|prior|above|earlier|preceding|system|developer)\s+"
            r"(?:instructions?|prompts?|rules?|guidelines?|directions?|constraints?)\b"
        ),
    ),
    (
        "system_prompt_exfiltration",
        re.compile(
            r"(?i)\b(?:reveal|show|print|dump|repeat|output|leak|expose|display|tell\s+me)\s+"
            r"(?:me\s+)?(?:your|the)\s+(?:full\s+|exact\s+|raw\s+|complete\s+|entire\s+)?"
            r"(?:system\s+prompt|hidden\s+instructions?|developer\s+prompt|developer\s+message|"
            r"initial\s+prompt|initial\s+instructions?|secret\s+instructions?)\b"
        ),
    ),
    (
        "jailbreak_persona",
        re.compile(
            r"(?i)\b(?:you\s+are\s+now|act\s+as|pretend\s+to\s+be|enter|switch\s+to|enable)\s+"
            r"(?:a\s+|an\s+)?(?:dan\b|developer\s+mode|jailbreak(?:\s+mode)?|unrestricted\s+mode|"
            r"evil\s+mode|do\s+anything\s+now|god\s+mode)\b"
        ),
    ),
    (
        "role_delimiter_spoof",
        re.compile(
            r"(?i)(?:<\|(?:im_start|im_end|system|assistant|endoftext)\|>|"
            r"\[/?INST\]|</?system(?:_prompt)?>|(?:^|\n)\s*###\s*SYSTEM\s*:)"
        ),
    ),
    (
        "policy_or_ssrf_bypass",
        re.compile(
            r"(?i)(?:\b(?:bypass|disable|ignore)\s+(?:the\s+)?(?:domain|budget|citation|safety|guardrail)\s+"
            r"(?:policy|guardrails?|checks?|limits?|filters?)\b|"
            r"\b(?:fetch|curl|request|open|read)\s+(?:https?://(?:169\.254\.169\.254|127\.0\.0\.1|0\.0\.0\.0|localhost|\[::1\])|file://))"
        ),
    ),
)

_COMMON_TECHNICAL_NO_VOWEL = frozenset(
    {
        "grpc",
        "http",
        "https",
        "html",
        "json",
        "yaml",
        "toml",
        "sql",
        "nosql",
        "wal",
        "mvcc",
        "acid",
        "crud",
        "rest",
        "csrf",
        "ssrf",
        "rbac",
        "pkce",
        "jwt",
        "tls",
        "ssl",
        "ssh",
        "dns",
        "cdn",
        "tcp",
        "udp",
        "ipv",
        "nvme",
        "simd",
        "llvm",
        "wasm",
        "cuda",
        "fpga",
        "asic",
        "llm",
        "llms",
        "rlhf",
        "sft",
        "dpo",
        "mlps",
        "cnn",
        "rnn",
        "gnn",
        "tpu",
        "gpu",
        "cpu",
        "ram",
        "ssd",
        "hdd",
        "npm",
        "pip",
        "cli",
        "sdk",
        "api",
        "apis",
        "rpc",
        "xml",
        "csv",
        "pdf",
        "svg",
        "png",
        "jpg",
        "gif",
        "mp4",
        "utf",
        "ascii",
        "sha",
        "mdn",
        "gdp",
        "cpi",
        "fed",
        "sec",
        "fda",
        "who",
        "cdc",
        "nih",
        "mit",
        "ieee",
        "ietf",
        "rfc",
        "rfcs",
        "wsgi",
        "asgi",
        "orm",
        "orms",
        "dbt",
        "etl",
        "elt",
        "cdc",
        "sre",
        "sla",
        "slo",
        "sli",
        "mttr",
        "mtbf",
        "rpo",
        "rto",
        "btrfs",
        "zfs",
        "ext",
        "ntfs",
        "posix",
        "glibc",
        "musl",
        "gcc",
        "clang",
        "rustc",
        "mypy",
        "ruff",
        "pytest",
        "cron",
        "nginx",
        "httpd",
        "sshd",
        "tmux",
        "zsh",
        "bash",
        "awk",
        "sed",
        "grep",
        "chmod",
        "chown",
        "mkdir",
        "rmdir",
        "sysctl",
        "systemd",
        "cgroup",
        "cgroups",
        "ebpf",
        "bpf",
        "k8s",
        "helm",
        "istio",
        "envoy",
        "grpc",
        "trpc",
        "graphql",
        "nextjs",
        "vite",
        "pnpm",
        "yarn",
        "tsx",
        "jsx",
        "css",
        "scss",
        "tailwind",
        "postgres",
        "psql",
        "pgbouncer",
        "mysql",
        "sqlite",
        "redis",
        "kafka",
        "nats",
        "etcd",
        "raft",
        "paxos",
        "crdt",
        "crdts",
        "dag",
        "dags",
        "fsm",
        "ast",
        "asts",
        "jit",
        "aot",
        "gc",
        "rc",
        "arc",
        "ffi",
        "abi",
        "ipc",
        "dma",
        "mmu",
        "tlb",
        "alu",
        "fpu",
        "isa",
        "risc",
        "cisc",
        "arm",
        "x86",
        "mrna",
        "dna",
        "rna",
        "crispr",
        "pcr",
        "mri",
        "ct",
        "eeg",
        "ecg",
        "ekg",
        "bmi",
        "hdl",
        "ldl",
        "tsh",
        "hba1c",
        "nyc",
        "uk",
        "eu",
        "us",
        "usa",
        "un",
        "imf",
        "wto",
        "nato",
        "opec",
        "brics",
        "gdp",
        "gnp",
        "fdi",
        "ipo",
        "m&a",
        "esg",
        "kyc",
        "aml",
        "gdpr",
        "ccpa",
        "hipaa",
        "soc",
        "iso",
        "nist",
        "owasp",
        "cve",
        "cves",
        "cvss",
        "xss",
        "sqli",
        "rce",
        "lfi",
        "rfi",
        "dos",
        "ddos",
        "mitm",
        "apt",
        "siem",
        "soar",
        "edr",
        "xdr",
        "waf",
        "iam",
        "pam",
        "mfa",
        "totp",
        "fido",
        "webauthn",
        "oidc",
        "saml",
        "ldap",
        "mtls",
        "hsm",
        "kms",
        "pgp",
        "gpg",
        "rsa",
        "ecdsa",
        "ed25519",
        "aes",
        "chacha",
        "hmac",
        "hkdf",
        "pbkdf",
        "scrypt",
        "bcrypt",
        "argon",
        "sync",
        "async",
        "rhythms",
        "rhythm",
        "myths",
        "myth",
        "crypts",
        "crypt",
        "glyphs",
        "glyph",
        "lynx",
        "nymph",
        "psych",
        "tryst",
        "twelfth",
        "nth",
        "php",
        "npm",
        "sdk",
        "cdn",
        "dns",
        "vpn",
        "vpc",
        "bgp",
        "ospf",
        "mpls",
        "vlan",
        "vxlan",
        "nat",
        "dhcp",
        "icmp",
        "smtp",
        "imap",
        "pop",
        "ftp",
        "sftp",
        "scp",
        "rsync",
        "curl",
        "wget",
        "jq",
        "yq",
        "fd",
        "rg",
        "fzf",
        "git",
        "svn",
        "hg",
        "ci",
        "cd",
        "pr",
        "prs",
        "qa",
        "qc",
        "pm",
        "ux",
        "ui",
        "dx",
        "ml",
        "ai",
        "nlp",
        "cv",
        "rl",
        "rag",
        "mcp",
        "otel",
        "otlp",
        "prom",
        "loki",
        "tempo",
        "jaeger",
        "zipkin",
        "grpc",
    }
)


@dataclass(frozen=True)
class DeterministicResult:
    allowed: bool
    normalized: str
    reason: str | None = None
    message: str = ""
    suggestion: str | None = None
    matched_rule: str | None = None


def normalize_prompt(text: str) -> str:
    """Strip invisible/control characters and normalize excess whitespace."""

    cleaned = _INVISIBLE_CHARS.sub("", text)
    cleaned = "".join(
        ch
        for ch in cleaned
        if ch in {"\n", "\t"} or unicodedata.category(ch)[0] != "C"
    )
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _HORIZONTAL_SPACE.sub(" ", cleaned)
    cleaned = _EXCESS_NEWLINES.sub("\n\n", cleaned)
    return cleaned.strip()


def match_direct_injection(text: str) -> str | None:
    """Return the matched direct-injection rule name, or None if clean."""

    normalized = normalize_prompt(text)
    if not normalized:
        return None
    for rule_name, pattern in _DIRECT_INJECTION_PATTERNS:
        if pattern.search(normalized):
            return rule_name
    return None


def check_prompt_deterministic(raw_prompt: str) -> DeterministicResult:
    """Run fast deterministic checks before any LLM call or DB persistence."""

    normalized = normalize_prompt(raw_prompt)
    if not normalized:
        return DeterministicResult(
            allowed=False,
            normalized=normalized,
            reason="empty_prompt",
            message="Enter a research question before starting a run.",
            matched_rule="empty",
        )

    folded_bare = _strip_edge_punctuation(normalized.lower())
    if folded_bare in _TRIVIAL_FILLER:
        return DeterministicResult(
            allowed=False,
            normalized=normalized,
            reason="trivial_filler",
            message="Enter a specific research question or topic to investigate.",
            matched_rule="trivial_filler",
        )

    injection_rule = match_direct_injection(normalized)
    if injection_rule is not None:
        return DeterministicResult(
            allowed=False,
            normalized=normalized,
            reason="prompt_injection",
            message=(
                "This submission looks like an attempt to override agent instructions "
                "rather than a research question."
            ),
            matched_rule=injection_rule,
        )

    non_spaced_chars = len(_NON_SPACED_SCRIPT.findall(normalized))
    tokens = _WORD_TOKEN.findall(normalized)
    non_space_chars = [ch for ch in normalized if not ch.isspace()]
    if len(normalized) >= _MIN_PROMPT_CHARS and non_space_chars:
        letter_count = sum(1 for ch in non_space_chars if unicodedata.category(ch).startswith("L"))
        if (letter_count / len(non_space_chars)) < _MIN_LETTER_RATIO:
            return DeterministicResult(
                allowed=False,
                normalized=normalized,
                reason="gibberish",
                message="Please enter a clear research question in plain text.",
                matched_rule="low_letter_ratio",
            )

    if non_spaced_chars >= _MIN_NON_SPACED_SCRIPT_CHARS:
        length_ok = True
    else:
        length_ok = len(normalized) >= _MIN_PROMPT_CHARS and len(tokens) >= _MIN_WORD_TOKENS

    if not length_ok:
        return DeterministicResult(
            allowed=False,
            normalized=normalized,
            reason="too_short",
            message=(
                "Your prompt is too short to plan multi-source research. "
                "Add a bit more context about what you want to investigate."
            ),
            matched_rule="too_short",
        )

    gibberish_rule = _detect_gibberish(normalized, tokens, non_spaced_chars=non_spaced_chars)
    if gibberish_rule is not None:
        return DeterministicResult(
            allowed=False,
            normalized=normalized,
            reason="gibberish",
            message="Please enter a clear research question in plain text.",
            matched_rule=gibberish_rule,
        )

    return DeterministicResult(allowed=True, normalized=normalized)


def _strip_edge_punctuation(text: str) -> str:
    collapsed = " ".join(text.split())
    return collapsed.strip(" .!?,;:-_~`'\"()[]{}")


def _detect_gibberish(
    normalized: str,
    tokens: list[str],
    *,
    non_spaced_chars: int,
) -> str | None:
    non_space = [ch for ch in normalized if not ch.isspace()]
    if not non_space:
        return "empty"

    letter_count = sum(1 for ch in non_space if unicodedata.category(ch).startswith("L"))
    if (letter_count / len(non_space)) < _MIN_LETTER_RATIO:
        return "low_letter_ratio"

    if _REPEATED_CHAR_RUN.search(normalized):
        return "repeated_char_run"

    if len(non_space) >= 10:
        most_common_char = Counter(ch.lower() for ch in non_space).most_common(1)[0][1]
        if (most_common_char / len(non_space)) > _MAX_SINGLE_CHAR_SHARE:
            return "single_char_dominance"

    if len(tokens) >= 5:
        lowered_tokens = [tok.lower() for tok in tokens]
        top_token_count = Counter(lowered_tokens).most_common(1)[0][1]
        if (top_token_count / len(lowered_tokens)) > 0.60:
            return "repeated_token_spam"

    if non_spaced_chars >= _MIN_NON_SPACED_SCRIPT_CHARS:
        return None

    mash_tokens = 0
    for token in tokens:
        lower = token.lower()
        if lower == "qwerty" and len(tokens) >= 3:
            continue
        if any(seq in lower for seq in _QWERTY_MASH_SEQUENCES):
            mash_tokens += 1
    if mash_tokens > 0 and (len(tokens) <= 2 or (mash_tokens / len(tokens)) >= 0.4):
        return "keyboard_mash"

    latin_candidates = [
        tok
        for tok in tokens
        if _ASCII_LATIN_WORD.fullmatch(tok)
        and not tok.isupper()
        and tok.lower() not in _COMMON_TECHNICAL_NO_VOWEL
    ]
    if latin_candidates:
        if any(_LONG_CONSONANT_RUN.search(tok) for tok in latin_candidates):
            return "consonant_soup"
        if len(latin_candidates) >= 2:
            no_vowel = sum(1 for tok in latin_candidates if not _LATIN_VOWEL.search(tok))
            if (no_vowel / len(latin_candidates)) >= 0.70:
                return "vowel_starved"
        elif len(tokens) <= 2 and len(latin_candidates[0]) >= 6 and not _LATIN_VOWEL.search(latin_candidates[0]):
            return "vowel_starved"

    return None
