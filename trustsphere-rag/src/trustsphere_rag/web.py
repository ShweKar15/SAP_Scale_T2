from __future__ import annotations

import asyncio
import copy
import hashlib
import logging
import math
import os
import secrets
import time
import uuid
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

import anyio
from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .config import (
    AICoreSettings,
    HanaSettings,
    load_env_file,
    load_runtime_environment,
)
from .evidence import (
    SourceDataModeError,
    SourceProvenanceError,
    bundle_from_payload,
    require_accepted_investigation_data_mode,
    source_data_classification,
    source_data_label,
    source_data_mode,
    source_from_retrieved_chunk,
)
from .hana import HanaVectorStore
from .live_hana import build_live_hana_payload
from .models import EvidenceBundle, GenerationResult, stable_hash
from .pipeline import audit_record, explain
from .prompt import PROMPT_VERSION
from .sap_ai import SapOrchestrationClient
from .validation import render_explanation


LOGGER = logging.getLogger("trustsphere_rag.web")
RATE_LIMIT_PER_MINUTE = 80
RATE_LIMIT_WINDOW_SECONDS = 60.0
MAX_EXPLAIN_CONCURRENCY = 2
MAX_EXPLAIN_ADMISSION = 8
LOCALHOST_ORIGINS = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
)


class ExplanationIntent(str, Enum):
    WHY_PRIORITISED = "WHY_PRIORITISED"
    WHAT_TO_VERIFY = "WHAT_TO_VERIFY"
    MISSING_INFORMATION = "MISSING_INFORMATION"


INTENT_QUESTIONS = {
    ExplanationIntent.WHY_PRIORITISED: "Why is this alert prioritised?",
    ExplanationIntent.WHAT_TO_VERIFY: (
        "What source evidence should the investigator verify next?"
    ),
    ExplanationIntent.MISSING_INFORMATION: (
        "What information is missing from the retrieved evidence?"
    ),
}


class DecisionAction(str, Enum):
    REQUEST_INFORMATION = "REQUEST_INFORMATION"
    ESCALATE_REVIEW = "ESCALATE_REVIEW"
    MONITOR = "MONITOR"


class ExplainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: ExplanationIntent


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: DecisionAction
    rationale: str = Field(min_length=20, max_length=2000)
    evidence_acknowledged: Literal[True]
    cited_evidence_ids: list[str] = Field(min_length=1, max_length=20)

    @field_validator("rationale")
    @classmethod
    def normalized_rationale(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if len(normalized) < 20:
            raise ValueError("rationale must contain at least 20 non-whitespace characters")
        return normalized

    @field_validator("cited_evidence_ids")
    @classmethod
    def unique_evidence_ids(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value]
        if any(not item or len(item) > 160 for item in normalized):
            raise ValueError("cited evidence IDs must contain 1 to 160 characters")
        if len(normalized) != len(set(normalized)):
            raise ValueError("cited evidence IDs must be unique")
        return sorted(normalized)


@dataclass(frozen=True)
class WebSettings:
    snapshot_path: Path
    live_env_file: Path | None = None
    live_from_environment: bool = False
    allow_non_real_test_data: bool = False
    principal_id: str = "demo-analyst"
    access_scope: str = "PUBLIC_DEMO"
    region: str = "GLOBAL"
    corpus_id: str = "trustsphere-investigation-v1"
    embedding_model: str = "text-embedding-3-small"
    embedding_version: str = "latest"
    chat_model: str = "gpt-4o-mini"
    chat_version: str = "latest"
    min_similarity: float = 0.25
    top_k: int = 4
    sap_timeout_seconds: int = 45
    success_cache_ttl_seconds: float = 60.0
    fallback_cache_ttl_seconds: float = 10.0
    cache_max_entries: int = 256

    def __post_init__(self) -> None:
        if self.live_env_file is not None and self.live_from_environment:
            raise ValueError(
                "Choose either a live credential file or process-environment "
                "credentials, not both"
            )
        if self.allow_non_real_test_data and self.live_mode:
            raise ValueError(
                "The non-real test-data override cannot be enabled in live mode"
            )

    @property
    def live_mode(self) -> bool:
        return self.live_env_file is not None or self.live_from_environment

    @classmethod
    def from_environment(
        cls,
        values: dict[str, str] | None = None,
    ) -> "WebSettings":
        values = values if values is not None else dict(os.environ)
        workspace_root = Path(__file__).resolve().parents[3]
        default_snapshot = (
            workspace_root
            / "trustsphere-pivot"
            / "run-output"
            / "triage_snapshot.json"
        )
        live_env = values.get("TRUSTSPHERE_RAG_ENV_FILE", "").strip()
        live_from_environment_raw = values.get(
            "TRUSTSPHERE_RAG_LIVE_FROM_ENV",
            "false",
        ).strip().lower()
        if live_from_environment_raw not in {
            "0",
            "1",
            "false",
            "true",
            "no",
            "yes",
        }:
            raise ValueError(
                "TRUSTSPHERE_RAG_LIVE_FROM_ENV must be true or false"
            )
        live_from_environment = live_from_environment_raw in {"1", "true", "yes"}
        return cls(
            snapshot_path=Path(
                values.get("TRUSTSPHERE_RAG_SNAPSHOT", str(default_snapshot))
            ).expanduser(),
            live_env_file=Path(live_env).expanduser() if live_env else None,
            live_from_environment=live_from_environment,
            principal_id=values.get(
                "TRUSTSPHERE_RAG_PRINCIPAL",
                "demo-analyst",
            ),
            access_scope=values.get(
                "TRUSTSPHERE_RAG_ACCESS_SCOPE",
                "PUBLIC_DEMO",
            ),
            region=values.get("TRUSTSPHERE_RAG_REGION", "GLOBAL"),
        )


class ApiProblem(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retry_after: int | None = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retry_after = retry_after


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    remaining: int
    retry_after: int


class SlidingWindowLimiter:
    """Strict, process-wide rolling-window limiter for one ASGI worker."""

    def __init__(
        self,
        limit: int = RATE_LIMIT_PER_MINUTE,
        window_seconds: float = RATE_LIMIT_WINDOW_SECONDS,
        *,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.limit = limit
        self.window_seconds = window_seconds
        self.clock = clock
        self._events: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def consume(self) -> RateLimitDecision:
        now = self.clock()
        cutoff = now - self.window_seconds
        async with self._lock:
            while self._events and self._events[0] <= cutoff:
                self._events.popleft()
            if len(self._events) >= self.limit:
                retry_after = max(
                    1,
                    math.ceil(self.window_seconds - (now - self._events[0])),
                )
                return RateLimitDecision(False, 0, retry_after)
            self._events.append(now)
            remaining = self.limit - len(self._events)
            reset = max(
                1,
                math.ceil(self.window_seconds - (now - self._events[0])),
            )
            return RateLimitDecision(True, remaining, reset)


class ExplainAdmissionGate:
    """Bounds both active blocking calls and the number waiting for them."""

    def __init__(
        self,
        *,
        max_concurrency: int = MAX_EXPLAIN_CONCURRENCY,
        admission_limit: int = MAX_EXPLAIN_ADMISSION,
    ):
        if max_concurrency < 1 or admission_limit < max_concurrency:
            raise ValueError("Invalid explanation concurrency configuration")
        self._limiter = anyio.CapacityLimiter(max_concurrency)
        self._admission_limit = admission_limit
        self._admitted = 0
        self._lock = asyncio.Lock()

    async def run(self, function: Callable[[], Any]) -> Any:
        async with self._lock:
            if self._admitted >= self._admission_limit:
                raise ApiProblem(
                    503,
                    "explanation_capacity_exhausted",
                    "The explanation service is busy. Retry shortly.",
                    retry_after=2,
                )
            self._admitted += 1
        try:
            return await anyio.to_thread.run_sync(
                function,
                abandon_on_cancel=False,
                limiter=self._limiter,
            )
        finally:
            async with self._lock:
                self._admitted -= 1


@dataclass(frozen=True)
class ComputedExplanation:
    bundle: EvidenceBundle
    result: GenerationResult
    warnings: tuple[dict[str, str], ...]
    retrieval_status: str


@dataclass(frozen=True)
class _CacheEntry:
    value: ComputedExplanation
    expires_at: float


class SingleFlightTTLCache:
    def __init__(
        self,
        *,
        max_entries: int,
        success_ttl_seconds: float,
        fallback_ttl_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._max_entries = max_entries
        self._success_ttl = success_ttl_seconds
        self._fallback_ttl = fallback_ttl_seconds
        self._clock = clock
        self._entries: OrderedDict[str, _CacheEntry] = OrderedDict()
        self._inflight: dict[str, asyncio.Task[ComputedExplanation]] = {}
        self._lock = asyncio.Lock()

    async def get_or_create(
        self,
        key: str,
        factory: Callable[[], Awaitable[ComputedExplanation]],
    ) -> tuple[ComputedExplanation, str]:
        now = self._clock()
        async with self._lock:
            self._purge_expired(now)
            entry = self._entries.get(key)
            if entry is not None:
                self._entries.move_to_end(key)
                return entry.value, "HIT"
            task = self._inflight.get(key)
            if task is not None:
                status = "SINGLE_FLIGHT"
            else:
                task = asyncio.create_task(self._produce(key, factory))
                self._inflight[key] = task
                status = "MISS"
        return await asyncio.shield(task), status

    async def _produce(
        self,
        key: str,
        factory: Callable[[], Awaitable[ComputedExplanation]],
    ) -> ComputedExplanation:
        try:
            value = await factory()
            ttl = (
                self._success_ttl
                if value.result.validation_status == "PASSED"
                else self._fallback_ttl
            )
            async with self._lock:
                self._entries[key] = _CacheEntry(
                    value=value,
                    expires_at=self._clock() + ttl,
                )
                self._entries.move_to_end(key)
                while len(self._entries) > self._max_entries:
                    self._entries.popitem(last=False)
            return value
        finally:
            async with self._lock:
                self._inflight.pop(key, None)

    def _purge_expired(self, now: float) -> None:
        expired = [
            key
            for key, entry in self._entries.items()
            if entry.expires_at <= now
        ]
        for key in expired:
            self._entries.pop(key, None)


# Explicit response allowlist. Company names are intentionally excluded even
# when they are present in the source snapshot.
ALERT_LIST_FIELDS = (
    "queue_rank",
    "alert_id",
    "alert_uuid",
    "alert_type",
    "alert_status",
    "alert_created_at",
    "sla_due_at",
    "sla_breached",
    "transaction_id",
    "transaction_ref",
    "amount_usd",
    "currency_original",
    "initiated_at",
    "originator_company_id",
    "beneficiary_company_id",
    "originator_kyc_status",
    "beneficiary_kyc_status",
    "originator_pep",
    "beneficiary_pep",
    "originator_sanctions",
    "beneficiary_sanctions",
    "originator_adverse_media",
    "beneficiary_adverse_media",
    "origin_country_code",
    "destination_country_code",
    "origin_fatf_status",
    "destination_fatf_status",
    "origin_country_risk",
    "destination_country_risk",
    "regulatory_exposure_band",
    "urgency_band",
    "monetary_exposure_band",
    "amount_percentile",
    "reason_codes",
    "related_alert_count",
    "unresolved_entity_flag",
)


class SnapshotRepository:
    def __init__(
        self,
        path: Path,
        *,
        allow_non_real_test_data: bool = False,
    ):
        self.path = path.resolve()
        self.allow_non_real_test_data = allow_non_real_test_data
        try:
            import json

            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RuntimeError("Unable to load the configured queue snapshot") from exc
        self._initialize(payload)

    @classmethod
    def from_payload(
        cls,
        payload: dict[str, Any],
        *,
        allow_non_real_test_data: bool = False,
    ) -> "SnapshotRepository":
        repository = cls.__new__(cls)
        repository.path = None
        repository.allow_non_real_test_data = allow_non_real_test_data
        repository._initialize(copy.deepcopy(payload))
        return repository

    def _initialize(self, payload: dict[str, Any]) -> None:
        if not isinstance(payload, dict):
            raise RuntimeError("Queue payload must be a JSON object")
        self.payload = payload
        queue = self.payload.get("queue") or {}
        rows = queue.get("rows")
        if not isinstance(rows, list):
            raise RuntimeError("Queue snapshot has no visible row list")
        self.rows = sorted(rows, key=lambda row: int(row.get("queue_rank", 0)))
        self.by_alert_id: dict[int, dict[str, Any]] = {}
        for row in self.rows:
            try:
                alert_id = int(row["alert_id"])
            except (KeyError, TypeError, ValueError) as exc:
                raise RuntimeError("Queue snapshot contains an invalid alert ID") from exc
            if alert_id in self.by_alert_id:
                raise RuntimeError("Queue snapshot contains duplicate alert IDs")
            self.by_alert_id[alert_id] = row
        self.snapshot_version = str(self.payload.get("snapshot_version") or "unknown")
        self.generated_at = str(self.payload.get("generated_at") or "unknown")
        self.source_data_mode = source_data_mode(self.payload)
        self.source_data_label = source_data_label(self.payload)
        self.source = dict(self.payload.get("source") or {})
        policy = self.payload.get("policy") or {}
        self.policy_id = str(policy.get("id") or "unknown")
        self.policy = policy
        self.row_count = int(queue.get("row_count", len(self.rows)))
        self.visible_row_count = len(self.rows)
        self.upstream_truncated = bool(queue.get("truncated", False))

    @property
    def source_data_classification(self) -> str:
        return source_data_classification(self.payload)

    @property
    def investigation_operations_allowed(self) -> bool:
        try:
            require_accepted_investigation_data_mode(
                self.payload,
                allow_non_real_test_data=self.allow_non_real_test_data,
            )
        except (SourceDataModeError, SourceProvenanceError):
            return False
        return True

    def require_investigation_data(self) -> None:
        try:
            require_accepted_investigation_data_mode(
                self.payload,
                allow_non_real_test_data=self.allow_non_real_test_data,
            )
        except SourceProvenanceError as exc:
            raise ApiProblem(
                412,
                "challenge_provenance_required",
                (
                    "Organizer-provided challenge data is enabled only when "
                    "the snapshot records its SAP HANA schema, organizer "
                    "credential origin, read-only HANA SQL extraction method, "
                    "query ID, query SHA-256, snapshot version, and timezone-aware "
                    "generation time."
                ),
            ) from exc
        except SourceDataModeError as exc:
            raise ApiProblem(
                412,
                "investigation_source_required",
                (
                    "The configured snapshot is synthetic, fictional, or "
                    "a test fixture, or unclassified. Investigator operations "
                    "require an accepted real-data mode or a provenance-complete "
                    "organizer-provided challenge-data mode."
                ),
            ) from exc

    def row(self, alert_id: int) -> dict[str, Any]:
        self.require_investigation_data()
        row = self.by_alert_id.get(alert_id)
        if row is None:
            raise ApiProblem(
                404,
                "alert_not_found",
                "The alert is not present in the visible snapshot.",
            )
        return row

    def bundle(
        self,
        alert_id: int,
        question: str,
        *,
        access_scope: str,
        retrieved_sources: tuple[Any, ...] = (),
    ) -> EvidenceBundle:
        self.row(alert_id)
        return bundle_from_payload(
            self.payload,
            alert_id,
            question,
            access_scope=access_scope,
            retrieved_sources=retrieved_sources,
            allow_non_real_test_data=self.allow_non_real_test_data,
        )

    def list_alerts(self, *, after_rank: int, limit: int) -> dict[str, Any]:
        self.require_investigation_data()
        selected = [
            row for row in self.rows if int(row["queue_rank"]) > after_rank
        ][:limit]
        items = [
            {
                key: row[key]
                for key in ALERT_LIST_FIELDS
                if row.get(key) is not None
            }
            for row in selected
        ]
        last_rank = int(selected[-1]["queue_rank"]) if selected else None
        visible_has_more = bool(
            selected
            and any(int(row["queue_rank"]) > int(selected[-1]["queue_rank"]) for row in self.rows)
        )
        return {
            "data_mode": "snapshot",
            "source_data_mode": self.source_data_mode,
            "source_data_label": self.source_data_label,
            "source_data_classification": self.source_data_classification,
            "source": self.source,
            "snapshot_version": self.snapshot_version,
            "generated_at": self.generated_at,
            "policy_id": self.policy_id,
            "upstream_row_count": self.row_count,
            "visible_row_count": self.visible_row_count,
            "upstream_truncated": self.upstream_truncated,
            "items": items,
            "next_after_rank": last_rank if visible_has_more else None,
        }

    def detail(self, alert_id: int, *, access_scope: str) -> dict[str, Any]:
        bundle = self.bundle(
            alert_id,
            "Show the available source evidence for this alert.",
            access_scope=access_scope,
        )
        return {
            "data_mode": "snapshot",
            "source_data_mode": self.source_data_mode,
            "source_data_label": self.source_data_label,
            "source_data_classification": self.source_data_classification,
            "source": self.source,
            "subject_id": bundle.subject_id,
            "snapshot_version": self.snapshot_version,
            "generated_at": self.generated_at,
            "policy": self.policy,
            "evidence_sources": [source.prompt_dict() for source in bundle.sources],
            "live_rag_available": False,
        }


def _utc_naive(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def explanation_cache_key(
    *,
    bundle: EvidenceBundle,
    intent: ExplanationIntent,
    principal_hash: str,
    access_scope: str,
    region: str,
    corpus_id: str,
    embedding_model: str,
    embedding_version: str,
    chat_model: str,
    chat_version: str,
    min_similarity: float,
    top_k: int,
) -> str:
    return stable_hash(
        {
            "bundle_hash": bundle.bundle_hash,
            "intent": intent.value,
            "principal_hash": principal_hash,
            "access_scope_hash": stable_hash(access_scope),
            "region": region,
            "corpus_id": corpus_id,
            "embedding_model": embedding_model,
            "embedding_version": embedding_version,
            "chat_model": chat_model,
            "chat_version": chat_version,
            "prompt_version": PROMPT_VERSION,
            "min_similarity": min_similarity,
            "top_k": top_k,
        }
    )


class WebRuntime:
    def __init__(self, settings: WebSettings):
        self.settings = settings
        self.live_mode = settings.live_mode
        values: dict[str, str] = {}
        if self.live_mode:
            if settings.live_env_file is not None:
                values = load_env_file(settings.live_env_file)
                credential_source = "ENVIRONMENT_FILE_0600"
            else:
                values = load_runtime_environment()
                credential_source = "PROCESS_ENVIRONMENT_OR_SERVICE_BINDING"
            hana_settings = HanaSettings.from_values(values)
            live_payload = build_live_hana_payload(
                hana_settings,
                credential_source=credential_source,
            )
            self.repository = SnapshotRepository.from_payload(live_payload)
        else:
            self.repository = SnapshotRepository(
                settings.snapshot_path,
                allow_non_real_test_data=settings.allow_non_real_test_data,
            )
        self.gate = ExplainAdmissionGate()
        self.cache = SingleFlightTTLCache(
            max_entries=settings.cache_max_entries,
            success_ttl_seconds=settings.success_cache_ttl_seconds,
            fallback_ttl_seconds=settings.fallback_cache_ttl_seconds,
        )
        self.store: HanaVectorStore | None = None
        self.ai_settings: AICoreSettings | None = None
        self.audit_salt = secrets.token_hex(32)
        self.embedding_model = settings.embedding_model
        self.embedding_version = settings.embedding_version
        self.chat_model = settings.chat_model
        self.chat_version = settings.chat_version
        self._offline_audits: dict[str, list[dict[str, Any]]] = {}
        self._offline_audit_lock = asyncio.Lock()

        if self.live_mode:
            self.store = HanaVectorStore(hana_settings)
            self.ai_settings = AICoreSettings.from_values(values)
            self.audit_salt = (
                values.get("RAG_AUDIT_SALT")
                or os.environ.get("RAG_AUDIT_SALT")
                or ""
            )
            if not self.audit_salt:
                raise RuntimeError(
                    "RAG_AUDIT_SALT is required when live mode is configured"
                )
            self.embedding_model = values.get(
                "RAG_EMBEDDING_MODEL",
                settings.embedding_model,
            )
            self.embedding_version = values.get(
                "RAG_EMBEDDING_VERSION",
                settings.embedding_version,
            )
            self.chat_model = values.get("RAG_CHAT_MODEL", settings.chat_model)
            self.chat_version = values.get(
                "RAG_CHAT_VERSION",
                settings.chat_version,
            )

        self.principal_hash = hashlib.sha256(
            f"{self.audit_salt}:{settings.principal_id}".encode("utf-8")
        ).hexdigest()
        self.access_scope_hash = stable_hash(settings.access_scope)

    async def explanation(
        self,
        *,
        alert_id: int,
        intent: ExplanationIntent,
        http_request_id: str,
    ) -> dict[str, Any]:
        question = INTENT_QUESTIONS[intent]
        base_bundle = self.repository.bundle(
            alert_id,
            question,
            access_scope=self.settings.access_scope,
        )
        key = explanation_cache_key(
            bundle=base_bundle,
            intent=intent,
            principal_hash=self.principal_hash,
            access_scope=self.settings.access_scope,
            region=self.settings.region,
            corpus_id=self.settings.corpus_id,
            embedding_model=self.embedding_model,
            embedding_version=self.embedding_version,
            chat_model=self.chat_model,
            chat_version=self.chat_version,
            min_similarity=self.settings.min_similarity,
            top_k=self.settings.top_k,
        )

        async def factory() -> ComputedExplanation:
            return await self.gate.run(lambda: self._compute_sync(base_bundle))

        computed, cache_status = await self.cache.get_or_create(key, factory)
        audit = await self._write_delivery_audit(
            computed,
            cache_status=cache_status,
            http_request_id=http_request_id,
        )
        return {
            "subject_id": computed.bundle.subject_id,
            "intent": intent.value,
            "data_mode": "live_rag" if self.live_mode else "snapshot_offline",
            "source_data_mode": self.repository.source_data_mode,
            "source_data_label": self.repository.source_data_label,
            "source_data_classification": (
                self.repository.source_data_classification
            ),
            "snapshot_version": self.repository.snapshot_version,
            "generated_at": self.repository.generated_at,
            "bundle_hash": computed.bundle.bundle_hash,
            "generation_mode": computed.result.generation_mode,
            "validation_status": computed.result.validation_status,
            "prompt_version": computed.result.prompt_version,
            "model_name": computed.result.model_name,
            "model_version": computed.result.model_version,
            "model_request_id": computed.result.model_request_id,
            "fallback_reason": computed.result.fallback_reason,
            "retrieval_status": computed.retrieval_status,
            "cache_status": cache_status,
            "warnings": list(computed.warnings),
            "response_hash": computed.result.response_hash,
            "explanation": render_explanation(computed.result.explanation),
            "audit": audit,
        }

    def _compute_sync(self, base_bundle: EvidenceBundle) -> ComputedExplanation:
        if not self.live_mode:
            return ComputedExplanation(
                bundle=base_bundle,
                result=explain(base_bundle),
                warnings=(
                    {
                        "code": "offline_snapshot_mode",
                        "fallback": "deterministic_structured_evidence",
                    },
                ),
                retrieval_status="NOT_REQUESTED_OFFLINE",
            )

        assert self.ai_settings is not None
        assert self.store is not None
        warnings: list[dict[str, str]] = []
        retrieved = []
        retrieval_status = "FAILED_STRUCTURED_ONLY"
        try:
            client = SapOrchestrationClient(
                self.ai_settings,
                timeout_seconds=self.settings.sap_timeout_seconds,
            )
        except Exception as exc:
            LOGGER.warning("AI client initialization failed: %s", type(exc).__name__)
            fallback = replace(
                explain(base_bundle),
                validation_status="FALLBACK",
                fallback_reason="AI_CLIENT_UNAVAILABLE",
            )
            return ComputedExplanation(
                bundle=base_bundle,
                result=fallback,
                warnings=(
                    {
                        "code": "ai_client_unavailable",
                        "fallback": "deterministic_structured_evidence",
                    },
                ),
                retrieval_status=retrieval_status,
            )

        try:
            query_embedding = client.embed(
                base_bundle.question,
                model_name=self.embedding_model,
                model_version=self.embedding_version,
                input_type="query",
            )
            retrieved = self.store.search(
                query_embedding.vector,
                corpus_id=self.settings.corpus_id,
                region=self.settings.region,
                access_scope=self.settings.access_scope,
                embedding_model=self.embedding_model,
                embedding_version=self.embedding_version,
                as_of=base_bundle.as_of,
                min_similarity=self.settings.min_similarity,
                top_k=self.settings.top_k,
            )
            retrieval_status = "RETRIEVED" if retrieved else "NO_RELEVANT_CHUNKS"
        except Exception as exc:
            LOGGER.warning("Vector retrieval failed: %s", type(exc).__name__)
            warnings.append(
                {
                    "code": "vector_retrieval_failed",
                    "fallback": "structured_evidence_only",
                }
            )

        if retrieved:
            bundle = self.repository.bundle(
                int(base_bundle.subject_id.removeprefix("ALERT-")),
                base_bundle.question,
                access_scope=self.settings.access_scope,
                retrieved_sources=tuple(
                    source_from_retrieved_chunk(chunk) for chunk in retrieved
                ),
            )
        else:
            bundle = base_bundle
            if retrieval_status == "NO_RELEVANT_CHUNKS":
                warnings.append(
                    {
                        "code": "no_relevant_vector_chunks",
                        "fallback": "structured_evidence_only",
                    }
                )
        result = explain(
            bundle,
            ai_client=client,
            model_name=self.chat_model,
            model_version=self.chat_version,
        )
        return ComputedExplanation(
            bundle=bundle,
            result=result,
            warnings=tuple(warnings),
            retrieval_status=retrieval_status,
        )

    async def _write_delivery_audit(
        self,
        computed: ComputedExplanation,
        *,
        cache_status: str,
        http_request_id: str,
    ) -> dict[str, Any]:
        record = audit_record(
            computed.bundle,
            computed.result,
            principal_id=self.settings.principal_id,
            audit_salt=self.audit_salt,
        )
        record.update(
            {
                "http_request_id": http_request_id,
                "retrieval_status": computed.retrieval_status,
                "cache_status": cache_status,
            }
        )
        persistence = "MEMORY_DEMO"
        if self.live_mode:
            assert self.store is not None
            try:
                await anyio.to_thread.run_sync(
                    lambda: self.store.append_audit(record),
                    abandon_on_cancel=False,
                )
            except Exception as exc:
                LOGGER.error("Mandatory HANA audit write failed: %s", type(exc).__name__)
                raise ApiProblem(
                    503,
                    "audit_unavailable",
                    "The explanation was not delivered because its audit receipt "
                    "could not be persisted.",
                    retry_after=2,
                ) from exc
            persistence = "SAP_HANA"
        else:
            sanitized = self._sanitized_audit(record, persistence=persistence)
            async with self._offline_audit_lock:
                self._offline_audits.setdefault(computed.bundle.subject_id, []).insert(
                    0,
                    sanitized,
                )
        return {
            "request_id": record["request_id"],
            "persistence": persistence,
            "receipt_status": "APPENDED" if self.live_mode else "EPHEMERAL_DEMO",
        }

    @staticmethod
    def _sanitized_audit(
        record: dict[str, Any],
        *,
        persistence: str,
    ) -> dict[str, Any]:
        created = record["created_at"]
        created_at = created.isoformat() + "Z" if isinstance(created, datetime) else str(created)
        return {
            "request_id": record["request_id"],
            "created_at": created_at,
            "subject_id": record["subject_id"],
            "evidence_source_ids": record["evidence_source_ids"],
            "retrieved_chunk_ids": record["retrieved_chunk_ids"],
            "prompt_version": record["prompt_version"],
            "generation_mode": record["generation_mode"],
            "model_name": record.get("model_name"),
            "model_version": record.get("model_version"),
            "model_request_id": record.get("model_request_id"),
            "response_hash": record["response_hash"],
            "validation_status": record["validation_status"],
            "failure_code": record.get("failure_code"),
            "http_request_id": record.get("http_request_id"),
            "retrieval_status": record.get("retrieval_status"),
            "cache_status": record.get("cache_status"),
            "persistence": persistence,
        }

    async def audit(self, *, alert_id: int, limit: int) -> list[dict[str, Any]]:
        subject_id = self.repository.bundle(
            alert_id,
            "Read audit receipts.",
            access_scope=self.settings.access_scope,
        ).subject_id
        if not self.live_mode:
            async with self._offline_audit_lock:
                return list(self._offline_audits.get(subject_id, ()))[:limit]
        assert self.store is not None
        try:
            return await anyio.to_thread.run_sync(
                lambda: self.store.list_audit(
                    subject_id=subject_id,
                    principal_hash=self.principal_hash,
                    access_scope_hash=self.access_scope_hash,
                    limit=limit,
                ),
                abandon_on_cancel=False,
            )
        except Exception as exc:
            LOGGER.error("HANA audit read failed: %s", type(exc).__name__)
            raise ApiProblem(
                503,
                "audit_unavailable",
                "Audit receipts are temporarily unavailable.",
                retry_after=2,
            ) from exc

    async def append_decision(
        self,
        *,
        alert_id: int,
        decision: DecisionRequest,
    ) -> dict[str, Any]:
        self.repository.require_investigation_data()
        if not self.live_mode:
            raise ApiProblem(
                503,
                "live_persistence_required",
                "Decisions require explicitly configured SAP HANA persistence.",
            )
        assert self.store is not None
        bundle = self.repository.bundle(
            alert_id,
            "Record an investigator workbench decision.",
            access_scope=self.settings.access_scope,
        )
        unknown = set(decision.cited_evidence_ids).difference(bundle.source_ids)
        if unknown:
            raise ApiProblem(
                422,
                "unsupported_evidence_ids",
                "Every cited evidence ID must be present in the alert detail.",
            )
        created_at = datetime.now(timezone.utc).replace(tzinfo=None)
        record = {
            "decision_id": uuid.uuid4().hex,
            "created_at": created_at,
            "subject_id": bundle.subject_id,
            "action": decision.action.value,
            "rationale": decision.rationale,
            "evidence_acknowledged": True,
            "snapshot_version": self.repository.snapshot_version,
            "snapshot_as_of": _utc_naive(self.repository.generated_at),
            "policy_id": self.repository.policy_id,
            "principal_hash": self.principal_hash,
            "access_scope_hash": self.access_scope_hash,
            "cited_evidence_ids": decision.cited_evidence_ids,
        }
        try:
            await anyio.to_thread.run_sync(
                lambda: self.store.append_decision(record),
                abandon_on_cancel=False,
            )
        except Exception as exc:
            LOGGER.error("HANA decision write failed: %s", type(exc).__name__)
            raise ApiProblem(
                503,
                "decision_persistence_unavailable",
                "The decision was not saved. No success receipt was issued.",
                retry_after=2,
            ) from exc
        return {
            "decision_id": record["decision_id"],
            "created_at": created_at.isoformat() + "Z",
            "subject_id": record["subject_id"],
            "action": record["action"],
            "rationale": record["rationale"],
            "evidence_acknowledged": True,
            "snapshot_version": record["snapshot_version"],
            "snapshot_as_of": self.repository.generated_at,
            "policy_id": record["policy_id"],
            "principal_hash": record["principal_hash"],
            "cited_evidence_ids": record["cited_evidence_ids"],
            "persistence": "SAP_HANA",
            "receipt_status": "APPENDED",
        }

    async def decisions(self, *, alert_id: int, limit: int) -> list[dict[str, Any]]:
        self.repository.require_investigation_data()
        if not self.live_mode:
            raise ApiProblem(
                503,
                "live_persistence_required",
                "Decision history requires explicitly configured SAP HANA persistence.",
            )
        assert self.store is not None
        subject_id = self.repository.bundle(
            alert_id,
            "Read durable workbench decisions.",
            access_scope=self.settings.access_scope,
        ).subject_id
        try:
            return await anyio.to_thread.run_sync(
                lambda: self.store.list_decisions(
                    subject_id=subject_id,
                    access_scope_hash=self.access_scope_hash,
                    limit=limit,
                ),
                abandon_on_cancel=False,
            )
        except Exception as exc:
            LOGGER.error("HANA decision read failed: %s", type(exc).__name__)
            raise ApiProblem(
                503,
                "decision_persistence_unavailable",
                "Decision history is temporarily unavailable.",
                retry_after=2,
            ) from exc


def create_app(settings: WebSettings | None = None) -> FastAPI:
    settings = settings or WebSettings.from_environment()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        application.state.runtime = WebRuntime(settings)
        application.state.rate_limiter = SlidingWindowLimiter()
        yield

    application = FastAPI(
        title="TrustSphere Investigator API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if not settings.live_mode else None,
        redoc_url=None,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(LOCALHOST_ORIGINS),
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Request-ID"],
    )

    @application.middleware("http")
    async def request_boundary(request: Request, call_next: Callable[..., Awaitable[Any]]):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        request.state.request_id = request_id[:64]
        rate_decision: RateLimitDecision | None = None
        if request.url.path.startswith("/api/v1/"):
            rate_decision = await request.app.state.rate_limiter.consume()
            if not rate_decision.allowed:
                return JSONResponse(
                    status_code=429,
                    content={
                        "error": {
                            "code": "rate_limit_exceeded",
                            "message": (
                                "The shared API limit of 80 requests per rolling "
                                "minute has been reached."
                            ),
                            "request_id": request.state.request_id,
                        }
                    },
                    headers={
                        "Retry-After": str(rate_decision.retry_after),
                        "RateLimit-Limit": str(RATE_LIMIT_PER_MINUTE),
                        "RateLimit-Remaining": "0",
                        "X-Request-ID": request.state.request_id,
                    },
                )
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        if rate_decision is not None:
            response.headers["RateLimit-Limit"] = str(RATE_LIMIT_PER_MINUTE)
            response.headers["RateLimit-Remaining"] = str(rate_decision.remaining)
            response.headers["RateLimit-Reset"] = str(rate_decision.retry_after)
        return response

    @application.exception_handler(ApiProblem)
    async def api_problem_handler(request: Request, exc: ApiProblem):
        headers = {"X-Request-ID": getattr(request.state, "request_id", "unknown")}
        if exc.retry_after is not None:
            headers["Retry-After"] = str(exc.retry_after)
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "request_id": headers["X-Request-ID"],
                }
            },
            headers=headers,
        )

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, _exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_request",
                    "message": "The request did not match the API contract.",
                    "request_id": getattr(request.state, "request_id", "unknown"),
                }
            },
        )

    @application.exception_handler(Exception)
    async def unexpected_error_handler(request: Request, exc: Exception):
        LOGGER.exception(
            "Unhandled API error request_id=%s type=%s",
            getattr(request.state, "request_id", "unknown"),
            type(exc).__name__,
        )
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "The request could not be completed safely.",
                    "request_id": getattr(request.state, "request_id", "unknown"),
                }
            },
        )

    @application.get("/healthz")
    async def health(request: Request) -> dict[str, Any]:
        runtime: WebRuntime = request.app.state.runtime
        return {
            "status": "ok",
            "mode": "live_rag" if runtime.live_mode else "snapshot_offline",
            "source_data_mode": runtime.repository.source_data_mode,
            "source_data_label": runtime.repository.source_data_label,
            "source_data_classification": (
                runtime.repository.source_data_classification
            ),
            "investigation_operations_allowed": (
                runtime.repository.investigation_operations_allowed
            ),
            "source": runtime.repository.source,
            "snapshot_loaded": True,
            "snapshot_version": runtime.repository.snapshot_version,
            "generated_at": runtime.repository.generated_at,
            "durable_decisions": runtime.live_mode,
        }

    @application.get("/api/v1/alerts")
    async def alerts(
        request: Request,
        limit: int = Query(default=25, ge=1, le=50),
        after_rank: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        runtime: WebRuntime = request.app.state.runtime
        return runtime.repository.list_alerts(after_rank=after_rank, limit=limit)

    @application.get("/api/v1/alerts/{alert_id}")
    async def alert_detail(request: Request, alert_id: int) -> dict[str, Any]:
        runtime: WebRuntime = request.app.state.runtime
        detail = runtime.repository.detail(
            alert_id,
            access_scope=runtime.settings.access_scope,
        )
        detail["live_rag_available"] = runtime.live_mode
        return detail

    @application.post("/api/v1/alerts/{alert_id}/explanations")
    async def alert_explanation(
        request: Request,
        alert_id: int,
        payload: ExplainRequest,
    ) -> dict[str, Any]:
        runtime: WebRuntime = request.app.state.runtime
        return await runtime.explanation(
            alert_id=alert_id,
            intent=payload.intent,
            http_request_id=request.state.request_id,
        )

    @application.get("/api/v1/alerts/{alert_id}/audit")
    async def alert_audit(
        request: Request,
        alert_id: int,
        limit: int = Query(default=20, ge=1, le=100),
    ) -> dict[str, Any]:
        runtime: WebRuntime = request.app.state.runtime
        records = await runtime.audit(alert_id=alert_id, limit=limit)
        return {
            "subject_id": f"ALERT-{alert_id}",
            "persistence": "SAP_HANA" if runtime.live_mode else "MEMORY_DEMO",
            "records": records,
        }

    @application.post(
        "/api/v1/alerts/{alert_id}/decisions",
        status_code=201,
    )
    async def append_alert_decision(
        request: Request,
        alert_id: int,
        payload: DecisionRequest,
    ) -> dict[str, Any]:
        runtime: WebRuntime = request.app.state.runtime
        return await runtime.append_decision(
            alert_id=alert_id,
            decision=payload,
        )

    @application.get("/api/v1/alerts/{alert_id}/decisions")
    async def alert_decisions(
        request: Request,
        alert_id: int,
        limit: int = Query(default=20, ge=1, le=100),
    ) -> dict[str, Any]:
        runtime: WebRuntime = request.app.state.runtime
        records = await runtime.decisions(alert_id=alert_id, limit=limit)
        return {
            "subject_id": f"ALERT-{alert_id}",
            "persistence": "SAP_HANA",
            "records": records,
        }

    return application


app = create_app()
