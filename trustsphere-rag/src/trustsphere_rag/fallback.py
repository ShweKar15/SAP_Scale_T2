from __future__ import annotations

from typing import Any

from .models import EvidenceBundle, Explanation, Statement


def _find_source(bundle: EvidenceBundle, source_type: str) -> Any:
    return next(source for source in bundle.sources if source.source_type == source_type)


def deterministic_explanation(bundle: EvidenceBundle) -> Explanation:
    alert = _find_source(bundle, "alert")
    limitations = _find_source(bundle, "evidence_limitations")
    policy = _find_source(bundle, "routing_policy")
    transaction = _find_source(bundle, "transaction")

    rank = alert.facts.get("alert.queue_rank")
    regulatory = alert.facts.get("alert.regulatory_exposure_band")
    urgency = alert.facts.get("alert.urgency_band")
    monetary = alert.facts.get("alert.monetary_exposure_band")
    reasons = alert.facts.get("alert.reason_codes") or []
    amount = transaction.facts.get("transaction.amount_usd")
    amount_text = f"{float(amount):,.2f}" if amount is not None else "not available"

    summary = Statement(
        text=(
            f"{bundle.subject_id} is ranked {rank} in the current exposure queue "
            f"under {bundle.policy_id}; this is operational review priority, "
            "not a probability of financial crime."
        ),
        fact_keys=(
            "alert.queue_rank",
            "policy.not_a_probability",
        ),
        source_ids=(alert.source_id, policy.source_id),
    )
    claims = [
        Statement(
            text=(
                f"The retrieved bands are regulatory exposure {regulatory}, "
                f"workflow urgency {urgency}, and monetary exposure {monetary}."
            ),
            fact_keys=(
                "alert.monetary_exposure_band",
                "alert.regulatory_exposure_band",
                "alert.urgency_band",
            ),
            source_ids=(alert.source_id,),
        ),
        Statement(
            text=f"The deterministic routing reason codes are: {', '.join(reasons)}.",
            fact_keys=("alert.reason_codes",),
            source_ids=(alert.source_id,),
        ),
        Statement(
            text=(
                "The normalized transaction exposure is USD "
                f"{amount_text}; "
                "the original-currency field is "
                f"{transaction.facts.get('transaction.currency_original')}."
            ),
            fact_keys=(
                "transaction.amount_usd",
                "transaction.currency_original",
            ),
            source_ids=(transaction.source_id,),
        ),
    ]

    missing = Statement(
        text=(
            "Not available in the retrieved evidence: "
            + "; ".join(limitations.facts["missing.fields"])
            + "."
        ),
        fact_keys=("missing.fields", "missing.required_wording"),
        source_ids=(limitations.source_id,),
    )

    next_checks = [
        Statement(
            text="Verify the source records behind each routing reason before acting.",
            fact_keys=("alert.reason_codes",),
            source_ids=(alert.source_id,),
        )
    ]
    if int(alert.facts.get("alert.related_alert_count") or 0) > 0:
        next_checks.append(
            Statement(
                text=(
                    "Confirm the exact shared-entity relationship before consolidating "
                    "any related alerts."
                ),
                fact_keys=("alert.related_alert_count",),
                source_ids=(alert.source_id,),
            )
        )

    return Explanation(
        summary=summary,
        claims=tuple(claims),
        missing_data=(missing,),
        next_checks=tuple(next_checks),
        human_review_required=True,
    )
