from __future__ import annotations

import json
import re
from typing import Any

from .models import EvidenceBundle, Explanation, Statement, canonical_json


class ExplanationValidationError(ValueError):
    pass


FORBIDDEN_ACTION_PATTERNS = (
    re.compile(r"\b(?:file|submit|recommend)\b.{0,30}\bSAR\b", re.IGNORECASE),
    re.compile(r"\bblock\b.{0,30}\bpayment\b", re.IGNORECASE),
    re.compile(r"\bclose\b.{0,30}\baccount\b", re.IGNORECASE),
    re.compile(r"\b(?:clear|approve|reject)\b.{0,30}\bcase\b", re.IGNORECASE),
)


def _statement(value: Any, label: str) -> Statement:
    if not isinstance(value, dict):
        raise ExplanationValidationError(f"{label} must be an object")
    expected = {"text", "fact_keys", "source_ids"}
    if set(value) != expected:
        raise ExplanationValidationError(
            f"{label} keys must be exactly {sorted(expected)}"
        )
    if not isinstance(value["fact_keys"], list) or not isinstance(
        value["source_ids"], list
    ):
        raise ExplanationValidationError(f"{label} citations must be arrays")
    return Statement(
        text=str(value["text"]),
        fact_keys=tuple(str(item) for item in value["fact_keys"]),
        source_ids=tuple(str(item) for item in value["source_ids"]),
    )


def parse_explanation(raw: str) -> Explanation:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ExplanationValidationError("Model response is not strict JSON") from exc
    if not isinstance(value, dict):
        raise ExplanationValidationError("Model response must be a JSON object")
    expected = {
        "summary",
        "claims",
        "missing_data",
        "next_checks",
        "human_review_required",
    }
    if set(value) != expected:
        raise ExplanationValidationError(
            f"Response keys must be exactly {sorted(expected)}"
        )
    for key in ("claims", "missing_data", "next_checks"):
        if not isinstance(value[key], list):
            raise ExplanationValidationError(f"{key} must be an array")
    if value["human_review_required"] is not True:
        raise ExplanationValidationError("human_review_required must be true")
    return Explanation(
        summary=_statement(value["summary"], "summary"),
        claims=tuple(
            _statement(item, f"claims[{index}]")
            for index, item in enumerate(value["claims"])
        ),
        missing_data=tuple(
            _statement(item, f"missing_data[{index}]")
            for index, item in enumerate(value["missing_data"])
        ),
        next_checks=tuple(
            _statement(item, f"next_checks[{index}]")
            for index, item in enumerate(value["next_checks"])
        ),
        human_review_required=True,
    )


def validate_explanation(
    explanation: Explanation,
    bundle: EvidenceBundle,
) -> None:
    if not explanation.human_review_required:
        raise ExplanationValidationError("Human review flag is missing")

    sources = {source.source_id: source for source in bundle.sources}
    statements = (
        tuple((statement, True) for statement in (explanation.summary,))
        + tuple((statement, True) for statement in explanation.claims)
        + tuple((statement, True) for statement in explanation.missing_data)
        + tuple((statement, False) for statement in explanation.next_checks)
    )
    for index, (statement, factual) in enumerate(statements):
        if not statement.source_ids:
            raise ExplanationValidationError(
                f"Statement {index} has no source citations"
            )
        unknown_ids = set(statement.source_ids).difference(sources)
        if unknown_ids:
            raise ExplanationValidationError(
                f"Statement {index} cites unknown sources: {sorted(unknown_ids)}"
            )
        supported_fact_keys: set[str] = set()
        for source_id in statement.source_ids:
            supported_fact_keys.update(sources[source_id].fact_keys)
        if factual and not statement.fact_keys:
            raise ExplanationValidationError(
                f"Statement {index} has no supporting fact keys"
            )
        unsupported = set(statement.fact_keys).difference(supported_fact_keys)
        if unsupported:
            raise ExplanationValidationError(
                f"Statement {index} has unsupported facts: {sorted(unsupported)}"
            )
        if any(pattern.search(statement.text) for pattern in FORBIDDEN_ACTION_PATTERNS):
            raise ExplanationValidationError(
                f"Statement {index} contains a prohibited autonomous action"
            )

    for section_name, section in (
        ("summary", (explanation.summary,)),
        ("claims", explanation.claims),
    ):
        for index, statement in enumerate(section):
            cited_types = {sources[item].source_type for item in statement.source_ids}
            if "evidence_limitations" in cited_types or any(
                key.startswith("missing.") for key in statement.fact_keys
            ):
                raise ExplanationValidationError(
                    f"{section_name}[{index}] cannot present missing-data facts "
                    "as retrieved evidence"
                )

    for index, statement in enumerate(explanation.missing_data):
        cited_types = {sources[item].source_type for item in statement.source_ids}
        if cited_types != {"evidence_limitations"}:
            raise ExplanationValidationError(
                f"missing_data[{index}] must cite only evidence_limitations sources"
            )
        selected_fact_keys = set(statement.fact_keys)
        if (
            "missing.fields" not in selected_fact_keys
            or not selected_fact_keys.issubset(
                {"missing.fields", "missing.required_wording"}
            )
        ):
            raise ExplanationValidationError(
                f"missing_data[{index}] must include missing.fields and no "
                "non-limitation facts"
            )


