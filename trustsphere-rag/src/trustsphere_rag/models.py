from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def stable_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class EvidenceSource:
    source_id: str
    source_type: str
    fact_keys: tuple[str, ...]
    facts: dict[str, Any]
    provenance: str
    synthetic: bool = False

    def __post_init__(self) -> None:
        if not self.source_id or not self.source_type or not self.provenance:
            raise ValueError("Evidence sources require id, type, and provenance")
        if not self.fact_keys:
            raise ValueError(f"Evidence source {self.source_id} has no fact keys")
        if set(self.fact_keys) != set(self.facts):
            raise ValueError(
                f"Evidence source {self.source_id} fact_keys do not match facts"
            )

    def prompt_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "source_type": self.source_type,
            "facts": self.facts,
            "provenance": self.provenance,
            "synthetic": self.synthetic,
        }


@dataclass(frozen=True)
class EvidenceBundle:
    subject_id: str
    question: str
    policy_id: str
    as_of: str
    access_scope: str
    sources: tuple[EvidenceSource, ...]

    def __post_init__(self) -> None:
        if not self.subject_id or not self.question or not self.policy_id:
            raise ValueError("Evidence bundle is missing required identity fields")
        source_ids = [source.source_id for source in self.sources]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("Evidence bundle contains duplicate source IDs")
        if source_ids != sorted(source_ids):
            raise ValueError("Evidence sources must be sorted by source_id")

    @property
    def source_ids(self) -> tuple[str, ...]:
        return tuple(source.source_id for source in self.sources)

    @property
    def bundle_hash(self) -> str:
        return stable_hash(self.prompt_dict())

    def prompt_dict(self) -> dict[str, Any]:
        return {
            "subject_id": self.subject_id,
            "question": self.question,
            "policy_id": self.policy_id,
            "as_of": self.as_of,
            "access_scope": self.access_scope,
            "sources": [source.prompt_dict() for source in self.sources],
        }


@dataclass(frozen=True)
class Statement:
    text: str
    fact_keys: tuple[str, ...]
    source_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("Statement text must not be empty")


@dataclass(frozen=True)
class Explanation:
    summary: Statement
    claims: tuple[Statement, ...] = field(default_factory=tuple)
    missing_data: tuple[Statement, ...] = field(default_factory=tuple)
    next_checks: tuple[Statement, ...] = field(default_factory=tuple)
    human_review_required: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class GenerationResult:
    explanation: Explanation
    generation_mode: str
    validation_status: str
    prompt_version: str
    model_name: str | None = None
    model_version: str | None = None
    model_request_id: str | None = None
    fallback_reason: str | None = None

    @property
    def response_hash(self) -> str:
        return stable_hash(self.explanation.to_dict())

