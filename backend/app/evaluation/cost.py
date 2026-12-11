"""Token usage capture and deterministic cost estimation.

Recorded live usage uses the token counts returned by OpenAI multiplied by
approximate public per-million-token rates. When a historical live run has no
recorded token count, a character-based token estimate is computed instead.
In both cases this is a token estimate, not invoiced provider billing.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

DEFAULT_MODEL = "gpt-4o-mini"

# Approximate USD per 1,000,000 (input_tokens, output_tokens).
MODEL_PRICING_USD_PER_1M: dict[str, tuple[Decimal, Decimal]] = {
    "gpt-4o-mini": (Decimal("0.15"), Decimal("0.60")),
    "gpt-4.1-mini": (Decimal("0.40"), Decimal("1.60")),
    "gpt-4o": (Decimal("2.50"), Decimal("10.00")),
    "gpt-4.1": (Decimal("2.00"), Decimal("8.00")),
}

_ONE_MILLION = Decimal("1000000")
_QUANT = Decimal("0.000001")


@dataclass
class UsageAccumulator:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: Decimal = Decimal("0")

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


_current_usage: ContextVar[UsageAccumulator | None] = ContextVar("axiom_llm_usage", default=None)


@contextmanager
def capture_usage() -> Iterator[UsageAccumulator]:
    acc = UsageAccumulator()
    token = _current_usage.set(acc)
    try:
        yield acc
    finally:
        _current_usage.reset(token)


def estimate_cost_usd(
    model: str | None,
    prompt_tokens: int | None,
    completion_tokens: int | None,
) -> Decimal:
    in_tok = max(0, int(prompt_tokens or 0))
    out_tok = max(0, int(completion_tokens or 0))
    if in_tok == 0 and out_tok == 0:
        return Decimal("0")
    in_rate, out_rate = MODEL_PRICING_USD_PER_1M.get(
        (model or "").strip(), MODEL_PRICING_USD_PER_1M[DEFAULT_MODEL]
    )
    total = (Decimal(in_tok) * in_rate + Decimal(out_tok) * out_rate) / _ONE_MILLION
    return total.quantize(_QUANT, rounding=ROUND_HALF_UP)


def record_llm_usage(
    model: str | None,
    prompt_tokens: int | None,
    completion_tokens: int | None,
) -> None:
    acc = _current_usage.get()
    if acc is None:
        return
    in_tok = max(0, int(prompt_tokens or 0))
    out_tok = max(0, int(completion_tokens or 0))
    if in_tok == 0 and out_tok == 0:
        return
    acc.prompt_tokens += in_tok
    acc.completion_tokens += out_tok
    acc.cost_usd += estimate_cost_usd(model, in_tok, out_tok)


def run_model_name(run: object) -> str | None:
    llm_model = getattr(run, "llm_model", None)
    if isinstance(llm_model, str) and llm_model.strip():
        return llm_model.strip()
    configuration = getattr(run, "configuration", None)
    if isinstance(configuration, dict):
        raw = configuration.get("model")
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


def estimate_run_tokens_and_cost(
    run: object,
    tasks: list[object],
    evidence: list[object],
    report: object | None,
    *,
    simulated: bool,
) -> tuple[int, Decimal]:
    """Return (tokens, cost_usd) for a run, using recorded values or a deterministic estimate."""

    if simulated:
        return 0, Decimal("0")

    recorded_tokens = getattr(run, "token_count", None)
    recorded_cost = getattr(run, "cost_estimate", None)
    if recorded_cost is not None:
        return max(0, int(recorded_tokens or 0)), Decimal(str(recorded_cost))

    model = run_model_name(run) or DEFAULT_MODEL
    question = str(getattr(run, "question", "") or "")
    prompt_chars = len(question) + 600  # supervisor system prompt overhead
    completion_chars = 0

    for task in tasks:
        task_type = str(getattr(task, "task_type", "") or "")
        if task_type == "research":
            completion_chars += len(str(getattr(task, "question", "") or "")) + 120
        elif task_type == "critic" and getattr(task, "output_json", None) is not None:
            prompt_chars += 500
            completion_chars += 120

    for item in evidence:
        prompt_chars += len(str(getattr(item, "passage", "") or "")) + len(
            str(getattr(item, "claim", "") or "")
        )

    if report is not None:
        markdown = str(getattr(report, "markdown", "") or "")
        prompt_chars += 900
        completion_chars += len(markdown)

    est_prompt = max(1, prompt_chars // 4) if tasks or report is not None else 0
    est_completion = max(1, completion_chars // 4) if completion_chars > 0 else 0
    if est_prompt == 0 and est_completion == 0:
        return 0, Decimal("0")
    cost = estimate_cost_usd(model, est_prompt, est_completion)
    return est_prompt + est_completion, cost


def format_cost_usd(total_usd: Decimal) -> str:
    value = Decimal(str(total_usd))
    if value <= 0:
        return "$0.00"
    if value < Decimal("0.0001"):
        return "<$0.0001"
    if value < Decimal("0.10"):
        return f"${value:.4f}"
    return f"${value:.2f}"