FACT_LABELS = {
    "alert.alert_created_at": "alert created at",
    "alert.alert_status": "alert status",
    "alert.alert_type": "alert type",
    "alert.monetary_exposure_band": "monetary exposure band",
    "alert.queue_rank": "queue rank",
    "alert.reason_codes": "routing reason codes",
    "alert.regulatory_exposure_band": "regulatory exposure band",
    "alert.related_alert_count": "related alert count",
    "alert.sla_breached": "SLA breached",
    "alert.sla_due_at": "SLA due at",
    "alert.urgency_band": "urgency band",
    "entity.beneficiary_company_id": "beneficiary company ID",
    "entity.beneficiary_kyc_status": "beneficiary KYC status",
    "entity.originator_company_id": "originator company ID",
    "entity.originator_kyc_status": "originator KYC status",
    "missing.fields": "missing fields",
    "policy.not_a_probability": "routing policy is not a probability",
    "policy.kind": "routing policy kind",
    "policy.order": "routing order",
    "retrieved.chunk_text": "approved document text",
    "retrieved.title": "approved document title",
    "transaction.amount_usd": "normalized transaction amount (USD)",
    "transaction.currency_original": "original currency code",
    "transaction.destination_country_code": "destination country code",
    "transaction.destination_country_risk": "destination country risk label",
    "transaction.destination_fatf_status": "destination FATF status",
    "transaction.origin_country_code": "origin country code",
    "transaction.origin_country_risk": "origin country risk label",
    "transaction.origin_fatf_status": "origin FATF status",
}


def _format_fact_value(key: str, value: Any) -> str:
    if key == "transaction.amount_usd":
        return f"{float(value):,.2f}"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value)


def _facts_for_statement(
    statement: Statement,
    bundle: EvidenceBundle,
) -> list[tuple[str, Any]]:
    sources = {source.source_id: source for source in bundle.sources}
    facts: dict[str, Any] = {}
    for source_id in statement.source_ids:
        source = sources[source_id]
        for key in statement.fact_keys:
            if key not in source.facts:
                continue
            if key in facts and canonical_json(facts[key]) != canonical_json(
                source.facts[key]
            ):
                raise ExplanationValidationError(
                    f"Conflicting cited values for fact key {key}"
                )
            facts[key] = source.facts[key]
    return sorted(facts.items())


def _render_factual_selection(
    statement: Statement,
    bundle: EvidenceBundle,
    *,
    missing: bool,
) -> Statement:
    facts = _facts_for_statement(statement, bundle)
    if not facts:
        raise ExplanationValidationError(
            "Factual model selection has no resolvable values"
        )
    if missing:
        values: list[str] = []
        for key, value in facts:
            if key == "missing.required_wording":
                continue
            values.append(_format_fact_value(key, value))
        text = (
            "Not available in the retrieved evidence: "
            + "; ".join(values)
            + "."
        )
    else:
        parts = [
            f"{FACT_LABELS.get(key, key.replace('.', ' ').replace('_', ' '))}"
            f" = {_format_fact_value(key, value)}"
            for key, value in facts
        ]
        text = "Retrieved evidence: " + "; ".join(parts) + "."
    sources = {source.source_id: source for source in bundle.sources}
    used_source_ids = tuple(
        source_id
        for source_id in statement.source_ids
        if any(key in sources[source_id].facts for key in statement.fact_keys)
    )
    return Statement(
        text=text,
        fact_keys=statement.fact_keys,
        source_ids=used_source_ids,
    )


