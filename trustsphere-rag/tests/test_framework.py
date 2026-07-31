from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from trustsphere_rag.config import (
    AICoreSettings,
    HanaSettings,
    load_env_file,
    load_runtime_environment,
)
from trustsphere_rag.evidence import (
    SourceDataModeError,
    SourceProvenanceError,
    bundle_from_payload,
    bundle_from_snapshot,
)
from trustsphere_rag.fallback import deterministic_explanation
from trustsphere_rag.hana import CorpusChunk, HanaVectorStore, load_corpus
from trustsphere_rag.live_hana import (
    build_live_hana_payload,
    query_sha256,
)
from trustsphere_rag.models import EvidenceSource, GenerationResult
from trustsphere_rag.pipeline import audit_record, explain
from trustsphere_rag.prompt import PROMPT_VERSION
from trustsphere_rag.sap_ai import TextGenerationResult
from trustsphere_rag.validation import (
    ExplanationValidationError,
    parse_explanation,
    render_explanation,
    validate_explanation,
)


def snapshot_payload() -> dict:
    return {
        "snapshot_version": "1.0",
        "generated_at": "2026-07-30T00:00:00+00:00",
        "source": {
            "system": "SAP HANA Cloud",
            "schema": "TEAM_02",
        },
        "policy": {
            "id": "exposure-routing-v1",
            "kind": "deterministic_operational_priority",
            "not_a_probability": True,
            "order": ["regulatory_exposure", "oldest_alert"],
        },
        "queue": {
            "rows": [
                {
                    "queue_rank": 1,
                    "alert_id": 7,
                    "alert_type": "HIGH_RISK_GEOGRAPHY",
                    "alert_status": "OPEN",
                    "alert_created_at": "2026-07-01T00:00:00",
                    "sla_due_at": "2026-07-02T00:00:00",
                    "sla_breached": True,
                    "transaction_id": 11,
                    "transaction_ref": "TXN-000011",
                    "amount_usd": 500000.0,
                    "currency_original": "SGD",
                    "initiated_at": "2026-07-01T00:00:00",
                    "origin_country_code": "SGP",
                    "destination_country_code": "GBR",
                    "origin_country_risk": "STANDARD",
                    "destination_country_risk": "STANDARD",
                    "origin_fatf_status": "COMPLIANT",
                    "destination_fatf_status": "COMPLIANT",
                    "originator_company_id": 101,
                    "beneficiary_company_id": 202,
                    "originator_kyc_status": "VERIFIED",
                    "beneficiary_kyc_status": "PENDING",
                    "originator_pep": False,
                    "beneficiary_pep": False,
                    "originator_sanctions": False,
                    "beneficiary_sanctions": False,
                    "originator_adverse_media": False,
                    "beneficiary_adverse_media": False,
                    "regulatory_exposure_band": "HIGH",
                    "urgency_band": "BREACHED",
                    "monetary_exposure_band": "TOP_20_PERCENT",
                    "amount_percentile": 0.9,
                    "unresolved_entity_flag": True,
                    "related_alert_count": 1,
                    "reason_codes": [
                        "HIGH_REGULATORY_EXPOSURE",
                        "SLA_BREACHED",
                        "TOP_20_PERCENT_AMOUNT",
                        "UNRESOLVED_ENTITY",
                        "CONSOLIDATION_CANDIDATE",
                    ],
                }
            ]
        },
    }


def challenge_snapshot_payload() -> dict:
    payload = snapshot_payload()
    payload["data_mode"] = "ORGANIZER_PROVIDED_CHALLENGE_DATA"
    payload["source"].update(
        {
            "mode": "read_only_snapshot",
            "credential_origin": "ORGANIZER_PROVIDED",
            "extraction_method": "HANA_SQL",
            "query_id": "02_open_exposure_queue.sql",
            "query_sha256": "a" * 64,
        }
    )
    return payload


class SnapshotCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.path = Path(self.temporary.name) / "snapshot.json"
        self.path.write_text(json.dumps(snapshot_payload()), encoding="utf-8")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def bundle(self):
        return bundle_from_snapshot(
            self.path,
            7,
            "Why is this alert prioritised?",
            allow_non_real_test_data=True,
        )


