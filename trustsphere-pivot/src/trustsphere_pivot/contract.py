from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any


REGULATORY_ORDER = {"STANDARD": 1, "HIGH": 2, "CRITICAL": 3}
URGENCY_ORDER = {"ACTIVE": 1, "DUE_SOON": 2, "BREACHED": 3}
MONETARY_BANDS = {
    "AT_OR_BELOW_MEDIAN",
    "ABOVE_MEDIAN",
    "TOP_20_PERCENT",
    "TOP_5_PERCENT",
}


def json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return value


def reason_codes(row: dict[str, Any]) -> list[str]:
    reasons: list[str] = []
    if row["regulatory_exposure_band"] == "CRITICAL":
        reasons.append("CRITICAL_REGULATORY_EXPOSURE")
    elif row["regulatory_exposure_band"] == "HIGH":
        reasons.append("HIGH_REGULATORY_EXPOSURE")

    if row["urgency_band"] == "BREACHED":
        reasons.append("SLA_BREACHED")
    elif row["urgency_band"] == "DUE_SOON":
        reasons.append("SLA_DUE_WITHIN_24H")

    if row["monetary_exposure_band"] == "TOP_5_PERCENT":
        reasons.append("TOP_5_PERCENT_AMOUNT")
    elif row["monetary_exposure_band"] == "TOP_20_PERCENT":
        reasons.append("TOP_20_PERCENT_AMOUNT")

    if row.get("unresolved_entity_flag"):
        reasons.append("UNRESOLVED_ENTITY")
    if int(row.get("related_alert_count") or 0) > 0:
        reasons.append("CONSOLIDATION_CANDIDATE")
    return reasons


def validate_queue_row(row: dict[str, Any]) -> None:
    if row.get("regulatory_exposure_band") not in REGULATORY_ORDER:
        raise ValueError("Unknown regulatory exposure band")
    if row.get("urgency_band") not in URGENCY_ORDER:
        raise ValueError("Unknown urgency band")
    if row.get("monetary_exposure_band") not in MONETARY_BANDS:
        raise ValueError("Unknown monetary exposure band")
    forbidden = {
        "resolution_code",
        "outcome",
        "sar_filed",
        "overall_risk_score",
        "amount_risk_score",
        "frequency_risk_score",
        "geography_risk_score",
        "counterparty_risk_score",
        "pattern_risk_score",
        "velocity_risk_score",
        "exposure_score",
        "risk_probability",
    }
    leaked = forbidden.intersection(row)
    if leaked:
        raise ValueError(f"Queue row contains forbidden fields: {sorted(leaked)}")

