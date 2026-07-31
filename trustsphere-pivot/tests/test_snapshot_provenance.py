from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr

from trustsphere_pivot import (
    DATA_MODE,
    EXPORTER_NAME,
    EXPORTER_VERSION,
    QUERY_ID,
)
from tools.build_live_snapshot import (
    build_parser,
    build_source_provenance,
    canonical_query_sha256,
    credential_free_connection_provenance,
    env_bool,
)


class SnapshotProvenanceTests(unittest.TestCase):
    def test_tls_certificate_validation_defaults_true(self) -> None:
        self.assertTrue(env_bool({}, "HANA_SSL_VALIDATE_CERTIFICATE", True))
        self.assertFalse(
            env_bool(
                {"HANA_SSL_VALIDATE_CERTIFICATE": "false"},
                "HANA_SSL_VALIDATE_CERTIFICATE",
                True,
            )
        )
        with self.assertRaises(ValueError):
            env_bool(
                {"HANA_SSL_VALIDATE_CERTIFICATE": "sometimes"},
                "HANA_SSL_VALIDATE_CERTIFICATE",
                True,
            )

    def test_query_contract_hash_is_deterministic_and_sensitive(self) -> None:
        first = canonical_query_sha256(
            {"queue": "SELECT * FROM A", "quality": "SELECT COUNT(*) FROM A"}
        )
        reordered = canonical_query_sha256(
            {"quality": "SELECT COUNT(*) FROM A", "queue": "SELECT * FROM A"}
        )
        changed = canonical_query_sha256(
            {"queue": "SELECT * FROM B", "quality": "SELECT COUNT(*) FROM A"}
        )

        self.assertRegex(first, r"^[0-9a-f]{64}$")
        self.assertEqual(first, reordered)
        self.assertNotEqual(first, changed)

    def test_connection_provenance_does_not_emit_credentials_or_identifiers(
        self,
    ) -> None:
        provenance = credential_free_connection_provenance(
            host="hana.organizer.example",
            port=443,
            user="TEAM_02_SERVICE",
            schema="TEAM_02",
            encrypt=True,
            validate_certificate=True,
            credential_source="process_environment",
        )
        serialized = json.dumps(provenance)

        self.assertNotIn("hana.organizer.example", serialized)
        self.assertNotIn("TEAM_02_SERVICE", serialized)
        self.assertNotIn("password", serialized.lower())
        self.assertFalse(provenance["credentials_included"])
        for key in (
            "endpoint_sha256",
            "principal_sha256",
            "connection_sha256",
        ):
            self.assertRegex(provenance[key], r"^[0-9a-f]{64}$")

    def test_source_contract_classifies_organizer_challenge_data(self) -> None:
        connection = credential_free_connection_provenance(
            host="hana.organizer.example",
            port=443,
            user="TEAM_02_SERVICE",
            schema="TEAM_02",
            encrypt=True,
            validate_certificate=True,
            credential_source="environment_file",
        )
        source = build_source_provenance(
            schema="TEAM_02",
            query_sha256="a" * 64,
            queue_query_rows=1554,
            quality_query_rows=1,
            exported_queue_rows=100,
            connection=connection,
        )

        self.assertEqual(DATA_MODE, "ORGANIZER_PROVIDED_CHALLENGE_DATA")
        self.assertEqual(source["system"], "SAP HANA Cloud")
        self.assertEqual(source["mode"], "read_only_snapshot")
        self.assertEqual(source["extraction_method"], "HANA_SQL")
        self.assertEqual(source["credential_origin"], "ORGANIZER_PROVIDED")
        self.assertEqual(source["query_id"], QUERY_ID)
        self.assertEqual(
            source["exporter"],
            {"name": EXPORTER_NAME, "version": EXPORTER_VERSION},
        )
        self.assertEqual(
            source["row_counts"],
            {
                "queue_query_rows": 1554,
                "quality_query_rows": 1,
                "exported_queue_rows": 100,
            },
        )

    def test_query_hash_must_be_sha256(self) -> None:
        with self.assertRaises(ValueError):
            build_source_provenance(
                schema="TEAM_02",
                query_sha256="not-a-sha256",
                queue_query_rows=1,
                quality_query_rows=1,
                exported_queue_rows=1,
                connection={},
            )

    def test_credential_inputs_are_mutually_exclusive(self) -> None:
        parser = build_parser()
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                parser.parse_args(
                    [
                        "--env-file",
                        "team.env",
                        "--from-environment",
                        "--output",
                        "snapshot.json",
                    ]
                )

        from_environment = parser.parse_args(
            ["--from-environment", "--output", "snapshot.json"]
        )
        self.assertTrue(from_environment.from_environment)
        self.assertIsNone(from_environment.env_file)


if __name__ == "__main__":
    unittest.main()
