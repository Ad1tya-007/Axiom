"""Deterministic fixtures. Nothing here opens a socket."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, get_args, get_origin

from pydantic import BaseModel, ValidationError

from app.domain.graph_validation import DEPTH_RESEARCH_TASKS
from app.domain.schemas import Plan, Task
from app.agents.providers.base import ProviderMeta, SearchHit
from app.evaluation.fault_injection import consume_malformed

SourceClass = Literal["open-web", "primary"]


@dataclass(frozen=True)
class FixtureDocument:
    doc_id: str
    theme: str
    title: str
    url: str
    snippet: str
    text: str
    source_class: SourceClass
    html: str | None = None


def _doc(
    doc_id: str,
    theme: str,
    title: str,
    slug: str,
    snippet: str,
    source_class: SourceClass,
    html: str | None = None,
) -> FixtureDocument:
    return FixtureDocument(
        doc_id=doc_id,
        theme=theme,
        title=title,
        url=f"https://example.org/{slug}",
        snippet=snippet,
        text=f"{title}. {snippet}",
        source_class=source_class,
        html=html,
    )


CORPUS: tuple[FixtureDocument, ...] = (
    _doc(
        "checkpoint-notes",
        "technical",
        "Checkpoint replay after a worker dies",
        "docs/checkpoint-replay",
        "A completed task is not run again. A tool that returned before the commit can run twice.",
        "primary",
        html=(
            "<html><head><title>Checkpoint replay after a worker dies</title>"
            '<link rel="canonical" href="https://example.org/docs/checkpoint-replay">'
            "</head><body><script>alert(1)</script><style>p{}</style>"
            "<p>A completed task is not run again. A tool that returned before the commit can run twice.</p>"
            "</body></html>"
        ),
    ),
    _doc(
        "checkpoint-blog",
        "technical",
        "A notebook on replay boundaries",
        "notes/checkpoint-replay",
        "The blog restates the replay boundary without the engine's own commit rule.",
        "open-web",
    ),
    _doc(
        "grid-report",
        "factual",
        "Grid operator incident note",
        "records/grid-incident",
        "The operator's note lists the outage window and the published megawatt figure.",
        "primary",
    ),
    _doc(
        "grid-writeup",
        "factual",
        "Independent writeup of the same outage",
        "notes/grid-incident",
        "A second account agrees on the window and disagrees on the cause.",
        "open-web",
    ),
    _doc(
        "immune-review",
        "science",
        "How vaccines are described in reviews",
        "reviews/immune-memory",
        "Reviews describe immune memory. This is not medical advice.",
        "primary",
    ),
    _doc(
        "archive-charter",
        "history",
        "Charter text from the archive",
        "archive/charter",
        "The archive copy is the text later summaries quote.",
        "primary",
    ),
    _doc(
        "magazine-charter",
        "history",
        "Magazine retelling of the charter",
        "notes/charter",
        "The magazine adds a motive the charter text does not state.",
        "open-web",
    ),
    _doc(
        "release-notes",
        "current",
        "Current release notes",
        "releases/current",
        "The notes name the version and the date it was published.",
        "primary",
    ),
    _doc(
        "release-news",
        "current",
        "News brief on the current release",
        "notes/current-release",
        "The brief repeats the version and adds a claim the notes do not make.",
        "open-web",
    ),
)


def _digest(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


_UNTRUSTED_QUESTION = re.compile(
    r"<untrusted_question\b[^>]*>\s*(.*?)\s*</untrusted_question>",
    re.DOTALL,
)


def _question_from_content(content: str) -> str | None:
    match = _UNTRUSTED_QUESTION.search(content)
    if match is not None:
        return match.group(1).strip() or None
    stripped = content.strip()
    if stripped.startswith("<untrusted_"):
        return None
    return stripped or None


def _context(messages: Sequence[Mapping[str, object]]) -> tuple[str, str, str]:
    question = "research question"
    depth = "survey"
    task_id = "plan"
    found_question = False
    for message in messages:
        content = message.get("content")
        if (
            message.get("role") == "user"
            and isinstance(content, str)
            and content.strip()
            and not found_question
        ):
            extracted = _question_from_content(content)
            if extracted:
                question = extracted
                found_question = "<untrusted_question" in content
        if isinstance(message.get("depth"), str):
            depth = str(message["depth"])
        if isinstance(message.get("task_id"), str):
            task_id = str(message["task_id"])
    return question, depth, task_id


class DemoProvider:
    """Fixture plans, hits, and page text. The fault hook stays off unless named."""

    def complete_structured(
        self,
        schema: type[BaseModel],
        messages: Sequence[Mapping[str, object]],
        *,
        fault: str | None = None,
    ) -> BaseModel | str:
        if fault == "malformed_json" or consume_malformed():
            return "{not-json"
        question, depth, task_id = _context(messages)
        if schema is Plan:
            return _plan(question, depth, task_id)
        payload = _payload_for_schema(schema, question, task_id)
        return schema.model_validate(payload)

    def search(
        self,
        query: str,
        max_results: int,
        *,
        sources: str = "mixed",
        search_depth: str = "basic",
        question: str = "",
        task_id: str = "",
    ) -> list[SearchHit]:
        del search_depth
        chosen = _select(query, sources, question, task_id)
        return [_hit(document) for document in chosen[:max_results]]

    def page_text(self, url: str) -> str:
        for document in CORPUS:
            if document.url == url:
                return document.text
        return _digest(url)


def _plan(question: str, depth: str, task_id: str) -> Plan:
    count = DEPTH_RESEARCH_TASKS.get(depth, 3)
    ordered = _select(question, "mixed", question, task_id)
    research_ids = [f"research-{index}" for index in range(1, count + 1)]
    tasks: list[Task] = []
    for index, research_id in enumerate(research_ids):
        document = ordered[index % len(ordered)]
        tasks.append(
            Task(
                id=research_id,
                task_type="research",
                title=document.title,
                question=question[:4000],
                dependencies=[] if index == 0 else [research_ids[index - 1]],
                expected_evidence=document.snippet,
                assigned_role="researcher",
            )
        )
    tasks.append(
        Task(
            id="critic",
            task_type="critic",
            title="Check the evidence",
            question=question[:4000],
            dependencies=research_ids,
            expected_evidence="unsupported claims and gaps",
            assigned_role="critic",
        )
    )
    tasks.append(
        Task(
            id="synthesis",
            task_type="synthesis",
            title="Write the report",
            question=question[:4000],
            dependencies=["critic"],
            expected_evidence="a cited report",
            assigned_role="synthesizer",
        )
    )
    return Plan(tasks=tasks)


def _select(query: str, sources: str, question: str, task_id: str) -> list[FixtureDocument]:
    seed = _digest(question, task_id, query)
    documents = list(CORPUS)
    if sources == "primary":
        documents = [item for item in documents if item.source_class == "primary"]
    elif sources == "open-web":
        documents = [item for item in documents if item.source_class == "open-web"]
    documents.sort(key=lambda item: (_digest(seed, item.doc_id), item.doc_id))
    return documents


def _hit(document: FixtureDocument) -> SearchHit:
    return SearchHit(
        title=document.title,
        url=document.url,
        snippet=document.snippet,
        domain="example.org",
        source_class=document.source_class,
        provider=ProviderMeta(),
    )


def _payload_for_schema(schema: type[BaseModel], question: str, task_id: str) -> dict[str, object]:
    payload: dict[str, object] = {}
    for name, field in schema.model_fields.items():
        if not field.is_required():
            continue
        payload[name] = _sample(field.annotation, f"{question}|{task_id}|{name}")
    try:
        schema.model_validate(payload)
    except ValidationError:
        raise
    return payload


def _sample(annotation: object, seed: str) -> object:
    if annotation is str:
        return f"Simulated answer {_digest(seed)[:12]}"
    if annotation is int:
        return 1
    if annotation is bool:
        return False
    origin = get_origin(annotation)
    if origin is Literal:
        return get_args(annotation)[0]
    if origin is list:
        return []
    if origin is dict:
        return {}
    args = [arg for arg in get_args(annotation) if arg is not type(None)]
    if args and origin is not None:
        return _sample(args[0], seed)
    return f"Simulated answer {_digest(seed)[:12]}"
