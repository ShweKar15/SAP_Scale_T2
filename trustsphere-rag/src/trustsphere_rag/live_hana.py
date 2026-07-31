from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from importlib.resources import files
from typing import Any, Callable

from .config import HanaSettings, checked_identifier
from .evidence import (
    FORBIDDEN_FIELDS,
    require_accepted_investigation_data_mode,
)
from .hana import HanaVectorStore


DATA_MODE = "ORGANIZER_PROVIDED_CHALLENGE_DATA"
POLICY_ID = "exposure-routing-v1"
QUERY_ID = "trustsphere-rag-open-exposure-v1"
SNAPSHOT_VERSION = "live-hana-v1"
SQL_RESOURCE = "sql/open_exposure_queue.sql"

REGULATORY_BANDS = {"STANDARD", "HIGH", "CRITICAL"}
URGENCY_BANDS = {"ACTIVE", "DUE_SOON", "BREACHED"}
MONETARY_BANDS = {
    "AT_OR_BELOW_MEDIAN",
    "ABOVE_MEDIAN",
    "TOP_20_PERCENT",
    "TOP_5_PERCENT",
}
SENSITIVE_NAME_FIELDS = {
    "originator_name",
    "beneficiary_name",
    "legal_name",
    "company_name",
}


def _canonical_sql(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()


def rendered_open_exposure_sql(schema: str) -> str:
    safe_schema = checked_identifier(schema)
    template = files("trustsphere_rag").joinpath(SQL_RESOURCE).read_text(
        encoding="utf-8"
    )
    sql = _canonical_sql(template.replace("{{SCHEMA}}", safe_schema))
    _require_read_only_sql(sql)
    return sql


def query_sha256(sql: str) -> str:
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def _require_read_only_sql(sql: str) -> None:
    without_comments = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    without_comments = re.sub(r"--[^\n]*", " ", without_comments)
    normalized = without_comments.strip().upper()
    if not (normalized.startswith("WITH ") or normalized.startswith("SELECT ")):
        raise ValueError("Live HANA extraction SQL must start with WITH or SELECT")
    forbidden = re.search(
        r"\b(ALTER|CALL|CREATE|DELETE|DROP|EXEC|GRANT|INSERT|MERGE|"
        r"REPLACE|REVOKE|TRUNCATE|UPDATE|UPSERT)\b",
        normalized,
    )
    if forbidden:
        raise ValueError(
            f"Live HANA extraction SQL contains forbidden token {forbidden.group(1)}"
        )
    if ";" in normalized:
        raise ValueError("Live HANA extraction must contain exactly one statement")


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return value


def _reason_codes(row: dict[str, Any]) -> list[str]:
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


def _validated_rows(cursor: Any) -> list[dict[str, Any]]:
    description = getattr(cursor, "description", None)
    if not description:
        raise RuntimeError("Live HANA queue query returned no column description")
    columns = [str(item[0]).lower() for item in description]
    if len(columns) != len(set(columns)):
        raise RuntimeError("Live HANA queue query returned duplicate columns")
    forbidden_columns = FORBIDDEN_FIELDS.intersection(columns)
    forbidden_columns.update(SENSITIVE_NAME_FIELDS.intersection(columns))
    if forbidden_columns:
        raise RuntimeError(
            "Live HANA queue query returned forbidden columns: "
            f"{sorted(forbidden_columns)}"
        )

    rows: list[dict[str, Any]] = []
    seen_alert_ids: set[int] = set()
    seen_ranks: set[int] = set()
    for raw_row in cursor.fetchall():
        if len(raw_row) != len(columns):
            raise RuntimeError("Live HANA queue row width does not match columns")
        row = {
            key: _json_safe(value)
            for key, value in zip(columns, raw_row)
        }
        required = {
            "queue_rank",
            "alert_id",
            "transaction_id",
            "amount_usd",
            "currency_original",
            "regulatory_exposure_band",
            "urgency_band",
            "monetary_exposure_band",
            "related_alert_count",
        }
        missing = sorted(key for key in required if row.get(key) is None)
        if missing:
            raise RuntimeError(
                f"Live HANA queue row is missing required fields: {missing}"
            )
        if row["regulatory_exposure_band"] not in REGULATORY_BANDS:
            raise RuntimeError("Live HANA queue returned an unknown regulatory band")
        if row["urgency_band"] not in URGENCY_BANDS:
            raise RuntimeError("Live HANA queue returned an unknown urgency band")
        if row["monetary_exposure_band"] not in MONETARY_BANDS:
            raise RuntimeError("Live HANA queue returned an unknown monetary band")

        row["queue_rank"] = int(row["queue_rank"])
        row["alert_id"] = int(row["alert_id"])
        row["transaction_id"] = int(row["transaction_id"])
        row["related_alert_count"] = int(row["related_alert_count"])
        if row["alert_id"] in seen_alert_ids:
            raise RuntimeError("Live HANA queue returned duplicate alert IDs")
        if row["queue_rank"] in seen_ranks:
            raise RuntimeError("Live HANA queue returned duplicate queue ranks")
        seen_alert_ids.add(row["alert_id"])
        seen_ranks.add(row["queue_rank"])
        row["reason_codes"] = _reason_codes(row)
        rows.append(row)

    rows.sort(key=lambda item: item["queue_rank"])
    expected_ranks = list(range(1, len(rows) + 1))
    if [row["queue_rank"] for row in rows] != expected_ranks:
        raise RuntimeError("Live HANA queue ranks must be contiguous from one")
    return rows


def build_live_hana_payload(
    settings: HanaSettings,
    *,
    credential_source: str,
    connector: Callable[[HanaSettings], Any] | None = None,
) -> dict[str, Any]:
    """Execute the packaged read-only SQL and return an in-memory API payload."""

    sql = rendered_open_exposure_sql(settings.source_schema)
    connection = (
        connector(settings)
        if connector is not None
        else HanaVectorStore(settings).connect()
    )
    cursor = connection.cursor()
    try:
        cursor.execute(sql)
        rows = _validated_rows(cursor)
    finally:
        cursor.close()
        connection.close()

    generated_at = datetime.now(timezone.utc).isoformat()
    payload: dict[str, Any] = {
        "snapshot_version": SNAPSHOT_VERSION,
        "generated_at": generated_at,
        "data_mode": DATA_MODE,
        "source": {
            "system": "SAP HANA Cloud",
            "schema": settings.source_schema,
            "mode": "read_only_snapshot",
            "credential_origin": "ORGANIZER_PROVIDED",
            "extraction_method": "HANA_SQL",
            "query_id": QUERY_ID,
            "query_sha256": query_sha256(sql),
            "credential_source": credential_source,
            "credentials_included": False,
            "queue_query_rows": len(rows),
        },
        "policy": {
            "id": POLICY_ID,
            "kind": "deterministic_operational_priority",
            "not_a_probability": True,
            "order": [
                "regulatory_exposure",
                "sla_urgency",
                "monetary_exposure",
                "consolidation_opportunity",
                "oldest_alert",
            ],
        },
        "queue": {
            "row_count": len(rows),
            "visible_row_count": len(rows),
            "truncated": False,
            "rows": rows,
        },
        "limitations": [
            (
                "Organizer-provided challenge data is not independently "
                "verified as real-world banking activity."
            ),
            (
                "Queue ordering is operational exposure priority, not "
                "predicted financial-crime probability."
            ),
            "Resolved outcomes and legacy score components are excluded.",
        ],
    }
    require_accepted_investigation_data_mode(payload)
    return payload