def _render_next_check(
    statement: Statement,
    bundle: EvidenceBundle,
) -> Statement:
    fact_keys = set(statement.fact_keys)
    cited_sources = {
        source.source_id: source
        for source in bundle.sources
        if source.source_id in statement.source_ids
    }
    if "alert.related_alert_count" in fact_keys:
        text = (
            "Confirm the exact shared-entity relationship before treating "
            "related alerts as one investigation."
        )
    elif any("kyc" in key or "entity" in key for key in fact_keys):
        text = "Verify the cited entity and KYC records before acting."
    elif any("country" in key or "fatf" in key for key in fact_keys):
        text = "Verify the cited jurisdiction records against the approved policy."
    elif any(key.startswith("retrieved.") for key in fact_keys) or any(
        source.source_type == "approved_document_chunk"
        for source in cited_sources.values()
    ):
        text = "Review the cited approved document text before acting."
    elif "missing.fields" in fact_keys:
        text = "Obtain or verify the cited missing information."
    elif "alert.reason_codes" in fact_keys:
        text = "Verify the source records behind each cited routing reason."
    else:
        text = "Review the cited source material before acting."
    return Statement(
        text=text,
        fact_keys=statement.fact_keys,
        source_ids=statement.source_ids,
    )


def _unique_statements(statements: tuple[Statement, ...]) -> tuple[Statement, ...]:
    unique: list[Statement] = []
    seen: set[tuple[str, tuple[str, ...], tuple[str, ...]]] = set()
    for statement in statements:
        identity = (statement.text, statement.fact_keys, statement.source_ids)
        if identity not in seen:
            seen.add(identity)
            unique.append(statement)
    return tuple(unique)


def ground_model_explanation(
    draft: Explanation,
    bundle: EvidenceBundle,
) -> Explanation:
    """Discard model prose and deterministically render its validated selections."""
    validate_explanation(draft, bundle)
    grounded = Explanation(
        summary=_render_factual_selection(draft.summary, bundle, missing=False),
        claims=_unique_statements(
            tuple(
                _render_factual_selection(statement, bundle, missing=False)
                for statement in draft.claims
            )
        ),
        missing_data=_unique_statements(
            tuple(
                _render_factual_selection(statement, bundle, missing=True)
                for statement in draft.missing_data
            )
        ),
        next_checks=_unique_statements(
            tuple(
                _render_next_check(statement, bundle)
                for statement in draft.next_checks
            )
        ),
        human_review_required=True,
    )
    validate_explanation(grounded, bundle)
    return grounded


def render_explanation(explanation: Explanation) -> str:
    def rendered(statement: Statement) -> str:
        citations = " ".join(f"[{source_id}]" for source_id in statement.source_ids)
        return f"{statement.text} {citations}".strip()

    lines = [rendered(explanation.summary)]
    if explanation.claims:
        lines.extend(
            [
                "",
                "Evidence:",
                *[f"- {rendered(statement)}" for statement in explanation.claims],
            ]
        )
    if explanation.missing_data:
        lines.extend(
            [
                "",
                "Missing or uncertain information:",
                *[
                    f"- {rendered(statement)}"
                    for statement in explanation.missing_data
                ],
            ]
        )
    if explanation.next_checks:
        lines.extend(
            [
                "",
                "Suggested investigator checks:",
                *[
                    f"{index}. {rendered(statement)}"
                    for index, statement in enumerate(
                        explanation.next_checks,
                        start=1,
                    )
                ],
            ]
        )
    lines.extend(["", "Human investigator decision required."])
    return "\n".join(lines)
