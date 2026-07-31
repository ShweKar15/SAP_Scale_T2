from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from trustsphere_pivot import (
    DATA_MODE,
    EXPORTER_NAME,
    EXPORTER_VERSION,
    POLICY_ID,
    QUERY_ID,
    SNAPSHOT_VERSION,
)
from trustsphere_pivot.contract import json_safe, reason_codes, validate_queue_row


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values


def env_bool(
    values: dict[str, str],
    key: str,
    default: bool,
) -> bool:
    raw_value = values.get(key)
    if raw_value is None or not raw_value.strip():
        return default
    normalized = raw_value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{key} must be a boolean value")


def checked_schema(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise ValueError(f"Unsafe HANA schema identifier: {value!r}")
    return value


def load_sql(path: Path, schema: str) -> str:
    return path.read_text(encoding="utf-8").replace("{{SCHEMA}}", schema)


def fetch_dicts(cursor: Any, sql: str) -> list[dict[str, Any]]:
    cursor.execute(sql)
    columns = [description[0].lower() for description in cursor.description]
    return [
        {key: json_safe(value) for key, value in zip(columns, row)}
        for row in cursor.fetchall()
    ]


def quality_query(schema: str) -> str:
    q = f'"{schema}"'
    return f"""
        SELECT
            (SELECT COUNT(*) FROM {q}."RISK_ALERTS") AS TOTAL_ALERTS,
            (SELECT COUNT(*) FROM {q}."RISK_ALERTS"
              WHERE RESOLUTION_CODE IS NULL) AS UNRESOLVED_ALERTS,
            (SELECT COUNT(*) FROM {q}."RISK_ALERTS"
              WHERE RESOLUTION_CODE = 'TRUE_POSITIVE') AS RESOLVED_TRUE_POSITIVES,
            (SELECT COUNT(*) FROM {q}."RISK_ALERTS"
              WHERE RESOLUTION_CODE = 'FALSE_POSITIVE') AS RESOLVED_FALSE_POSITIVES,
            (SELECT COUNT(*) FROM {q}."COMPLIANCE_CASES"
              WHERE STATUS = 'CLOSED'
                AND OPENED_AT IS NOT NULL
                AND CLOSED_AT IS NOT NULL
                AND ABS(SECONDS_BETWEEN(OPENED_AT, CLOSED_AT) / 3600.0 - 720) < 0.01)
                AS CONSTANT_720H_CASES,
            (SELECT COUNT(*) FROM {q}."RISK_ALERTS"
              WHERE RESOLVED_AT < CREATED_AT) AS NEGATIVE_ALERT_DURATIONS,
            (SELECT COUNT(*) FROM {q}."COMPLIANCE_CASES"
              WHERE (OUTCOME = 'CLEARED' AND SAR_FILED = TRUE)
                 OR (OUTCOME = 'SAR_FILED' AND COALESCE(SAR_FILED, FALSE) = FALSE))
                AS LABEL_CONFLICT_CASES,
            (SELECT COUNT(*) - COUNT(DISTINCT ALERT_ID)
               FROM {q}."CASE_ALERTS") AS EXTRA_CASE_ALERT_LINKS,
            (SELECT COUNT(*) FROM {q}."RISK_ALERTS"
              WHERE RESOLUTION_CODE IS NULL
                AND (
                    COALESCE(SLA_BREACHED, FALSE) = TRUE
                    OR (SLA_DUE_AT IS NOT NULL AND SLA_DUE_AT < CURRENT_UTCTIMESTAMP)
                )) AS UNRESOLVED_SLA_BREACHED,
            (SELECT MAX(CREATED_AT) FROM {q}."RISK_ALERTS")
                AS LATEST_ALERT_CREATED_AT
        FROM DUMMY
    """


def canonical_query_sha256(queries: dict[str, str]) -> str:
    """Hash the exact rendered SQL contract without connection credentials."""

    canonical_queries = {
        name: sql.replace("\r\n", "\n").replace("\r", "\n").strip()
        for name, sql in sorted(queries.items())
    }
    canonical_json = json.dumps(
        canonical_queries,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def credential_free_connection_provenance(
    *,
    host: str,
    port: int,
    user: str,
    schema: str,
    encrypt: bool,
    validate_certificate: bool,
    credential_source: str,
) -> dict[str, Any]:
    """Create stable connection evidence without emitting host, user, or secrets."""

    endpoint_material = f"{host.strip().lower()}:{port}"
    principal_material = user.strip()
    connection_material = json.dumps(
        {
            "endpoint": endpoint_material,
            "principal": principal_material,
            "schema": schema,
            "encrypt": encrypt,
            "validate_certificate": validate_certificate,
        },
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    )
    return {
        "authentication": "credentialed_hana_session",
        "credential_source": credential_source,
        "credentials_included": False,
        "endpoint_sha256": hashlib.sha256(
            endpoint_material.encode("utf-8")
        ).hexdigest(),
        "principal_sha256": hashlib.sha256(
            principal_material.encode("utf-8")
        ).hexdigest(),
        "connection_sha256": hashlib.sha256(
            connection_material.encode("utf-8")
        ).hexdigest(),
        "port": port,
        "encryption_enabled": encrypt,
        "tls_certificate_validation": validate_certificate,
    }


def build_source_provenance(
    *,
    schema: str,
    query_sha256: str,
    queue_query_rows: int,
    quality_query_rows: int,
    exported_queue_rows: int,
    connection: dict[str, Any],
) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{64}", query_sha256):
        raise ValueError("query_sha256 must be a lowercase SHA-256 digest")
    return {
        "system": "SAP HANA Cloud",
        "schema": schema,
        "mode": "read_only_snapshot",
        "extraction_method": "HANA_SQL",
        "credential_origin": "ORGANIZER_PROVIDED",
        "query_id": QUERY_ID,
        "query_sha256": query_sha256,
        "exporter": {
            "name": EXPORTER_NAME,
            "version": EXPORTER_VERSION,
        },
        "row_counts": {
            "queue_query_rows": queue_query_rows,
            "quality_query_rows": quality_query_rows,
            "exported_queue_rows": exported_queue_rows,
        },
        "connection": connection,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    credential_input = parser.add_mutually_exclusive_group(required=True)
    credential_input.add_argument("--env-file", type=Path)
    credential_input.add_argument(
        "--from-environment",
        action="store_true",
        help="Read HANA_* credentials from the current process environment.",
    )
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=100)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.limit <= 0:
        raise SystemExit("--limit must be positive")

    project_root = Path(__file__).resolve().parents[1]
    if args.from_environment:
        env = dict(os.environ)
        credential_source = "process_environment"
    else:
        env = load_env(args.env_file)
        credential_source = "environment_file"

    schema = checked_schema(env["HANA_SCHEMA"])
    host = env["HANA_HOST"]
    port = int(env["HANA_PORT"])
    user = env["HANA_USER"]
    encrypt = env_bool(env, "HANA_ENCRYPT", True)
    validate_certificate = env_bool(
        env,
        "HANA_SSL_VALIDATE_CERTIFICATE",
        True,
    )

    queue_sql = load_sql(
        project_root / "sql" / "02_open_exposure_queue.sql",
        schema,
    )
    quality_sql = quality_query(schema)
    query_sha256 = canonical_query_sha256(
        {
            "open_exposure_queue": queue_sql,
            "quality_gates": quality_sql,
        }
    )

    from hdbcli import dbapi

    connection = dbapi.connect(
        address=host,
        port=port,
        user=user,
        password=env["HANA_PASSWORD"],
        encrypt=encrypt,
        sslValidateCertificate=validate_certificate,
    )

    cursor = connection.cursor()
    try:
        queue = fetch_dicts(cursor, queue_sql)
        quality_rows = fetch_dicts(cursor, quality_sql)
        if len(quality_rows) != 1:
            raise RuntimeError(
                "Quality query must return exactly one row; "
                f"received {len(quality_rows)}"
            )
        quality = quality_rows[0]
    finally:
        cursor.close()
        connection.close()

    seen_alert_ids: set[int] = set()
    for row in queue:
        validate_queue_row(row)
        alert_id = int(row["alert_id"])
        if alert_id in seen_alert_ids:
            raise RuntimeError(f"Duplicate queue alert_id: {alert_id}")
        seen_alert_ids.add(alert_id)
        row["reason_codes"] = reason_codes(row)

    band_counts = Counter(row["regulatory_exposure_band"] for row in queue)
    urgency_counts = Counter(row["urgency_band"] for row in queue)
    consolidation_alerts = sum(
        1 for row in queue if int(row.get("related_alert_count") or 0) > 0
    )
    total_amount = round(sum(float(row["amount_usd"] or 0) for row in queue), 2)
    generated_at = datetime.now(timezone.utc).isoformat()
    visible_queue = queue[: args.limit]

    sla_state = (
        "non_discriminating_all_unresolved_breached"
        if quality["unresolved_sla_breached"] == len(queue)
        else "available"
    )
    payload = {
        "snapshot_version": SNAPSHOT_VERSION,
        "generated_at": generated_at,
        "data_mode": DATA_MODE,
        "source": build_source_provenance(
            schema=schema,
            query_sha256=query_sha256,
            queue_query_rows=len(queue),
            quality_query_rows=len(quality_rows),
            exported_queue_rows=len(visible_queue),
            connection=credential_free_connection_provenance(
                host=host,
                port=port,
                user=user,
                schema=schema,
                encrypt=encrypt,
                validate_certificate=validate_certificate,
                credential_source=credential_source,
            ),
        ),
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
        "quality_gates": {
            **quality,
            "sla_priority_dimension": sla_state,
            "supervised_training": "blocked_pending_label_reconciliation",
            "review_time_claims": "blocked_pending_workflow_event_instrumentation",
        },
        "summary": {
            "unresolved_alerts": len(queue),
            "unresolved_amount_usd": total_amount,
            "regulatory_exposure_counts": dict(sorted(band_counts.items())),
            "urgency_counts": dict(sorted(urgency_counts.items())),
            "consolidation_candidate_alerts": consolidation_alerts,
        },
        "queue": {
            "row_count": len(queue),
            "visible_row_count": len(visible_queue),
            "truncated": len(visible_queue) < len(queue),
            "rows": visible_queue,
        },
        "limitations": [
            "Queue ordering is operational exposure priority, not predicted financial-crime probability.",
            "Legacy score components and resolved outcomes are excluded from queue ordering.",
            "Consolidation candidates use exact shared company identifiers and require human confirmation.",
            "No review-time or cost reduction is claimed until valid analyst workflow events are captured.",
        ],
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(args.output.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temporary.replace(args.output)
    print(
        json.dumps(
            {
                "ok": True,
                "output": str(args.output.resolve()),
                "unresolved_alerts": len(queue),
                "visible_rows": len(visible_queue),
                "policy": POLICY_ID,
            }
        )
    )


if __name__ == "__main__":
    main()
