from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from .models import EvidenceBundle, EvidenceSource


ACCEPTED_REAL_DATA_MODES = frozenset(
    {
        "REAL_PUBLIC_DATASET",
        "REAL_PUBLIC_BLOCKCHAIN",
        "REAL_REGULATORY_DATA",
        "APPROVED_CUSTOMER_DATA",
    }
)
ORGANIZER_CHALLENGE_DATA_MODE = "ORGANIZER_PROVIDED_CHALLENGE_DATA"
ACCEPTED_INVESTIGATION_DATA_MODES = (
    ACCEPTED_REAL_DATA_MODES | {ORGANIZER_CHALLENGE_DATA_MODE}
)

SOURCE_DATA_MODE_LABELS = {
    "REAL_PUBLIC_DATASET": "Real public dataset",
    "REAL_PUBLIC_BLOCKCHAIN": "Real public blockchain data",
    "REAL_REGULATORY_DATA": "Real regulatory data",
    "APPROVED_CUSTOMER_DATA": "Approved customer data",
    ORGANIZER_CHALLENGE_DATA_MODE: (
        "Organizer-provided challenge data "
        "(not independently verified as real-world activity)"
    ),
    "TEST_FIXTURE": "Test fixture (investigation operations disabled)",
    "SYNTHETIC_DEMO": "Synthetic demo data (investigation operations disabled)",
    "FICTIONAL_DATA": "Fictional data (investigation operations disabled)",
    "UNCLASSIFIED": "Unclassified data (investigation operations disabled)",
}

_HANA_SCHEMA_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_QUERY_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}")
_SHA256_PATTERN = re.compile(r"[0-9a-fA-F]{64}")


class SourceProvenanceError(ValueError):
    def __init__(self, missing_or_invalid: Iterable[str]):
        fields = tuple(sorted(set(missing_or_invalid)))
        super().__init__(
            "Organizer-provided challenge data requires valid HANA SQL "
            f"provenance fields: {', '.join(fields)}"
        )
        self.fields = fields


class SourceDataModeError(ValueError):
    def __init__(self, mode: str):
        super().__init__(
            f"Source data mode {mode!r} is not accepted for investigation evidence"
        )
        self.mode = mode


def source_data_mode(payload: dict[str, Any]) -> str:
    return str(payload.get("data_mode") or "UNCLASSIFIED").strip().upper()


def source_data_label(payload: dict[str, Any]) -> str:
    mode = source_data_mode(payload)
    return SOURCE_DATA_MODE_LABELS.get(
        mode,
        f"{mode} (investigation operations disabled)",
    )


def source_data_classification(payload: dict[str, Any]) -> str:
    mode = source_data_mode(payload)
    if mode in ACCEPTED_REAL_DATA_MODES:
        return "REAL_DATA"
    if mode == ORGANIZER_CHALLENGE_DATA_MODE:
        return "ORGANIZER_CHALLENGE_DATA_NOT_INDEPENDENTLY_VERIFIED"
    return "NON_INVESTIGATION_DATA"


def challenge_source_provenance(payload: dict[str, Any]) -> dict[str, str]:
    """Validate the non-secret receipt proving a challenge snapshot came from HANA SQL."""
    source = payload.get("source")
    source = source if isinstance(source, dict) else {}
    normalized = {
        "system": str(source.get("system") or "").strip(),
        "schema": str(source.get("schema") or "").strip(),
        "mode": str(source.get("mode") or "").strip().lower(),
        "credential_origin": str(
            source.get("credential_origin") or ""
        ).strip().upper(),
        "extraction_method": str(
            source.get("extraction_method") or ""
        ).strip().upper(),
        "query_id": str(source.get("query_id") or "").strip(),
        "query_sha256": str(source.get("query_sha256") or "").strip().lower(),
    }
    invalid: list[str] = []
    if normalized["system"].casefold() != "sap hana cloud":
        invalid.append("source.system")
    if not _HANA_SCHEMA_PATTERN.fullmatch(normalized["schema"]):
        invalid.append("source.schema")
    if normalized["mode"] != "read_only_snapshot":
        invalid.append("source.mode")
    if normalized["credential_origin"] != "ORGANIZER_PROVIDED":
        invalid.append("source.credential_origin")
    if normalized["extraction_method"] != "HANA_SQL":
        invalid.append("source.extraction_method")
    if not _QUERY_ID_PATTERN.fullmatch(normalized["query_id"]):
        invalid.append("source.query_id")
    if not _SHA256_PATTERN.fullmatch(normalized["query_sha256"]):
        invalid.append("source.query_sha256")
    snapshot_version = str(payload.get("snapshot_version") or "").strip()
    if not snapshot_version or len(snapshot_version) > 160:
        invalid.append("snapshot_version")
    generated_at = str(payload.get("generated_at") or "").strip()
    try:
        generated_timestamp = datetime.fromisoformat(
            generated_at.replace("Z", "+00:00")
        )
        if generated_timestamp.tzinfo is None:
            invalid.append("generated_at")
    except ValueError:
        invalid.append("generated_at")
    if invalid:
        raise SourceProvenanceError(invalid)
    return {
        **normalized,
        "snapshot_version": snapshot_version,
        "generated_at": generated_at,
    }