class EvidenceTests(SnapshotCase):
    def test_bundle_rejects_unclassified_source_without_explicit_test_override(
        self,
    ) -> None:
        with self.assertRaisesRegex(SourceDataModeError, "UNCLASSIFIED"):
            bundle_from_snapshot(
                self.path,
                7,
                "Why is this alert prioritised?",
            )

    def test_provenance_complete_organizer_challenge_data_is_accepted(self) -> None:
        payload = challenge_snapshot_payload()
        bundle = bundle_from_payload(
            payload,
            7,
            "Why is this alert prioritised?",
        )
        provenance = " ".join(source.provenance for source in bundle.sources)
        self.assertIn("02_open_exposure_queue.sql", provenance)
        self.assertIn("sha256:" + ("a" * 64), provenance)

    def test_challenge_data_requires_complete_hana_sql_provenance(self) -> None:
        required = (
            "snapshot_version",
            "generated_at",
            "system",
            "schema",
            "mode",
            "credential_origin",
            "extraction_method",
            "query_id",
            "query_sha256",
        )
        for field in required:
            with self.subTest(field=field):
                payload = challenge_snapshot_payload()
                if field in ("snapshot_version", "generated_at"):
                    payload.pop(field)
                else:
                    payload["source"].pop(field)
                with self.assertRaisesRegex(
                    SourceProvenanceError,
                    (
                        field
                        if field in ("snapshot_version", "generated_at")
                        else f"source.{field}"
                    ),
                ):
                    bundle_from_payload(
                        payload,
                        7,
                        "Why is this alert prioritised?",
                    )

    def test_test_fixture_synthetic_demo_and_fictional_modes_stay_rejected(
        self,
    ) -> None:
        for mode in ("TEST_FIXTURE", "SYNTHETIC_DEMO", "FICTIONAL_DATA"):
            with self.subTest(mode=mode):
                payload = snapshot_payload()
                payload["data_mode"] = mode
                with self.assertRaisesRegex(SourceDataModeError, mode):
                    bundle_from_payload(
                        payload,
                        7,
                        "Why is this alert prioritised?",
                    )

    def test_challenge_bundle_rejects_synthetic_retrieved_chunks(self) -> None:
        synthetic = EvidenceSource(
            source_id="DEMO-POLICY-001#0",
            source_type="approved_document_chunk",
            fact_keys=("retrieved.chunk_text",),
            facts={"retrieved.chunk_text": "Synthetic demo policy."},
            provenance="synthetic unit test",
            synthetic=True,
        )
        with self.assertRaisesRegex(ValueError, "Synthetic document chunks"):
            bundle_from_payload(
                challenge_snapshot_payload(),
                7,
                "Why is this alert prioritised?",
                retrieved_sources=(synthetic,),
            )

    def test_valid_bundle_is_canonical_and_repeatable(self) -> None:
        first = self.bundle()
        second = self.bundle()
        self.assertEqual(first.bundle_hash, second.bundle_hash)
        self.assertEqual(first.source_ids, tuple(sorted(first.source_ids)))

    def test_bundle_uses_exposure_policy_not_probability(self) -> None:
        bundle = self.bundle()
        rendered = json.dumps(bundle.prompt_dict())
        self.assertIn("exposure-routing-v1", rendered)
        self.assertIn('"policy.not_a_probability": true', rendered)
        self.assertNotIn("risk_probability", rendered)
        self.assertNotIn("overall_risk_score", rendered)

    def test_bundle_rejects_outcome_and_score_leakage(self) -> None:
        payload = snapshot_payload()
        payload["queue"]["rows"][0]["resolution_code"] = "TRUE_POSITIVE"
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "forbidden"):
            self.bundle()

    def test_bundle_rejects_missing_required_evidence(self) -> None:
        payload = snapshot_payload()
        payload["queue"]["rows"][0]["amount_usd"] = None
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "missing required evidence"):
            self.bundle()

    def test_bundle_does_not_send_company_names(self) -> None:
        payload = snapshot_payload()
        payload["queue"]["rows"][0]["originator_name"] = "Private Company Name"
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        self.assertNotIn("Private Company Name", json.dumps(self.bundle().prompt_dict()))

    def test_unknown_alert_is_not_silently_substituted(self) -> None:
        with self.assertRaises(LookupError):
            bundle_from_snapshot(
                self.path,
                999,
                "Why?",
                allow_non_real_test_data=True,
            )


