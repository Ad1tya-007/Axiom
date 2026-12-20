"""Evaluation suite routes. The worker still runs each research run."""

from __future__ import annotations

import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import ApiError
from app.auth.dependencies import require_admin
from app.domain.schemas import SupportedModel
from app.evaluation.dataset import question_by_id
from app.evaluation.fault_injection import UnknownFault
from app.evaluation.runner import (
    LiveModeUnavailable,
    UnknownQuestion,
    result_rows,
    scored_fixture,
    start_suite,
)
from app.persistence.models import User
from app.persistence.session import get_sessionmaker

router = APIRouter(prefix="/api")

EvaluationScope = Literal["benchmarks", "runs", "all"]


class EvaluationRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    question_ids: Literal["all"] | list[str] = Field(alias="questionIds")
    auto_approve: bool = Field(default=False, alias="autoApprove")
    fault: str | None = Field(default=None, alias="fault")
    model: SupportedModel | None = Field(default=None, alias="model")
    depth: Literal["survey", "standard", "deep"] = Field(default="survey", alias="depth")
    budget: Literal["tight", "standard", "extended"] = Field(default="standard", alias="budget")
    mode: Literal["auto", "demo", "live"] = Field(default="auto", alias="mode")


async def get_session() -> AsyncSession:
    maker = get_sessionmaker()
    async with maker() as session:
        yield session


@router.post("/evaluations/run")
async def run_evaluations(
    body: EvaluationRunRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    admin: Annotated[User, Depends(require_admin)],
) -> JSONResponse:
    try:
        payload = await start_suite(
            session,
            body.question_ids,
            auto_approve=body.auto_approve,
            fault=body.fault,
            model=body.model,
            depth=body.depth,
            budget=body.budget,
            mode=body.mode,
            user_id=admin.id,
        )
    except UnknownFault as exc:
        raise ApiError(422, "validation_error", f"Unknown fault {exc.fault}.") from exc
    except LiveModeUnavailable as exc:
        raise ApiError(422, "validation_error", str(exc)) from exc
    except UnknownQuestion as exc:
        message = "Unknown question id." if exc.question_id else "questionIds is empty."
        if exc.question_id:
            message = f"Unknown question id {exc.question_id}."
        raise ApiError(422, "validation_error", message) from exc
    return JSONResponse(status_code=202, content=payload)


@router.get("/evaluations/results")
async def evaluation_results(
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    question_id: Annotated[str | None, Query(alias="questionId")] = None,
    scope: Annotated[EvaluationScope, Query()] = "benchmarks",
) -> JSONResponse:
    if question_id is not None:
        if question_by_id(question_id) is None:
            raise ApiError(404, "not_found", f"Unknown question id {question_id}.")
        return JSONResponse(content=await result_rows(session, question_id))
    return JSONResponse(content=await scored_fixture(session, scope=scope))


@router.get("/evaluations/export")
async def export_evaluations(
    session: Annotated[AsyncSession, Depends(get_session)],
    _admin: Annotated[User, Depends(require_admin)],
    scope: Annotated[EvaluationScope, Query()] = "all",
) -> Response:
    rows = await result_rows(session, scope=scope)
    body = "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows)
    return Response(content=body, media_type="application/x-ndjson")