def require_accepted_investigation_data_mode(
    payload: dict[str, Any],
    *,
    allow_non_real_test_data: bool = False,
) -> str:
    mode = source_data_mode(payload)
    if mode not in ACCEPTED_INVESTIGATION_DATA_MODES:
        if allow_non_real_test_data:
            return mode
        raise SourceDataModeError(mode)
    if mode == ORGANIZER_CHALLENGE_DATA_MODE:
        challenge_source_provenance(payload)
    return mode


def require_accepted_data_mode(
    payload: dict[str, Any],
    *,
    allow_non_real_test_data: bool = False,
) -> str:
    """Backward-compatible name for the investigation-source policy."""
    return require_accepted_investigation_data_mode(
        payload,
        allow_non_real_test_data=allow_non_real_test_data,
    )


FORBIDDEN_FIELDS = {
    "amount_risk_score",
    "counterparty_risk_score",
    "exposure_score",
    "frequency_risk_score",
    "geography_risk_score",
    "outcome",
    "overall_risk_score",
    "pattern_risk_score",
    "resolution_code",
    "risk_probability",
    "sar_filed",
    "velocity_risk_score",
}


def _present(row: dict[str, Any], keys: Iterable[str]) -> dict[str, Any]:
    return {key: row[key] for key in keys if row.get(key) is not None}


def _source(
    source_id: str,
    source_type: str,
    facts: dict[str, Any],
    provenance: str,
    *,
    synthetic: bool = False,
) -> EvidenceSource:
    return EvidenceSource(
        source_id=source_id,
        source_type=source_type,
        fact_keys=tuple(sorted(facts)),
        facts=dict(sorted(facts.items())),
        provenance=provenance,
        synthetic=synthetic,
    )


def source_from_retrieved_chunk(chunk: Any) -> EvidenceSource:
    facts = {
        "retrieved.chunk_id": chunk.chunk_id,
        "retrieved.chunk_text": chunk.chunk_text,
        "retrieved.document_id": chunk.document_id,
        "retrieved.similarity": round(float(chunk.similarity), 6),
        "retrieved.title": chunk.title,
    }
    return _source(
        source_id=chunk.source_id,
        source_type="approved_document_chunk",
        facts=facts,
        provenance=chunk.provenance,
        synthetic=bool(chunk.synthetic),
    )


def bundle_from_snapshot(
    snapshot_path: Path,
    alert_id: int,
    question: str,
    *,
    access_scope: str = "GLOBAL_DEMO",
    retrieved_sources: Iterable[EvidenceSource] = (),
    allow_non_real_test_data: bool = False,
) -> EvidenceBundle:
    payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    return bundle_from_payload(
        payload,
        alert_id,
        question,
        access_scope=access_scope,
        retrieved_sources=retrieved_sources,
        allow_non_real_test_data=allow_non_real_test_data,
    )