class ValidationTests(SnapshotCase):
    def test_deterministic_fallback_is_valid_and_stable(self) -> None:
        bundle = self.bundle()
        first = deterministic_explanation(bundle)
        second = deterministic_explanation(bundle)
        validate_explanation(first, bundle)
        self.assertEqual(render_explanation(first), render_explanation(second))
        self.assertIn("Human investigator decision required.", render_explanation(first))

    def test_known_citations_and_fact_keys_pass(self) -> None:
        bundle = self.bundle()
        raw = json.dumps(asdict(deterministic_explanation(bundle)))
        explanation = parse_explanation(raw)
        validate_explanation(explanation, bundle)

    def test_unknown_citation_fails_closed(self) -> None:
        bundle = self.bundle()
        value = asdict(deterministic_explanation(bundle))
        value["summary"]["source_ids"] = ["SOURCE-1"]
        explanation = parse_explanation(json.dumps(value))
        with self.assertRaisesRegex(ExplanationValidationError, "unknown sources"):
            validate_explanation(explanation, bundle)

    def test_unsupported_fact_key_fails_closed(self) -> None:
        bundle = self.bundle()
        value = asdict(deterministic_explanation(bundle))
        value["summary"]["fact_keys"] = ["alert.nonexistent"]
        explanation = parse_explanation(json.dumps(value))
        with self.assertRaisesRegex(ExplanationValidationError, "unsupported facts"):
            validate_explanation(explanation, bundle)

    def test_uncited_factual_statement_fails_closed(self) -> None:
        bundle = self.bundle()
        value = asdict(deterministic_explanation(bundle))
        value["claims"][0]["source_ids"] = []
        explanation = parse_explanation(json.dumps(value))
        with self.assertRaisesRegex(ExplanationValidationError, "no source"):
            validate_explanation(explanation, bundle)

    def test_prohibited_action_fails_closed(self) -> None:
        bundle = self.bundle()
        value = asdict(deterministic_explanation(bundle))
        value["next_checks"][0]["text"] = "Block the payment immediately."
        explanation = parse_explanation(json.dumps(value))
        with self.assertRaisesRegex(ExplanationValidationError, "prohibited"):
            validate_explanation(explanation, bundle)

    def test_invalid_json_fails_closed(self) -> None:
        with self.assertRaisesRegex(ExplanationValidationError, "strict JSON"):
            parse_explanation("```json\n{}\n```")

    def test_known_fact_cannot_be_selected_as_missing_data(self) -> None:
        bundle = self.bundle()
        value = asdict(deterministic_explanation(bundle))
        value["missing_data"] = [
            {
                "text": "The transaction amount is unavailable.",
                "fact_keys": ["transaction.amount_usd"],
                "source_ids": ["TXN-000011"],
            }
        ]
        explanation = parse_explanation(json.dumps(value))
        with self.assertRaisesRegex(
            ExplanationValidationError,
            "must cite only evidence_limitations",
        ):
            validate_explanation(explanation, bundle)

    def test_missing_data_requires_complete_limitations_contract(self) -> None:
        bundle = self.bundle()
        value = asdict(deterministic_explanation(bundle))
        value["missing_data"][0]["fact_keys"] = ["missing.required_wording"]
        explanation = parse_explanation(json.dumps(value))
        with self.assertRaisesRegex(
            ExplanationValidationError,
            "must include missing.fields",
        ):
            validate_explanation(explanation, bundle)


class FakeAI:
    def __init__(self, raw: str | None = None, error: Exception | None = None):
        self.raw = raw
        self.error = error

    def generate(self, *_args, **_kwargs) -> TextGenerationResult:
        if self.error:
            raise self.error
        return TextGenerationResult(
            text=str(self.raw),
            model_name="fake-model-v1",
            request_id="fake-request",
        )


