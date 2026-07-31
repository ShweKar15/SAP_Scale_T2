from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Any

from .fallback import deterministic_explanation
from .models import EvidenceBundle, GenerationResult, stable_hash
from .prompt import PROMPT_VERSION
from .validation import (
    ExplanationValidationError,
    ground_model_explanation,
    parse_explanation,
    validate_explanation,
)


def explain(
    bundle: EvidenceBundle,
    *,
    ai_client: Any | None = None,
    model_name: str | None = None,
    model_version: str = "latest",
) -> GenerationResult:
    if ai_client is not None and model_name:
        try:
            response = ai_client.generate(
                bundle,
                model_name=model_name,
                model_version=model_version,
            )
            draft = parse_explanation(response.text)
            explanation = ground_model_explanation(draft, bundle)
            return GenerationResult(
                explanation=explanation,
                generation_mode="SAP_AI_CORE_ORCHESTRATION_V2",
                validation_status="PASSED",
                prompt_version=PROMPT_VERSION,
                model_name=response.model_name,
                model_version=model_version,
                model_request_id=response.request_id,
            )
        except Exception as exc:
            reason = type(exc).__name__
            if isinstance(exc, ExplanationValidationError):
                reason = f"VALIDATION_{reason}:{str(exc)[:240]}"
            fallback = deterministic_explanation(bundle)
            validate_explanation(fallback, bundle)
            return GenerationResult(
                explanation=fallback,
                generation_mode="DETERMINISTIC_FALLBACK",
                validation_status="FALLBACK",
                prompt_version=PROMPT_VERSION,
                fallback_reason=reason,
            )
    fallback = deterministic_explanation(bundle)
    validate_explanation(fallback, bundle)
    return GenerationResult(
        explanation=fallback,
        generation_mode="DETERMINISTIC_FALLBACK",
        validation_status="NOT_REQUESTED",
        prompt_version=PROMPT_VERSION,
        fallback_reason="AI_GENERATION_NOT_REQUESTED",
    )


def audit_record(
    bundle: EvidenceBundle,
    result: GenerationResult,
    *,
    principal_id: str,
    audit_salt: str,
) -> dict[str, Any]:
    if not principal_id or not audit_salt:
        raise ValueError("principal_id and audit_salt are required for audit")
    retrieved = [
        source.facts["retrieved.chunk_id"]
        for source in bundle.sources
        if source.source_type == "approved_document_chunk"
    ]
    return {
        "request_id": uuid.uuid4().hex,
        "created_at": datetime.now(timezone.utc).replace(tzinfo=None),
        "subject_id": bundle.subject_id,
        "principal_hash": hashlib.sha256(
            f"{audit_salt}:{principal_id}".encode("utf-8")
        ).hexdigest(),
        "access_scope_hash": stable_hash(bundle.access_scope),
        "bundle_hash": bundle.bundle_hash,
        "evidence_source_ids": list(bundle.source_ids),
        "retrieved_chunk_ids": sorted(retrieved),
        "prompt_version": result.prompt_version,
        "generation_mode": result.generation_mode,
        "model_name": result.model_name,
        "model_version": result.model_version,
        "model_request_id": result.model_request_id,
        "response_hash": result.response_hash,
        "validation_status": result.validation_status,
        "failure_code": result.fallback_reason,
    }
