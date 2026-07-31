from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

from trustsphere_pivot import (
    DATA_MODE,
    EXPORTER_NAME,
    EXPORTER_VERSION,
    POLICY_ID,
    QUERY_ID,
    SNAPSHOT_VERSION,
)
from trustsphere_pivot.contract import validate_queue_row


SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()

    payload = json.loads(args.snapshot.read_text(encoding="utf-8"))
    assert payload["snapshot_version"] == SNAPSHOT_VERSION
    generated_at = datetime.fromisoformat(payload["generated_at"])
    assert generated_at.tzinfo is not None
    assert payload["data_mode"] == DATA_MODE

    source = payload["source"]
    assert source["system"] == "SAP HANA Cloud"
    assert isinstance(source["schema"], str) and source["schema"]
    assert source["mode"] == "read_only_snapshot"
    assert source["extraction_method"] == "HANA_SQL"
    assert source["credential_origin"] == "ORGANIZER_PROVIDED"
    assert source["query_id"] == QUERY_ID
    assert SHA256_PATTERN.fullmatch(source["query_sha256"])
    assert source["exporter"] == {
        "name": EXPORTER_NAME,
        "version": EXPORTER_VERSION,
    }

    connection = source["connection"]
    assert connection["authentication"] == "credentialed_hana_session"
    assert connection["credential_source"] in {
        "environment_file",
        "process_environment",
    }
    assert connection["credentials_included"] is False
    assert SHA256_PATTERN.fullmatch(connection["endpoint_sha256"])
    assert SHA256_PATTERN.fullmatch(connection["principal_sha256"])
    assert SHA256_PATTERN.fullmatch(connection["connection_sha256"])
    assert isinstance(connection["encryption_enabled"], bool)
    assert isinstance(connection["tls_certificate_validation"], bool)
    assert "password" not in json.dumps(source).lower()

    assert payload["policy"]["id"] == POLICY_ID
    assert payload["policy"]["not_a_probability"] is True
    assert payload["quality_gates"]["supervised_training"].startswith("blocked_")
    assert payload["quality_gates"]["review_time_claims"].startswith("blocked_")

    queue = payload["queue"]
    rows = queue["rows"]
    assert queue["row_count"] >= queue["visible_row_count"] == len(rows)
    assert queue["truncated"] is (queue["row_count"] > len(rows))
    assert source["row_counts"] == {
        "queue_query_rows": queue["row_count"],
        "quality_query_rows": 1,
        "exported_queue_rows": len(rows),
    }

    alert_ids = set()
    previous_rank = 0
    for row in rows:
        validate_queue_row(row)
        assert row["queue_rank"] > previous_rank
        previous_rank = row["queue_rank"]
        assert row["alert_id"] not in alert_ids
        alert_ids.add(row["alert_id"])
        assert isinstance(row["reason_codes"], list)

    print(
        json.dumps(
            {
                "ok": True,
                "snapshot": str(args.snapshot.resolve()),
                "full_row_count": queue["row_count"],
                "verified_visible_rows": len(rows),
                "policy": POLICY_ID,
                "data_mode": DATA_MODE,
                "query_sha256": source["query_sha256"],
            }
        )
    )


if __name__ == "__main__":
    main()
