"""Strict domain contracts for plans, evidence, and run creation.

These models name the same records as the database tables. They do not persist
anything. Graph cycle checks and state transitions are separate.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.security import normalize_domains

_TASK_ID = r"^[a-z][a-z0-9-]{0,31}$"
_ROLE_FOR_TYPE = {
    "research": "researcher",
    "critic": "critic",
    "synthesis": "synthesizer",
}


def _require_http_url(value: str) -> str:
    if len(value) > 2000:
        raise ValueError("url must be at most 2000 characters")
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("url must be an http or https URL")
    return value


class Task(BaseModel):
    """One planned task. Research, critic, and synthesis are the only types."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=_TASK_ID)
    task_type: Literal["research", "critic", "synthesis"]
    title: str = Field(min_length=1)
    question: str = Field(min_length=1, max_length=4000)
    dependencies: list[str] = Field(default_factory=list)
    expected_evidence: str = Field(min_length=1)
    assigned_role: Literal["researcher", "critic", "synthesizer"]

    @model_validator(mode="after")
    def role_matches_type(self) -> Task:
        expected = _ROLE_FOR_TYPE[self.task_type]
        if self.assigned_role != expected:
            raise ValueError(
                f"task {self.id} with type {self.task_type} requires role {expected}"
            )
        return self


class Plan(BaseModel):
    """A supervisor plan: 3–6 research tasks, one critic, and one synthesis task."""

    model_config = ConfigDict(extra="forbid")

    tasks: list[Task]

    @model_validator(mode="after")
    def task_counts(self) -> Plan:
        research = sum(task.task_type == "research" for task in self.tasks)
        critics = sum(task.task_type == "critic" for task in self.tasks)
        syntheses = sum(task.task_type == "synthesis" for task in self.tasks)
        if research < 3 or research > 6:
            raise ValueError("plan must contain 3 to 6 research tasks")
        if critics != 1:
            raise ValueError("plan must contain exactly one critic")
        if syntheses != 1:
            raise ValueError("plan must contain exactly one synthesis task")
        return self


SUPPORTED_MODELS: tuple[str, ...] = (
    "gpt-4o-mini",
    "gpt-4.1-mini",
    "gpt-4o",
    "gpt-4.1",
)
SupportedModel = Literal["gpt-4o-mini", "gpt-4.1-mini", "gpt-4o", "gpt-4.1"]


class RunConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    depth: Literal["survey", "standard", "deep"]
    sources: Literal["open-web", "primary", "mixed"]
    budget: Literal["tight", "standard", "extended"]
    model: SupportedModel | None = None
    require_plan_approval: bool | None = Field(default=None, alias="requirePlanApproval")
    allowed_domains: list[str] | None = Field(default=None, alias="allowedDomains")
    blocked_domains: list[str] | None = Field(default=None, alias="blockedDomains")

    @field_validator("allowed_domains", "blocked_domains")
    @classmethod
    def validate_domains(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        normalized = normalize_domains(value)
        return normalized or None


def parse_run_config(configuration: dict[str, object]) -> RunConfig:
    """Read the run knobs. Evaluation harness fields stay on the stored document."""

    allowed_keys = (
        "depth",
        "sources",
        "budget",
        "model",
        "requirePlanApproval",
        "require_plan_approval",
        "allowedDomains",
        "allowed_domains",
        "blockedDomains",
        "blocked_domains",
    )
    picked = {
        key: configuration[key]
        for key in allowed_keys
        if key in configuration and configuration[key] is not None
    }
    return RunConfig.model_validate(picked)


def plan_approval_required(configuration: object) -> bool:
    if not isinstance(configuration, dict):
        return False
    raw = configuration.get("requirePlanApproval")
    if raw is None:
        raw = configuration.get("require_plan_approval")
    return raw is True


def domain_policy_from_config(configuration: object) -> tuple[list[str], list[str]]:
    if not isinstance(configuration, dict):
        return [], []
    raw_allowed = configuration.get("allowedDomains")
    if raw_allowed is None:
        raw_allowed = configuration.get("allowed_domains")
    raw_blocked = configuration.get("blockedDomains")
    if raw_blocked is None:
        raw_blocked = configuration.get("blocked_domains")
    allowed = normalize_domains(raw_allowed) if isinstance(raw_allowed, list) else []
    blocked = normalize_domains(raw_blocked) if isinstance(raw_blocked, list) else []
    return allowed, blocked


class EditablePlanTask(BaseModel):
    """One human-editable research task submitted at the plan approval gate."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    id: str | None = Field(default=None, pattern=_TASK_ID)
    title: str = Field(min_length=1, max_length=300)
    question: str = Field(min_length=1, max_length=4000)
    dependencies: list[str] = Field(default_factory=list)
    expected_evidence: str = Field(
        default="a cited source bearing on the question",
        alias="expectedEvidence",
        min_length=1,
        max_length=1000,
    )


class CreateRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=4000)
    config: RunConfig


class WebSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    max_results: int = Field(ge=1, le=8)
    sources: Literal["open-web", "primary", "mixed"] = "mixed"
    search_depth: Literal["basic", "advanced"] = "basic"


class FetchPageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=2000)

    @field_validator("url")
    @classmethod
    def http_url(cls, value: str) -> str:
        return _require_http_url(value)


class CalculateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expression: str = Field(min_length=1, max_length=200)


class ToolCall(BaseModel):
    """One gateway call. Status matches the tool_calls table."""

    model_config = ConfigDict(extra="forbid")

    tool_name: Literal["web_search", "fetch_page", "calculate"]
    idempotency_key: str = Field(min_length=1, max_length=255)
    attempt: int = Field(ge=1)
    status: Literal["started", "committed"]
    request: WebSearchInput | FetchPageInput | CalculateInput


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=2000)
    canonical_url: str | None = None
    title: str = Field(min_length=1)
    domain: str = Field(min_length=1)
    publisher: str = Field(min_length=1)
    content_hash: str = Field(min_length=1, max_length=128)
    excerpt: str
    fetch_status: str = Field(min_length=1, max_length=32)
    metadata_json: dict[str, object] | None = None

    @field_validator("url")
    @classmethod
    def http_url(cls, value: str) -> str:
        return _require_http_url(value)

    @field_validator("canonical_url")
    @classmethod
    def http_canonical_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _require_http_url(value)


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(pattern=_TASK_ID)
    claim: str = Field(min_length=1)
    passage: str
    evidence_type: str = Field(min_length=1, max_length=64)
    support_status: str = Field(min_length=1, max_length=32)
    confidence: Decimal
    confidence_label: Literal["model_estimated"] = "model_estimated"


class ApprovalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "revise"]
    note: str = Field(default="", max_length=2000)


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")

    markdown: str
    structured_sections: dict[str, object]
    citation_map: dict[str, object]