def bundle_from_payload(
    payload: dict[str, Any],
    alert_id: int,
    question: str,
    *,
    access_scope: str = "GLOBAL_DEMO",
    retrieved_sources: Iterable[EvidenceSource] = (),
    allow_non_real_test_data: bool = False,
) -> EvidenceBundle:
    """Build a bundle from an already-validated, in-memory queue snapshot."""
    mode = require_accepted_investigation_data_mode(
        payload,
        allow_non_real_test_data=allow_non_real_test_data,
    )
    retrieved_sources = tuple(retrieved_sources)
    if (
        mode in ACCEPTED_INVESTIGATION_DATA_MODES
        and any(source.synthetic for source in retrieved_sources)
    ):
        raise ValueError(
            "Synthetic document chunks cannot be attached to accepted "
            "investigation data"
        )
    policy = payload.get("policy") or {}
    if policy.get("not_a_probability") is not True:
        raise ValueError("Snapshot policy must explicitly state not_a_probability=true")

    rows = ((payload.get("queue") or {}).get("rows") or [])
    matching = [row for row in rows if int(row.get("alert_id", -1)) == alert_id]
    if len(matching) != 1:
        raise LookupError(
            f"Expected one visible row for alert {alert_id}, found {len(matching)}"
        )
    row = matching[0]
    leaked = FORBIDDEN_FIELDS.intersection(row)
    if leaked:
        raise ValueError(f"Snapshot row contains forbidden fields: {sorted(leaked)}")
    required_row_fields = {
        "alert_id",
        "amount_usd",
        "currency_original",
        "monetary_exposure_band",
        "queue_rank",
        "reason_codes",
        "regulatory_exposure_band",
        "related_alert_count",
        "transaction_id",
        "urgency_band",
    }
    missing_required = sorted(
        key for key in required_row_fields if row.get(key) is None
    )
    if missing_required:
        raise ValueError(
            f"Snapshot row is missing required evidence: {missing_required}"
        )

    alert_source_id = f"ALERT-{alert_id}"
    transaction_id = int(row["transaction_id"])
    transaction_source_id = (
        str(row.get("transaction_ref") or f"TXN-{transaction_id}").upper()
    )

    alert_facts = _present(
        row,
        (
            "alert_created_at",
            "alert_status",
            "alert_type",
            "monetary_exposure_band",
            "queue_rank",
            "reason_codes",
            "regulatory_exposure_band",
            "related_alert_count",
            "sla_breached",
            "sla_due_at",
            "urgency_band",
            "unresolved_entity_flag",
        ),
    )
    alert_facts = {f"alert.{key}": value for key, value in alert_facts.items()}

    transaction_facts = _present(
        row,
        (
            "amount_percentile",
            "amount_usd",
            "currency_original",
            "destination_country_code",
            "destination_country_risk",
            "destination_fatf_status",
            "initiated_at",
            "origin_country_code",
            "origin_country_risk",
            "origin_fatf_status",
            "transaction_id",
            "transaction_ref",
        ),
    )
    transaction_facts = {
        f"transaction.{key}": value for key, value in transaction_facts.items()
    }

    entity_facts = _present(
        row,
        (
            "beneficiary_adverse_media",
            "beneficiary_company_id",
            "beneficiary_kyc_status",
            "beneficiary_pep",
            "beneficiary_sanctions",
            "originator_adverse_media",
            "originator_company_id",
            "originator_kyc_status",
            "originator_pep",
            "originator_sanctions",
        ),
    )
    entity_facts = {f"entity.{key}": value for key, value in entity_facts.items()}

    policy_facts = {
        "policy.kind": policy.get("kind"),
        "policy.not_a_probability": policy.get("not_a_probability"),
        "policy.order": policy.get("order"),
    }

    missing_fields = [
        "case identifier is not present in the exposure-queue snapshot",
        "entity-resolution confidence is not present in the exposure-queue snapshot",
    ]
    if not retrieved_sources:
        missing_fields.append("no approved narrative chunks were retrieved")
    limitations_facts = {
        "missing.fields": missing_fields,
        "missing.required_wording": "Not available in the retrieved evidence.",
    }

    provenance = (
        f"{(payload.get('source') or {}).get('system', 'SAP HANA Cloud')}"
        f"/{(payload.get('source') or {}).get('schema', 'unknown schema')}"
        f"/snapshot-{payload.get('snapshot_version', 'unknown')}"
    )
    if mode == ORGANIZER_CHALLENGE_DATA_MODE:
        challenge_provenance = challenge_source_provenance(payload)
        provenance += (
            f"/query-{challenge_provenance['query_id']}"
            f"@sha256:{challenge_provenance['query_sha256']}"
        )
    sources = [
        _source(alert_source_id, "alert", alert_facts, provenance),
        _source(
            f"LIMITATIONS-{alert_source_id}",
            "evidence_limitations",
            limitations_facts,
            provenance,
        ),
        _source(
            f"POLICY-{policy.get('id', 'unknown')}",
            "routing_policy",
            policy_facts,
            provenance,
        ),
        _source(transaction_source_id, "transaction", transaction_facts, provenance),
    ]
    if entity_facts:
        sources.append(
            _source(
                f"ENTITIES-{alert_source_id}",
                "transaction_parties",
                entity_facts,
                provenance,
            )
        )
    sources.extend(retrieved_sources)

    return EvidenceBundle(
        subject_id=alert_source_id,
        question=question,
        policy_id=str(policy.get("id") or "unknown"),
        as_of=str(payload.get("generated_at") or "unknown"),
        access_scope=access_scope,
        sources=tuple(sorted(sources, key=lambda item: item.source_id)),
    )
