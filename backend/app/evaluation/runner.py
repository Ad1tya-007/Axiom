"""Start one research run per benchmark question and score terminal runs."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.evaluation.cost import (
    estimate_run_tokens_and_cost,
    format_cost_usd,
    run_model_name,
)
from app.evaluation.dataset import QUESTIONS, SUITE_VERSION, BenchmarkQuestion, question_by_id
from app.evaluation.fault_injection import (
    recovery_bars,
    recovery_label,
    require_fault,
)
from app.evaluation.metrics import (
    METHODOLOGY,
    QuestionScore,
    assemble_fixture,
    citation_precision,
    citation_tokens,
    completeness_counts,
    coverage_counts,
    rubric_status,
)
from app.persistence.models import EvaluationResult, Report, ResearchRun, ResearchTask
from app.persistence.repositories import ResearchRepository

USER_SUITE_VERSION = "user-run-1"
_TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}


class UnknownQuestion(Exception):
    """The request named a question id that is not in the suite."""

    def __init__(self, question_id: str) -> None:
        self.question_id = question_id
        super().__init__(question_id)


class LiveModeUnavailable(Exception):
    """The caller requested live execution while the server is in demo mode."""


def auto_approve_enabled(configuration: object) -> bool:
    """True only when this run is the evaluation harness and the caller asked."""

    if not isinstance(configuration, dict):
        return False
    evaluation = configuration.get("evaluation")
    if not isinstance(evaluation, dict):
        return False
    return evaluation.get("harness") is True and evaluation.get("autoApprove") is True


def is_explicitly_simulated(configuration: object) -> bool:
    """True only when the run configuration explicitly overrides live mode with simulated mode."""

    if isinstance(configuration, dict):
        evaluation = configuration.get("evaluation")
        if isinstance(evaluation, dict) and evaluation.get("simulated") is True:
            return True
    return False


def is_simulated_run(
    configuration: object,
    *,
    server_demo_mode: bool | None = None,
) -> bool:
    """True when the server is in demo mode or this run explicitly requested simulated mode."""

    demo = get_settings().demo_mode if server_demo_mode is None else server_demo_mode
    return demo or is_explicitly_simulated(configuration)


def select_questions(question_ids: list[str] | str) -> list[BenchmarkQuestion]:
    if question_ids == "all":
        return list(QUESTIONS)
    if not question_ids:
        raise UnknownQuestion("")
    chosen: list[BenchmarkQuestion] = []
    seen: set[str] = set()
    for question_id in question_ids:
        if question_id in seen:
            continue
        seen.add(question_id)
        item = question_by_id(question_id)
        if item is None:
            raise UnknownQuestion(question_id)
        chosen.append(item)
    return chosen


async def start_suite(
    session: AsyncSession,
    question_ids: list[str] | str,
    *,
    auto_approve: bool,
    fault: str | None = None,
    model: str | None = None,
    depth: str = "survey",
    budget: str = "standard",
    mode: str = "auto",
    user_id: uuid.UUID | None = None,
) -> dict[str, object]:
    """Create one research run per question through the normal run path."""

    chosen = select_questions(question_ids)
    chosen_fault = require_fault(fault)
    server_demo = get_settings().demo_mode
    if mode == "live" and server_demo:
        raise LiveModeUnavailable(
            "Live mode requires AXIOM_DEMO_MODE=false and both API keys configured."
        )
    simulated = True if mode == "demo" else (False if mode == "live" else server_demo)
    execution = str(uuid.uuid4())
    repo = ResearchRepository(session)
    run_ids: dict[str, str] = {}
    for item in chosen:
        evaluation: dict[str, object] = {
            "harness": True,
            "suiteVersion": SUITE_VERSION,
            "questionId": item.id,
            "autoApprove": auto_approve,
            "suiteExecution": execution,
        }
        if chosen_fault is not None:
            evaluation["fault"] = chosen_fault
        if mode in {"demo", "live"}:
            evaluation["simulated"] = simulated
        configuration: dict[str, object] = {
            "depth": depth,
            "sources": "mixed",
            "budget": budget,
            "evaluation": evaluation,
        }
        if model:
            configuration["model"] = model
        run = await repo.create_run(
            question=item.question,
            configuration=configuration,
            llm_model=model,
            user_id=user_id,
        )
        run_ids[item.id] = str(run.id)
    return {
        "suiteVersion": SUITE_VERSION,
        "suiteExecution": execution,
        "mode": "demo" if simulated else "live",
        "model": model,
        "runIds": run_ids,
    }


async def result_rows(
    session: AsyncSession,
    question_id: str | None = None,
    *,
    scope: str = "all",
) -> list[dict[str, object]]:
    await ensure_scored(session)
    statement = select(EvaluationResult).order_by(EvaluationResult.created_at.asc())
    if question_id is not None:
        statement = statement.where(EvaluationResult.question_id == question_id)
    elif scope == "benchmarks":
        statement = statement.where(EvaluationResult.suite_version == SUITE_VERSION)
    elif scope == "runs":
        statement = statement.where(EvaluationResult.suite_version == USER_SUITE_VERSION)
    rows = list((await session.scalars(statement)).all())
    return [_public_row(row) for row in rows]


async def ensure_scored(session: AsyncSession) -> None:
    """Store or refresh deterministic scores for all terminal benchmark and user runs."""

    runs = await _all_runs(session)
    existing_rows = list((await session.scalars(select(EvaluationResult))).all())
    by_run = {row.run_id: row for row in existing_rows}
    if session.in_transaction():
        await session.commit()
    for run in runs:
        if run.status not in _TERMINAL:
            continue
        existing = by_run.get(run.id)
        if existing is not None and _score_is_fresh(existing, run):
            continue
        if _is_harness(run):
            await _write_benchmark_score(session, run, existing)
        else:
            await _write_user_run_score(session, run, existing)


def _score_is_fresh(row: EvaluationResult, run: ResearchRun) -> bool:
    values = row.metric_values if isinstance(row.metric_values, dict) else {}
    recorded_status = values.get("runStatus")
    recorded_version = values.get("runVersion")
    if recorded_status is not None or recorded_version is not None:
        return recorded_status == run.status and recorded_version == run.version
    # Legacy row written before runVersion tracking: fresh unless completion flipped.
    return (values.get("completion") == "yes") == (run.status == "COMPLETED")


async def _write_benchmark_score(
    session: AsyncSession,
    run: ResearchRun,
    existing: EvaluationResult | None,
) -> None:
    question_id = _question_id(run)
    question = question_by_id(question_id) if question_id else None
    if question is None:
        return
    repo = ResearchRepository(session)
    evidence = await repo.list_evidence(run.id)
    sources = await repo.list_sources(run.id)
    tasks = await repo.list_tasks(run.id)
    retries = await repo.count_retries(run.id)
    report = await session.scalar(select(Report).where(Report.run_id == run.id))
    if session.in_transaction():
        await session.commit()
    accepted = [row.passage for row in evidence if row.support_status == "supported"]
    facts_supported, facts_required = coverage_counts(question.required_facts, accepted)
    text = _report_text(report)
    tokens = citation_tokens(text)
    citation_supported, citation_sampled = citation_precision(tokens, evidence, sources)
    passages_by_source: dict[str, list[str]] = defaultdict(list)
    for row in evidence:
        if row.support_status == "supported":
            passages_by_source[str(row.source_id)].append(row.passage)
    complete_cited, complete_factual = completeness_counts(
        question.required_facts,
        passages_by_source,
        set(tokens),
    )
    completed = run.status == "COMPLETED"
    status = rubric_status(
        completed=completed,
        facts_supported=facts_supported,
        facts_required=facts_required,
        citation_supported=citation_supported,
        citation_sampled=citation_sampled,
    )
    provider_cost = _provider_cost(run)
    simulated = is_simulated_run(dict(run.configuration))
    token_count, cost_usd = estimate_run_tokens_and_cost(
        run, tasks, evidence, report, simulated=simulated
    )
    metric_values = {
        "status": status,
        "completion": "yes" if completed else "no",
        "coverage": {"supported": facts_supported, "required": facts_required},
        "citationPrecision": {"supported": citation_supported, "sampled": citation_sampled},
        "citationCompleteness": {"cited": complete_cited, "factual": complete_factual},
        "toolCalls": run.tool_call_count,
        "iterations": run.iteration_count,
        "retries": retries,
        "durationMs": _duration_ms(run),
        "taskDurationsMs": _task_durations(tasks),
        "tokenCount": token_count,
        "costEstimate": str(cost_usd),
        "providerCost": provider_cost,
        "simulated": simulated,
        "model": run_model_name(run),
        "recovery": recovery_label(dict(run.configuration)),
        "runStatus": run.status,
        "runVersion": run.version,
    }
    judge_outputs = {
        "model": "deterministic",
        "promptVersion": "axiom-judge-none",
        "rubricVersion": SUITE_VERSION,
        "rubric": question.rubric,
        "semanticCheck": False,
    }
    await _upsert_evaluation_result(
        session,
        existing=existing,
        suite_version=SUITE_VERSION,
        question_id=question.id,
        run_id=run.id,
        metric_values=metric_values,
        judge_outputs=judge_outputs,
    )


async def _write_user_run_score(
    session: AsyncSession,
    run: ResearchRun,
    existing: EvaluationResult | None,
) -> None:
    repo = ResearchRepository(session)
    evidence = await repo.list_evidence(run.id)
    sources = await repo.list_sources(run.id)
    tasks = await repo.list_tasks(run.id)
    retries = await repo.count_retries(run.id)
    report = await session.scalar(select(Report).where(Report.run_id == run.id))
    if session.in_transaction():
        await session.commit()

    research_tasks = [task for task in tasks if task.task_type == "research"]
    supported_evidence = sum(1 for row in evidence if row.support_status == "supported")
    if evidence:
        cov_supported = supported_evidence
        cov_required = len(evidence)
    elif research_tasks:
        cov_supported = 0
        cov_required = len(research_tasks)
    else:
        cov_supported = 0
        cov_required = 0

    text = _report_text(report)
    tokens = citation_tokens(text)
    citation_supported, citation_sampled = citation_precision(tokens, evidence, sources)
    completed = run.status == "COMPLETED"
    status = rubric_status(
        completed=completed,
        facts_supported=cov_supported,
        facts_required=cov_required,
        citation_supported=citation_supported,
        citation_sampled=citation_sampled,
    )
    provider_cost = _provider_cost(run)
    simulated = is_simulated_run(dict(run.configuration))
    token_count, cost_usd = estimate_run_tokens_and_cost(
        run, tasks, evidence, report, simulated=simulated
    )
    recovery = (
        f"Recovered ({retries} {'retry' if retries == 1 else 'retries'})"
        if completed and retries > 0
        else "—"
    )
    metric_values = {
        "status": status,
        "completion": "yes" if completed else "no",
        "coverage": {"supported": cov_supported, "required": cov_required},
        "citationPrecision": {"supported": citation_supported, "sampled": citation_sampled},
        "toolCalls": run.tool_call_count,
        "iterations": run.iteration_count,
        "retries": retries,
        "durationMs": _duration_ms(run),
        "taskDurationsMs": _task_durations(tasks),
        "tokenCount": token_count,
        "costEstimate": str(cost_usd),
        "providerCost": provider_cost,
        "simulated": simulated,
        "model": run_model_name(run),
        "recovery": recovery,
        "runStatus": run.status,
        "runVersion": run.version,
    }
    judge_outputs = {
        "model": "deterministic",
        "promptVersion": "axiom-judge-none",
        "rubricVersion": USER_SUITE_VERSION,
        "rubric": (
            "Completed run with critic-verified evidence passages and validated report citations."
        ),
        "semanticCheck": False,
    }
    await _upsert_evaluation_result(
        session,
        existing=existing,
        suite_version=USER_SUITE_VERSION,
        question_id=f"run:{str(run.id)[:8]}",
        run_id=run.id,
        metric_values=metric_values,
        judge_outputs=judge_outputs,
    )


async def _upsert_evaluation_result(
    session: AsyncSession,
    *,
    existing: EvaluationResult | None,
    suite_version: str,
    question_id: str,
    run_id: uuid.UUID,
    metric_values: dict[str, object],
    judge_outputs: dict[str, object],
) -> None:
    now = datetime.now(timezone.utc)
    if existing is not None:
        async with session.begin():
            row = await session.get(EvaluationResult, existing.id)
            if row is not None:
                row.metric_values = metric_values
                row.judge_outputs = judge_outputs
                row.created_at = now
        return
    row = EvaluationResult(
        id=uuid.uuid4(),
        suite_version=suite_version,
        question_id=question_id,
        run_id=run_id,
        metric_values=metric_values,
        judge_outputs=judge_outputs,
        created_at=now,
    )
    async with session.begin():
        session.add(row)


def score_from_run(
    question: BenchmarkQuestion,
    *,
    status: str,
    evidence: list[object],
    sources: list[object],
    report_text: str,
    tool_calls: int,
) -> QuestionScore:
    """Score one finished run. Tests use this without a database."""

    passages = [
        str(_field(row, "passage"))
        for row in evidence
        if str(_field(row, "support_status")) == "supported"
    ]
    facts_supported, facts_required = coverage_counts(question.required_facts, passages)
    tokens = citation_tokens(report_text)
    citation_supported, citation_sampled = citation_precision(tokens, evidence, sources)
    completed = status == "COMPLETED"
    return QuestionScore(
        status=rubric_status(
            completed=completed,
            facts_supported=facts_supported,
            facts_required=facts_required,
            citation_supported=citation_supported,
            citation_sampled=citation_sampled,
        ),
        completion="yes" if completed else "no",
        citation_supported=citation_supported,
        citation_sampled=citation_sampled,
        facts_supported=facts_supported,
        facts_required=facts_required,
        tool_calls=tool_calls,
        completed=completed,
    )


async def _all_runs(session: AsyncSession) -> list[ResearchRun]:
    return list(
        (
            await session.scalars(
                select(ResearchRun).order_by(ResearchRun.created_at.asc(), ResearchRun.id.asc())
            )
        ).all()
    )


async def scored_fixture(
    session: AsyncSession,
    *,
    scope: str = "benchmarks",
) -> dict[str, object]:
    await ensure_scored(session)
    all_runs = await _all_runs(session)
    benchmark_runs = [run for run in all_runs if _is_harness(run)]
    user_runs = [run for run in all_runs if not _is_harness(run)]
    rows = list(
        (
            await session.scalars(
                select(EvaluationResult).order_by(EvaluationResult.created_at.asc())
            )
        ).all()
    )
    by_run = {row.run_id: row for row in rows}

    latest_bench_row: dict[str, EvaluationResult] = {}
    latest_bench_run: dict[str, ResearchRun] = {}
    active_bench_by_question: dict[str, ResearchRun] = {}
    active_bench_list: list[dict[str, object]] = []

    for run in benchmark_runs:
        qid = _question_id(run)
        if qid:
            latest_bench_run[qid] = run
        if run.status not in _TERMINAL:
            if qid:
                active_bench_by_question[qid] = run
            active_bench_list.append(_active_benchmark_item(run))
            continue
        row = by_run.get(run.id)
        if row is not None and row.suite_version == SUITE_VERSION:
            latest_bench_row[row.question_id] = row

    bench_scores = {qid: _score(row) for qid, row in latest_bench_row.items()}

    terminal_user_pairs: list[tuple[ResearchRun, EvaluationResult]] = []
    active_user_count = 0
    for run in user_runs:
        if run.status not in _TERMINAL:
            active_user_count += 1
            continue
        row = by_run.get(run.id)
        if row is not None and row.suite_version == USER_SUITE_VERSION:
            terminal_user_pairs.append((run, row))

    user_run_items = [_user_run_item(run, by_run.get(run.id)) for run in reversed(user_runs[-30:])]

    if scope == "benchmarks":
        bench_rows_list = list(latest_bench_row.values())
        cost_display, cost_detail = _summarize_cost(bench_rows_list)
        payload = assemble_fixture(
            QUESTIONS,
            bench_scores,
            _history(benchmark_runs),
            provider_cost=any(_provider_cost(run) for run in benchmark_runs if run.status in _TERMINAL),
            recovery=recovery_bars(benchmark_runs),
            cost_display=cost_display,
            cost_detail=cost_detail,
        )
        history_kind = "suites"
    else:
        payload, history_kind = _assemble_scoped_payload(
            scope=scope,
            benchmark_runs=benchmark_runs,
            bench_scores=bench_scores,
            latest_bench_row=latest_bench_row,
            terminal_user_pairs=terminal_user_pairs,
        )

    payload["benchmarks"] = [
        _enrich_benchmark(
            row,
            latest_run=latest_bench_run.get(str(row["id"])),
            active_run=active_bench_by_question.get(str(row["id"])),
            eval_row=latest_bench_row.get(str(row["id"])),
        )
        for row in payload["benchmarks"]  # type: ignore[union-attr]
    ]
    payload["scope"] = scope
    payload["historyKind"] = history_kind
    payload["userRuns"] = user_run_items
    payload["activeRuns"] = active_bench_list
    payload["counts"] = {
        "benchmarksScored": len(bench_scores),
        "benchmarksActive": len(active_bench_list),
        "benchmarksTotal": len(QUESTIONS),
        "userRunsScored": len(terminal_user_pairs),
        "userRunsActive": active_user_count,
    }
    return payload


def _assemble_scoped_payload(
    *,
    scope: str,
    benchmark_runs: list[ResearchRun],
    bench_scores: dict[str, QuestionScore],
    latest_bench_row: dict[str, EvaluationResult],
    terminal_user_pairs: list[tuple[ResearchRun, EvaluationResult]],
) -> tuple[dict[str, object], str]:
    user_scores = [(_score(row), run, row) for run, row in terminal_user_pairs]
    bench_eval_rows = list(latest_bench_row.values())

    if scope == "runs":
        scored_items = [score for score, _run, _row in user_scores]
        eval_rows = [row for _score, _run, row in user_scores]
        bars: list[dict[str, object]] = []
        provider_cost = any(_provider_cost(run) for run, _row in terminal_user_pairs)
        history = _user_history(terminal_user_pairs)
        history_kind = "runs"
        efficiency = [
            {
                "id": f"run:{str(run.id)[:8]}",
                "label": run.question[:60],
                "runId": str(run.id),
                "kind": "run",
                "toolCalls": score.tool_calls,
                "citationPrecision": _ratio(score.citation_supported, score.citation_sampled),
                "coverage": _ratio(score.facts_supported, score.facts_required),
            }
            for score, run, _row in user_scores[-30:]
            if score.completed
        ]
        coverage_hint = (
            "Accepted evidence passages divided by total collected evidence passages across scored research runs."
        )
    else:
        # scope == "all"
        scored_items = [bench_scores[item.id] for item in QUESTIONS if item.id in bench_scores]
        scored_items.extend(score for score, _run, _row in user_scores)
        eval_rows = [*bench_eval_rows, *(row for _score, _run, row in user_scores)]
        bars = recovery_bars(benchmark_runs)
        provider_cost = any(
            _provider_cost(run) for run in benchmark_runs if run.status in _TERMINAL
        ) or any(_provider_cost(run) for run, _row in terminal_user_pairs)
        suite_history = _history(benchmark_runs)
        if suite_history:
            history = [
                {"label": f"S{index}", "completion": rate}
                for index, rate in enumerate(suite_history, start=1)
            ]
            history_kind = "suites"
        else:
            history = _user_history(terminal_user_pairs)
            history_kind = "runs"
        efficiency = [
            {
                "id": item.id,
                "label": f"{item.id} · {item.category}",
                "kind": "benchmark",
                "toolCalls": bench_scores[item.id].tool_calls,
                "citationPrecision": _ratio(
                    bench_scores[item.id].citation_supported,
                    bench_scores[item.id].citation_sampled,
                ),
                "coverage": _ratio(
                    bench_scores[item.id].facts_supported,
                    bench_scores[item.id].facts_required,
                ),
            }
            for item in QUESTIONS
            if item.id in bench_scores and bench_scores[item.id].completed
        ]
        efficiency.extend(
            {
                "id": f"run:{str(run.id)[:8]}",
                "label": run.question[:60],
                "runId": str(run.id),
                "kind": "run",
                "toolCalls": score.tool_calls,
                "citationPrecision": _ratio(score.citation_supported, score.citation_sampled),
                "coverage": _ratio(score.facts_supported, score.facts_required),
            }
            for score, run, _row in user_scores[-20:]
            if score.completed
        )
        coverage_hint = (
            "Supported required facts (benchmarks) and accepted evidence passages (research runs), divided by total required/collected items."
        )

    completion_num = sum(1 for item in scored_items if item.completion == "yes")
    precision_num = sum(item.citation_supported for item in scored_items)
    precision_den = sum(item.citation_sampled for item in scored_items)
    coverage_num = sum(item.facts_supported for item in scored_items)
    coverage_den = sum(item.facts_required for item in scored_items)
    recovered = sum(int(bar["recovered"]) for bar in bars)
    fault_total = sum(int(bar["total"]) for bar in bars)
    cost_hint = "provider cost" if provider_cost else "token estimate, not provider cost"
    cost_display, cost_detail = _summarize_cost(eval_rows)

    cost_metric: dict[str, object] = {
        "id": "cost",
        "label": "Cost",
        "numerator": 0,
        "denominator": 0,
        "hint": cost_hint,
    }
    if cost_display is not None:
        cost_metric["displayValue"] = cost_display
    if cost_detail is not None:
        cost_metric["detail"] = cost_detail

    base_benchmarks = assemble_fixture(
        QUESTIONS,
        bench_scores,
        [],
        provider_cost=provider_cost,
        recovery=bars,
    )["benchmarks"]

    payload: dict[str, object] = {
        "suiteVersion": SUITE_VERSION,
        "methodology": list(METHODOLOGY),
        "metrics": [
            {
                "id": "completion",
                "label": "Task completion",
                "numerator": completion_num,
                "denominator": len(scored_items),
                "hint": "Completed runs divided by terminal runs in the selected scope. In-progress and not-run items are excluded.",
            },
            {
                "id": "precision",
                "label": "Citation precision",
                "numerator": precision_num,
                "denominator": precision_den,
                "hint": "Cited claims that pass the citation validator, divided by cited claims checked.",
            },
            {
                "id": "coverage",
                "label": "Evidence coverage",
                "numerator": coverage_num,
                "denominator": coverage_den,
                "hint": coverage_hint,
            },
            {
                "id": "recovery",
                "label": "Recovery success",
                "numerator": recovered,
                "denominator": fault_total,
                "hint": "Injected-fault runs that reached a terminal status, over injected-fault runs that have started. A run left RUNNING is not recovered.",
            },
            cost_metric,
        ],
        "history": history,
        "recovery": bars,
        "efficiency": efficiency,
        "benchmarks": base_benchmarks,
    }
    return payload, history_kind


def _summarize_cost(rows: list[EvaluationResult]) -> tuple[str | None, str | None]:
    if not rows:
        return None, None
    total_cost = Decimal("0")
    total_tokens = 0
    total_tool_calls = 0
    simulated_count = 0
    for row in rows:
        values = row.metric_values if isinstance(row.metric_values, dict) else {}
        raw_cost = values.get("costEstimate")
        if raw_cost is not None:
            try:
                total_cost += Decimal(str(raw_cost))
            except Exception:
                pass
        total_tokens += int(values.get("tokenCount") or 0)
        total_tool_calls += int(values.get("toolCalls") or 0)
        if values.get("simulated") is True:
            simulated_count += 1
    count = len(rows)
    live_count = count - simulated_count
    display = format_cost_usd(total_cost)
    if live_count == 0:
        unit = "run" if count == 1 else "runs"
        return display, f"{count} simulated {unit} · {total_tool_calls} tool calls"
    if total_tokens > 0:
        avg = format_cost_usd(total_cost / Decimal(count))
        unit = "run" if count == 1 else "runs"
        return display, f"~{total_tokens:,} tokens · {avg}/run ({count} {unit})"
    unit = "run" if count == 1 else "runs"
    return display, f"{count} {unit} · {total_tool_calls} tool calls"


def _enrich_benchmark(
    row: dict[str, object],
    *,
    latest_run: ResearchRun | None,
    active_run: ResearchRun | None,
    eval_row: EvaluationResult | None,
) -> dict[str, object]:
    enriched = dict(row)
    enriched["latestRunId"] = str(latest_run.id) if latest_run is not None else None
    enriched["latestRunStatus"] = latest_run.status if latest_run is not None else None
    enriched["latestRunPhase"] = latest_run.current_phase if latest_run is not None else None
    enriched["activeRunId"] = str(active_run.id) if active_run is not None else None
    enriched["activePhase"] = active_run.current_phase if active_run is not None else None
    if eval_row is not None and isinstance(eval_row.metric_values, dict):
        values = eval_row.metric_values
        coverage = values.get("coverage")
        enriched["coverage"] = coverage if isinstance(coverage, dict) else None
        enriched["toolCalls"] = int(values.get("toolCalls") or 0)
        enriched["model"] = values.get("model")
        enriched["simulated"] = bool(values.get("simulated"))
        enriched["costEstimate"] = values.get("costEstimate")
    elif latest_run is not None:
        enriched["coverage"] = None
        enriched["toolCalls"] = latest_run.tool_call_count
        enriched["model"] = run_model_name(latest_run)
        enriched["simulated"] = is_simulated_run(dict(latest_run.configuration))
        enriched["costEstimate"] = None
    else:
        enriched["coverage"] = None
        enriched["toolCalls"] = None
        enriched["model"] = None
        enriched["simulated"] = None
        enriched["costEstimate"] = None
    return enriched


def _active_benchmark_item(run: ResearchRun) -> dict[str, object]:
    evaluation = _evaluation(run)
    fault = evaluation.get("fault") if isinstance(evaluation, dict) else None
    return {
        "runId": str(run.id),
        "questionId": _question_id(run),
        "suiteExecution": _execution_id(run),
        "backendStatus": run.status,
        "phase": run.current_phase,
        "fault": fault if isinstance(fault, str) else None,
        "simulated": is_simulated_run(dict(run.configuration)),
        "model": run_model_name(run),
        "createdAt": run.created_at.isoformat(),
    }


def _user_run_item(run: ResearchRun, eval_row: EvaluationResult | None) -> dict[str, object]:
    is_terminal = run.status in _TERMINAL
    if eval_row is not None and isinstance(eval_row.metric_values, dict):
        values = eval_row.metric_values
        precision = values.get("citationPrecision")
        coverage = values.get("coverage")
        status = str(values.get("status") or "failed")
        completion = str(values.get("completion") or "no")
        notes = _user_run_notes(status, completion, run.error_summary)
        return {
            "runId": str(run.id),
            "question": run.question,
            "backendStatus": run.status,
            "phase": run.current_phase,
            "status": status,
            "completion": completion,
            "citation": (
                {
                    "supported": int(precision.get("supported") or 0),
                    "sampled": int(precision.get("sampled") or 0),
                }
                if isinstance(precision, dict)
                else None
            ),
            "coverage": (
                {
                    "supported": int(coverage.get("supported") or 0),
                    "required": int(coverage.get("required") or 0),
                }
                if isinstance(coverage, dict)
                else None
            ),
            "toolCalls": int(values.get("toolCalls") or 0),
            "retries": int(values.get("retries") or 0),
            "recovery": str(values.get("recovery") or "—"),
            "model": values.get("model"),
            "simulated": bool(values.get("simulated")),
            "tokenCount": int(values.get("tokenCount") or 0),
            "costEstimate": values.get("costEstimate"),
            "durationMs": values.get("durationMs"),
            "createdAt": run.created_at.isoformat(),
            "hasReport": run.final_report_id is not None,
            "notes": notes,
        }
    return {
        "runId": str(run.id),
        "question": run.question,
        "backendStatus": run.status,
        "phase": run.current_phase,
        "status": "failed" if is_terminal else "running",
        "completion": None,
        "citation": None,
        "coverage": None,
        "toolCalls": run.tool_call_count,
        "retries": 0,
        "recovery": "—",
        "model": run_model_name(run),
        "simulated": is_simulated_run(dict(run.configuration)),
        "tokenCount": run.token_count or 0,
        "costEstimate": None if run.cost_estimate is None else str(run.cost_estimate),
        "durationMs": _duration_ms(run),
        "createdAt": run.created_at.isoformat(),
        "hasReport": run.final_report_id is not None,
        "notes": "In progress" if not is_terminal else (run.error_summary or "Not scored"),
    }


def _user_run_notes(status: str, completion: str, error_summary: str | None) -> str:
    if status == "passed":
        return "Completed with verified evidence passages and passing citations."
    if status == "partial":
        return "Completed with partial evidence support or citation validation."
    if completion == "yes":
        return "Completed without verified evidence or citations."
    return error_summary or "The run did not complete."


def _score(row: EvaluationResult) -> QuestionScore:
    values = row.metric_values
    coverage = values.get("coverage") if isinstance(values.get("coverage"), dict) else {}
    precision = values.get("citationPrecision") if isinstance(values.get("citationPrecision"), dict) else {}
    completion = str(values.get("completion") or "no")
    return QuestionScore(
        status=str(values.get("status") or "failed"),
        completion=completion,
        citation_supported=int(precision.get("supported") or 0),
        citation_sampled=int(precision.get("sampled") or 0),
        facts_supported=int(coverage.get("supported") or 0),
        facts_required=int(coverage.get("required") or 0),
        tool_calls=int(values.get("toolCalls") or 0),
        completed=completion == "yes",
        recovery=str(values.get("recovery") or "—"),
    )


def _history(runs: list[ResearchRun]) -> list[float]:
    groups: dict[str, list[ResearchRun]] = defaultdict(list)
    for run in runs:
        execution = _execution_id(run)
        if execution:
            groups[execution].append(run)
    finished: list[tuple[datetime, float]] = []
    for grouped in groups.values():
        if any(run.status not in _TERMINAL for run in grouped):
            continue
        if not grouped:
            continue
        completed = sum(1 for run in grouped if run.status == "COMPLETED")
        started = min(run.created_at for run in grouped)
        finished.append((started, completed / len(grouped)))
    finished.sort(key=lambda item: item[0])
    return [rate for _started, rate in finished]


def _user_history(
    pairs: list[tuple[ResearchRun, EvaluationResult]],
) -> list[dict[str, object]]:
    """Cumulative completion trajectory over finished user research runs."""

    if not pairs:
        return []
    points: list[dict[str, object]] = []
    completed = 0
    for index, (run, _row) in enumerate(pairs, start=1):
        if run.status == "COMPLETED":
            completed += 1
        points.append({"label": f"R{index}", "completion": completed / index})
    return points[-12:]


def _public_row(row: EvaluationResult) -> dict[str, object]:
    judge = row.judge_outputs if isinstance(row.judge_outputs, dict) else {}
    return {
        "id": str(row.id),
        "suiteVersion": row.suite_version,
        "questionId": row.question_id,
        "runId": str(row.run_id),
        "metricValues": row.metric_values,
        "judgeOutputs": judge,
        "rubric": judge.get("rubric"),
        "createdAt": row.created_at.isoformat(),
    }


def _report_text(report: Report | None) -> str:
    if report is None:
        return ""
    parts = [report.markdown]
    sections = report.structured_sections
    if isinstance(sections, dict):
        blocks = sections.get("blocks")
        if isinstance(blocks, list):
            for block in blocks:
                if isinstance(block, dict):
                    for key in ("text", "title", "body"):
                        value = block.get(key)
                        if isinstance(value, str):
                            parts.append(value)
    return "\n".join(parts)


def _duration_ms(run: ResearchRun) -> int | None:
    if run.started_at is None or run.completed_at is None:
        return None
    return int((run.completed_at - run.started_at).total_seconds() * 1000)


def _task_durations(tasks: list[ResearchTask]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for task in tasks:
        if task.started_at is None or task.completed_at is None:
            continue
        rows.append(
            {
                "taskId": task.id,
                "durationMs": int((task.completed_at - task.started_at).total_seconds() * 1000),
            }
        )
    return rows


def _is_harness(run: ResearchRun) -> bool:
    evaluation = _evaluation(run)
    return isinstance(evaluation, dict) and evaluation.get("harness") is True


def _question_id(run: ResearchRun) -> str:
    evaluation = _evaluation(run)
    if not isinstance(evaluation, dict):
        return ""
    question_id = evaluation.get("questionId")
    return question_id if isinstance(question_id, str) else ""


def _execution_id(run: ResearchRun) -> str:
    evaluation = _evaluation(run)
    if not isinstance(evaluation, dict):
        return ""
    execution = evaluation.get("suiteExecution")
    return execution if isinstance(execution, str) else ""


def _evaluation(run: ResearchRun) -> object:
    configuration = run.configuration
    if not isinstance(configuration, dict):
        return None
    return configuration.get("evaluation")


def _provider_cost(run: ResearchRun) -> bool:
    evaluation = _evaluation(run)
    if isinstance(evaluation, dict) and evaluation.get("providerCost") not in {None, False}:
        return True
    return False


def _ratio(numerator: int, denominator: int) -> float:
    if denominator == 0:
        return 0.0
    return numerator / denominator


def _field(item: object, name: str) -> object:
    if isinstance(item, dict):
        return item.get(name)
    return getattr(item, name, None)


__all__ = [
    "LiveModeUnavailable",
    "USER_SUITE_VERSION",
    "UnknownQuestion",
    "auto_approve_enabled",
    "is_explicitly_simulated",
    "is_simulated_run",
    "result_rows",
    "score_from_run",
    "scored_fixture",
    "select_questions",
    "start_suite",
]