class PipelineTests(SnapshotCase):
    def test_valid_ai_output_is_returned(self) -> None:
        bundle = self.bundle()
        raw = json.dumps(asdict(deterministic_explanation(bundle)))
        result = explain(bundle, ai_client=FakeAI(raw), model_name="fake")
        self.assertEqual(result.generation_mode, "SAP_AI_CORE_ORCHESTRATION_V2")
        self.assertEqual(result.validation_status, "PASSED")

    def test_model_prose_is_discarded_before_display(self) -> None:
        bundle = self.bundle()
        value = asdict(deterministic_explanation(bundle))
        value["summary"]["text"] = "The customer confessed to laundering money."
        value["claims"][0]["text"] = "Fabricated factual narrative."
        value["claims"][2]["text"] = "The transaction amount is 500000 SGD."
        value["next_checks"][0]["text"] = "Invented free-form instruction."
        result = explain(
            bundle,
            ai_client=FakeAI(json.dumps(value)),
            model_name="fake",
        )
        rendered = render_explanation(result.explanation)
        self.assertEqual(result.validation_status, "PASSED")
        self.assertNotIn("confessed", rendered)
        self.assertNotIn("Fabricated", rendered)
        self.assertNotIn("Invented", rendered)
        self.assertNotIn("500000 SGD", rendered)
        self.assertIn("normalized transaction amount (USD)", rendered)
        self.assertIn("Retrieved evidence:", rendered)

    def test_duplicate_model_selections_are_rendered_once(self) -> None:
        bundle = self.bundle()
        value = asdict(deterministic_explanation(bundle))
        value["missing_data"] = [
            value["missing_data"][0],
            value["missing_data"][0],
        ]
        result = explain(
            bundle,
            ai_client=FakeAI(json.dumps(value)),
            model_name="fake",
        )
        self.assertEqual(result.validation_status, "PASSED")
        self.assertEqual(len(result.explanation.missing_data), 1)

    def test_invalid_ai_output_returns_fallback(self) -> None:
        bundle = self.bundle()
        result = explain(bundle, ai_client=FakeAI("{}"), model_name="fake")
        self.assertEqual(result.generation_mode, "DETERMINISTIC_FALLBACK")
        self.assertEqual(result.validation_status, "FALLBACK")
        self.assertIsNone(result.model_name)

    def test_ai_timeout_returns_fallback_without_fake_provenance(self) -> None:
        bundle = self.bundle()
        result = explain(
            bundle,
            ai_client=FakeAI(error=TimeoutError("timeout")),
            model_name="fake",
        )
        self.assertEqual(result.generation_mode, "DETERMINISTIC_FALLBACK")
        self.assertIsNone(result.model_request_id)
        self.assertIsNone(result.model_name)

    def test_audit_hashes_principal_and_excludes_raw_text(self) -> None:
        bundle = self.bundle()
        result = GenerationResult(
            explanation=deterministic_explanation(bundle),
            generation_mode="DETERMINISTIC_FALLBACK",
            validation_status="NOT_REQUESTED",
            prompt_version=PROMPT_VERSION,
        )
        record = audit_record(
            bundle,
            result,
            principal_id="analyst@example.test",
            audit_salt="test-only-salt",
        )
        serialized = json.dumps(record, default=str)
        self.assertNotIn("analyst@example.test", serialized)
        self.assertNotIn(bundle.question, serialized)
        self.assertEqual(len(record["principal_hash"]), 64)


