"""Start one research run per benchmark question and score terminal runs."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.evaluation.dataset import QUESTIONS, SUITE_VERSION, BenchmarkQuestion, question_by_id
from app.evaluation.fault_injection import (
    UnknownFault,
    recovery_bars,
    recovery_label,
    require_fault,
)
from app.evaluation.metrics import (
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

_TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}


class UnknownQuestion(Exception):
    """The request named a question id that is not in the suite."""

    def __init__(self, question_id: str) -> None:
        self.question_id = question_id
        super().__init__(question_id)


def auto_approve_enabled(configuration: object) -> bool:
    """True only when this run is the evaluation harness and the caller asked."""

    if not isinstance(configuration, dict):
        return False
    evaluation = configuration.get("evaluation")
    if not isinstance(evaluation, dict):
        return False
    return evaluation.get("harness") is True and evaluation.get("autoApprove") is True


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
) -> dict[str, object]:
    """Create one research run per question through the normal run path."""

    chosen = select_questions(question_ids)
    chosen_fault = require_fault(fault)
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
        run = await repo.create_run(
            question=item.question,
            configuration={
                "depth": "survey",
                "sources": "mixed",
                "budget": "standard",
                "evaluation": evaluation,
            },
        )
        run_ids[item.id] = str(run.id)
    return {"suiteVersion": SUITE_VERSION, "runIds": run_ids}


async def result_rows(session: AsyncSession, question_id: str | None = None) -> list[dict[str, object]]:
    await ensure_scored(session)
    statement = select(EvaluationResult).order_by(EvaluationResult.created_at.asc())
    if question_id is not None:
        statement = statement.where(EvaluationResult.question_id == question_id)
    rows = list((await session.scalars(statement)).all())
    return [_public_row(row) for row in rows]


async def ensure_scored(session: AsyncSession) -> None:
    """Store a result row for each terminal harness run that does not have one."""

    runs = await _evaluation_runs(session)
    existing = set((await session.scalars(select(EvaluationResult.run_id))).all())
    if session.in_transaction():
        await session.commit()
    for run in runs:
        if run.id in existing or run.status not in _TERMINAL:
            continue
        await _write_score(session, run)


async def _write_score(session: AsyncSession, run: ResearchRun) -> None:
    question_id = _question_id(run)
    question = question_by_id(question_id) if question_id else None
    if question is None:
        return
    repo = ResearchRepository(session)
    evidence = await repo.list_evidence(run.id)
    sources = await repo.list_sources(run.id)
    tasks = await repo.list_tasks(run.id)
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
    metric_values = {
        "status": status,
        "completion": "yes" if completed else "no",
        "coverage": {"supported": facts_supported, "required": facts_required},
        "citationPrecision": {"supported": citation_supported, "sampled": citation_sampled},
        "citationCompleteness": {"cited": complete_cited, "factual": complete_factual},
        "toolCalls": run.tool_call_count,
        "iterations": run.iteration_count,
        "durationMs": _duration_ms(run),
        "taskDurationsMs": _task_durations(tasks),
        "costEstimate": None if run.cost_estimate is None else str(run.cost_estimate),
        "providerCost": provider_cost,
        "recovery": recovery_label(dict(run.configuration)),
    }
    judge_outputs = {
        "model": "deterministic",
        "promptVersion": "axiom-judge-none",
        "rubricVersion": SUITE_VERSION,
        "rubric": question.rubric,
        "semanticCheck": False,
    }
    row = EvaluationResult(
        id=uuid.uuid4(),
        suite_version=SUITE_VERSION,
        question_id=question.id,
        run_id=run.id,
        metric_values=metric_values,
        judge_outputs=judge_outputs,
        created_at=datetime.now(timezone.utc),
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


async def _evaluation_runs(session: AsyncSession) -> list[ResearchRun]:
    rows = list(
        (
            await session.scalars(
                select(ResearchRun).order_by(ResearchRun.created_at.asc(), ResearchRun.id.asc())
            )
        ).all()
    )
    return [run for run in rows if _is_harness(run)]


async def scored_fixture(session: AsyncSession) -> dict[str, object]:
    await ensure_scored(session)
    runs = await _evaluation_runs(session)
    rows = list(
        (await session.scalars(select(EvaluationResult).order_by(EvaluationResult.created_at.asc()))).all()
    )
    by_run = {row.run_id: row for row in rows}
    latest: dict[str, EvaluationResult] = {}
    for run in runs:
        if run.status not in _TERMINAL:
            continue
        row = by_run.get(run.id)
        if row is None:
            continue
        latest[row.question_id] = row
    scores = {question_id: _score(row) for question_id, row in latest.items()}
    return assemble_fixture(
        QUESTIONS,
        scores,
        _history(runs),
        provider_cost=any(_provider_cost(run) for run in runs if run.status in _TERMINAL),
        recovery=recovery_bars(runs),
    )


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


def _field(item: object, name: str) -> object:
    if isinstance(item, dict):
        return item.get(name)
    return getattr(item, name, None)


__all__ = [
    "UnknownQuestion",
    "auto_approve_enabled",
    "result_rows",
    "score_from_run",
    "scored_fixture",
    "select_questions",
    "start_suite",
]