class ConfigAndVectorTests(unittest.TestCase):
    def test_combined_user_provided_vcap_binding_is_normalized(self) -> None:
        vcap_services = json.dumps(
            {
                "user-provided": [
                    {
                        "name": "organizer-team-02",
                        "credentials": {
                            "database": {
                                "host": "bound-hana.example.test",
                                "port": 443,
                                "username": "BOUND_USER",
                                "password": "bound-secret",
                                "schema": "TEAM_02",
                            },
                            "ai_core": {
                                "client_id": "bound-client",
                                "client_secret": "bound-ai-secret",
                                "auth_url": "https://auth.example.test",
                                "api_url": "https://api.example.test",
                                "resource_group": "team-02",
                            },
                        },
                    }
                ]
            }
        )
        values = load_runtime_environment(
            {
                "VCAP_SERVICES": vcap_services,
                "HANA_HOST": "explicit-hana.example.test",
            }
        )
        self.assertEqual(values["HANA_HOST"], "explicit-hana.example.test")
        self.assertEqual(values["HANA_PORT"], "443")
        self.assertEqual(values["HANA_USER"], "BOUND_USER")
        self.assertEqual(values["HANA_PASSWORD"], "bound-secret")
        self.assertEqual(values["HANA_SOURCE_SCHEMA"], "TEAM_02")
        self.assertEqual(values["HANA_APP_SCHEMA"], "BOUND_USER")
        self.assertEqual(values["AICORE_CLIENT_ID"], "bound-client")
        self.assertEqual(values["AICORE_CLIENT_SECRET"], "bound-ai-secret")
        self.assertEqual(
            values["AICORE_AUTH_URL"],
            "https://auth.example.test",
        )
        self.assertEqual(
            values["AICORE_API_URL"],
            "https://api.example.test",
        )
        self.assertEqual(values["AICORE_RESOURCE_GROUP"], "team-02")

    def test_live_hana_payload_is_built_from_packaged_read_only_sql(self) -> None:
        settings = HanaSettings(
            host="hana.example.test",
            port=443,
            user="TEAM_02_USER",
            password="secret",
            source_schema="TEAM_02",
            app_schema="TEAM_02_USER",
        )
        source_row = challenge_snapshot_payload()["queue"]["rows"][0]
        source_row = {
            key: value
            for key, value in source_row.items()
            if key not in {"reason_codes"}
        }

        class Cursor:
            def __init__(self):
                self.sql = ""
                self.description = [
                    (key.upper(),) for key in source_row
                ]
                self.closed = False

            def execute(self, sql):
                self.sql = sql

            def fetchall(self):
                return [tuple(source_row.values())]

            def close(self):
                self.closed = True

        class Connection:
            def __init__(self):
                self.cursor_instance = Cursor()
                self.closed = False

            def cursor(self):
                return self.cursor_instance

            def close(self):
                self.closed = True

        connection = Connection()
        payload = build_live_hana_payload(
            settings,
            credential_source="ENVIRONMENT_FILE_0600",
            connector=lambda _settings: connection,
        )
        executed_sql = connection.cursor_instance.sql
        self.assertIn('"TEAM_02"."TRANSACTIONS"', executed_sql)
        self.assertNotIn("LEGAL_NAME", executed_sql)
        self.assertNotIn("ORIGINATOR_NAME", executed_sql)
        self.assertNotIn("BENEFICIARY_NAME", executed_sql)
        self.assertNotIn("RESOLUTION_CODE,", executed_sql)
        self.assertEqual(
            payload["source"]["query_sha256"],
            query_sha256(executed_sql),
        )
        self.assertEqual(
            payload["data_mode"],
            "ORGANIZER_PROVIDED_CHALLENGE_DATA",
        )
        self.assertEqual(payload["queue"]["rows"][0]["alert_id"], 7)
        self.assertFalse(payload["source"]["credentials_included"])
        self.assertTrue(connection.cursor_instance.closed)
        self.assertTrue(connection.closed)

    def test_env_mapping_splits_source_and_app_schemas(self) -> None:
        values = {
            "HANA_HOST": "example.test",
            "HANA_PORT": "443",
            "HANA_USER": "TEAM_02_USER",
            "HANA_PASSWORD": "secret",
            "HANA_SCHEMA": "TEAM_02",
            "AICORE_CLIENT_ID": "id",
            "AICORE_CLIENT_SECRET": "secret",
            "AICORE_AUTH_URL": "https://auth.example.test",
            "AICORE_API_URL": "https://api.example.test",
            "AICORE_RESOURCE_GROUP": "team-02",
        }
        hana = HanaSettings.from_values(values)
        ai_core = AICoreSettings.from_values(values)
        self.assertEqual(hana.source_schema, "TEAM_02")
        self.assertEqual(hana.app_schema, "TEAM_02_USER")
        self.assertEqual(ai_core.auth_url, "https://auth.example.test/oauth/token")
        self.assertEqual(ai_core.base_url, "https://api.example.test/v2")

    def test_world_readable_env_file_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "credentials.env"
            path.write_text("HANA_HOST=example.test\n", encoding="utf-8")
            path.chmod(0o644)
            with self.assertRaisesRegex(PermissionError, "0600"):
                load_env_file(path)

    def test_insecure_hana_transport_config_is_rejected(self) -> None:
        base = {
            "HANA_HOST": "example.test",
            "HANA_PORT": "443",
            "HANA_USER": "TEAM_02_USER",
            "HANA_PASSWORD": "secret",
            "HANA_SCHEMA": "TEAM_02",
        }
        for insecure_key in (
            "HANA_ENCRYPT",
            "HANA_SSL_VALIDATE_CERTIFICATE",
        ):
            with self.subTest(insecure_key=insecure_key):
                values = {**base, insecure_key: "false"}
                with self.assertRaisesRegex(
                    ValueError,
                    "require encryption and certificate validation",
                ):
                    HanaSettings.from_values(values)

    def test_demo_corpus_has_required_governance_metadata(self) -> None:
        corpus_path = (
            Path(__file__).resolve().parents[1]
            / "sample-data"
            / "approved-demo-corpus.jsonl"
        )
        chunks = load_corpus(corpus_path)
        self.assertEqual(len(chunks), 5)
        self.assertTrue(all(chunk.approved for chunk in chunks))
        self.assertTrue(all(chunk.synthetic for chunk in chunks))
        self.assertTrue(all(chunk.classification == "SYNTHETIC_DEMO" for chunk in chunks))

    def test_retrieval_sql_prefilters_before_top_k(self) -> None:
        settings = HanaSettings(
            host="example.test",
            port=443,
            user="APP",
            password="secret",
            source_schema="SOURCE",
            app_schema="APP",
        )

        class Cursor:
            def __init__(self):
                self.sql = ""
                self.params = ()

            def execute(self, sql, params):
                self.sql = sql
                self.params = params

            def fetchall(self):
                return []

            def close(self):
                return None

        class Connection:
            def __init__(self):
                self.cursor_instance = Cursor()

            def cursor(self):
                return self.cursor_instance

            def close(self):
                return None

        connection = Connection()

        class Store(HanaVectorStore):
            def connect(self):
                return connection

        Store(settings).search(
            [1.0, 0.0],
            corpus_id="demo",
            region="SG",
            access_scope="SG_ANALYST",
            embedding_model="embed",
            embedding_version="1",
            as_of="2026-07-30T00:00:00+00:00",
            min_similarity=0.25,
            top_k=3,
        )
        sql = connection.cursor_instance.sql
        self.assertLess(sql.index('WHERE "CORPUS_ID"'), sql.index("ORDER BY"))
        self.assertIn('"REGION" = ?', sql)
        self.assertIn('"ACCESS_SCOPE" = ?', sql)
        self.assertIn('"SYNTHETIC" = FALSE', sql)
        self.assertIn('"SIMILARITY" >= ?', sql)
        self.assertNotIn("CURRENT_UTCTIMESTAMP", sql)
        self.assertIn("NO_VECTOR_INDEX", sql)

    def test_retrieval_fails_closed_if_hana_returns_a_synthetic_chunk(self) -> None:
        settings = HanaSettings(
            host="example.test",
            port=443,
            user="APP",
            password="secret",
            source_schema="SOURCE",
            app_schema="APP",
        )

        class Cursor:
            def execute(self, _sql, _params):
                return None

            def fetchall(self):
                return [
                    (
                        "chunk-1",
                        "doc-1",
                        "doc-1#0",
                        "Synthetic demo",
                        "Synthetic content.",
                        0.9,
                        True,
                        "unit test",
                    )
                ]

            def close(self):
                return None

        class Connection:
            def cursor(self):
                return Cursor()

            def close(self):
                return None

        class Store(HanaVectorStore):
            def connect(self):
                return Connection()

        with self.assertRaisesRegex(RuntimeError, "synthetic chunk"):
            Store(settings).search(
                [1.0, 0.0],
                corpus_id="challenge",
                region="GLOBAL",
                access_scope="PUBLIC_DEMO",
                embedding_model="embed",
                embedding_version="1",
                as_of="2026-07-30T00:00:00+00:00",
                min_similarity=0.25,
                top_k=3,
            )

    def test_chunk_insert_binds_explicit_approval_and_vector(self) -> None:
        settings = HanaSettings(
            host="example.test",
            port=443,
            user="APP",
            password="secret",
            source_schema="SOURCE",
            app_schema="APP",
        )

        class Cursor:
            def __init__(self):
                self.calls = []

            def execute(self, sql, params):
                self.calls.append((sql, params))

            def fetchone(self):
                return None

            def close(self):
                return None

        class Connection:
            def __init__(self):
                self.cursor_instance = Cursor()

            def cursor(self):
                return self.cursor_instance

            def commit(self):
                return None

            def rollback(self):
                return None

            def close(self):
                return None

        connection = Connection()

        class Store(HanaVectorStore):
            def connect(self):
                return connection

        chunk = CorpusChunk(
            chunk_id="chunk-1",
            document_id="doc-1",
            source_id="doc-1#0",
            title="Title",
            chunk_text="Approved synthetic content.",
            corpus_id="demo",
            region="GLOBAL",
            access_scope="PUBLIC_DEMO",
            classification="SYNTHETIC_DEMO",
            document_version="1",
            effective_from="2026-01-01T00:00:00",
            effective_to=None,
            approved=True,
            synthetic=True,
            provenance="unit test",
        )
        inserted, unchanged = Store(settings).insert_chunks(
            [(chunk, [1.0, 0.0])],
            embedding_model="embed",
            embedding_version="1",
        )
        self.assertEqual((inserted, unchanged), (1, 0))
        insert_sql, insert_params = connection.cursor_instance.calls[1]
        self.assertIn("TO_REAL_VECTOR(?)", insert_sql)
        self.assertIs(insert_params[13], True)
        self.assertEqual(len(insert_params), 21)

    def test_reindex_rejects_changed_access_metadata(self) -> None:
        settings = HanaSettings(
            host="example.test",
            port=443,
            user="APP",
            password="secret",
            source_schema="SOURCE",
            app_schema="APP",
        )
        chunk = CorpusChunk(
            chunk_id="chunk-1",
            document_id="doc-1",
            source_id="doc-1#0",
            title="Title",
            chunk_text="Same approved content.",
            corpus_id="demo",
            region="GLOBAL",
            access_scope="RESTRICTED",
            classification="INTERNAL",
            document_version="2",
            effective_from="2026-01-01T00:00:00",
            effective_to=None,
            approved=True,
            synthetic=False,
            provenance="unit test version 2",
        )
        stale_existing = (
            chunk.content_hash,
            "doc-1",
            "doc-1#0",
            "Title",
            "demo",
            "GLOBAL",
            "PUBLIC_DEMO",
            "SYNTHETIC_DEMO",
            "1",
            "2026-01-01T00:00:00",
            None,
            True,
            True,
            "unit test version 1",
            "embed",
            "1",
            2,
        )

        class Cursor:
            def execute(self, _sql, _params):
                return None

            def fetchone(self):
                return stale_existing

            def close(self):
                return None

        class Connection:
            def cursor(self):
                return Cursor()

            def commit(self):
                return None

            def rollback(self):
                return None

            def close(self):
                return None

        class Store(HanaVectorStore):
            def connect(self):
                return Connection()

        with self.assertRaisesRegex(ValueError, "governance metadata"):
            Store(settings).insert_chunks(
                [(chunk, [1.0, 0.0])],
                embedding_model="embed",
                embedding_version="1",
            )


if __name__ == "__main__":
    unittest.main()
