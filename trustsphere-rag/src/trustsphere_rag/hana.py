from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .config import HanaSettings, checked_identifier


@dataclass(frozen=True)
class CorpusChunk:
    chunk_id: str
    document_id: str
    source_id: str
    title: str
    chunk_text: str
    corpus_id: str
    region: str
    access_scope: str
    classification: str
    document_version: str
    effective_from: str
    effective_to: str | None
    approved: bool
    synthetic: bool
    provenance: str

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.chunk_text.encode("utf-8")).hexdigest()

    def validate(self) -> None:
        required = {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "source_id": self.source_id,
            "title": self.title,
            "chunk_text": self.chunk_text,
            "corpus_id": self.corpus_id,
            "region": self.region,
            "access_scope": self.access_scope,
            "classification": self.classification,
            "document_version": self.document_version,
            "effective_from": self.effective_from,
            "provenance": self.provenance,
        }
        missing = [key for key, value in required.items() if not str(value).strip()]
        if missing:
            raise ValueError(f"Chunk is missing required metadata: {missing}")
        if self.approved is not True:
            raise ValueError(f"Chunk {self.chunk_id} is not explicitly approved")
        if len(self.chunk_text) > 4000:
            raise ValueError(f"Chunk {self.chunk_id} exceeds the 4,000 character limit")


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    document_id: str
    source_id: str
    title: str
    chunk_text: str
    similarity: float
    synthetic: bool
    provenance: str


def load_corpus(path: Path) -> list[CorpusChunk]:
    chunks: list[CorpusChunk] = []
    for line_number, raw_line in enumerate(
        path.read_text(encoding="utf-8").splitlines(),
        start=1,
    ):
        if not raw_line.strip():
            continue
        try:
            value = json.loads(raw_line)
            chunk = CorpusChunk(**value)
            chunk.validate()
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid corpus row at line {line_number}: {exc}") from exc
        chunks.append(chunk)
    if len({chunk.chunk_id for chunk in chunks}) != len(chunks):
        raise ValueError("Corpus contains duplicate chunk IDs")
    if len({chunk.source_id for chunk in chunks}) != len(chunks):
        raise ValueError("Corpus contains duplicate citation source IDs")
    return sorted(chunks, key=lambda chunk: chunk.chunk_id)


class HanaVectorStore:
    CHUNK_TABLE = "TRUSTSPHERE_RAG_CHUNK"
    AUDIT_TABLE = "TRUSTSPHERE_RAG_AUDIT"
    DECISION_TABLE = "TRUSTSPHERE_WORKBENCH_DECISION"

    def __init__(self, settings: HanaSettings):
        self.settings = settings
        self.schema = checked_identifier(settings.app_schema)

    @property
    def qualified_chunk_table(self) -> str:
        return f'"{self.schema}"."{self.CHUNK_TABLE}"'

    @property
    def qualified_audit_table(self) -> str:
        return f'"{self.schema}"."{self.AUDIT_TABLE}"'

    def connect(self) -> Any:
        try:
            from hdbcli import dbapi
        except ImportError as exc:
            raise RuntimeError("Install hdbcli before using SAP HANA") from exc
        return dbapi.connect(
            address=self.settings.host,
            port=self.settings.port,
            user=self.settings.user,
            password=self.settings.password,
            encrypt=self.settings.encrypt,
            sslValidateCertificate=self.settings.validate_certificate,
        )

    def vector_capability(self) -> float:
        connection = self.connect()
        cursor = connection.cursor()
        try:
            cursor.execute(
                "SELECT COSINE_SIMILARITY("
                "TO_REAL_VECTOR('[1,0]'), TO_REAL_VECTOR('[1,0]')) FROM DUMMY"
            )
            return float(cursor.fetchone()[0])
        finally:
            cursor.close()
            connection.close()

    def table_exists(self, table_name: str) -> bool:
        connection = self.connect()
        cursor = connection.cursor()
        try:
            cursor.execute(
                "SELECT COUNT(*) FROM SYS.TABLES "
                "WHERE SCHEMA_NAME = ? AND TABLE_NAME = ?",
                (self.schema, checked_identifier(table_name)),
            )
            return int(cursor.fetchone()[0]) == 1
        finally:
            cursor.close()
            connection.close()

    def count_rows(self, table_name: str) -> int:
        allowed = {self.CHUNK_TABLE, self.AUDIT_TABLE, self.DECISION_TABLE}
        table_name = checked_identifier(table_name)
        if table_name not in allowed:
            raise ValueError(f"Row count is not allowed for table {table_name}")
        connection = self.connect()
        cursor = connection.cursor()
        try:
            cursor.execute(f'SELECT COUNT(*) FROM "{self.schema}"."{table_name}"')
            return int(cursor.fetchone()[0])
        finally:
            cursor.close()
            connection.close()

    def bootstrap(self) -> tuple[str, ...]:
        statements: list[tuple[str, str]] = [
            (
                self.CHUNK_TABLE,
                f"""
                CREATE COLUMN TABLE {self.qualified_chunk_table} (
                    "CHUNK_ID" NVARCHAR(160) PRIMARY KEY,
                    "DOCUMENT_ID" NVARCHAR(160) NOT NULL,
                    "SOURCE_ID" NVARCHAR(160) NOT NULL,
                    "TITLE" NVARCHAR(500) NOT NULL,
                    "CHUNK_TEXT" NCLOB NOT NULL,
                    "CONTENT_HASH" NVARCHAR(64) NOT NULL,
                    "CORPUS_ID" NVARCHAR(100) NOT NULL,
                    "REGION" NVARCHAR(40) NOT NULL,
                    "ACCESS_SCOPE" NVARCHAR(100) NOT NULL,
                    "CLASSIFICATION" NVARCHAR(40) NOT NULL,
                    "DOCUMENT_VERSION" NVARCHAR(40) NOT NULL,
                    "EFFECTIVE_FROM" TIMESTAMP NOT NULL,
                    "EFFECTIVE_TO" TIMESTAMP,
                    "APPROVED" BOOLEAN NOT NULL,
                    "SYNTHETIC" BOOLEAN NOT NULL,
                    "PROVENANCE" NVARCHAR(500) NOT NULL,
                    "EMBEDDING_MODEL" NVARCHAR(160) NOT NULL,
                    "EMBEDDING_VERSION" NVARCHAR(80) NOT NULL,
                    "EMBEDDING_DIM" INTEGER NOT NULL,
                    "EMBEDDING" REAL_VECTOR NOT NULL,
                    "CREATED_AT" TIMESTAMP NOT NULL
                )
                """,
            ),
            (
                self.AUDIT_TABLE,
                f"""
                CREATE COLUMN TABLE {self.qualified_audit_table} (
                    "REQUEST_ID" NVARCHAR(64) PRIMARY KEY,
                    "CREATED_AT" TIMESTAMP NOT NULL,
                    "SUBJECT_ID" NVARCHAR(160) NOT NULL,
                    "PRINCIPAL_HASH" NVARCHAR(64) NOT NULL,
                    "ACCESS_SCOPE_HASH" NVARCHAR(64) NOT NULL,
                    "BUNDLE_HASH" NVARCHAR(64) NOT NULL,
                    "EVIDENCE_SOURCE_IDS" NCLOB NOT NULL,
                    "RETRIEVED_CHUNK_IDS" NCLOB NOT NULL,
                    "PROMPT_VERSION" NVARCHAR(80) NOT NULL,
                    "GENERATION_MODE" NVARCHAR(40) NOT NULL,
                    "MODEL_NAME" NVARCHAR(160),
                    "MODEL_VERSION" NVARCHAR(80),
                    "MODEL_REQUEST_ID" NVARCHAR(160),
                    "RESPONSE_HASH" NVARCHAR(64) NOT NULL,
                    "VALIDATION_STATUS" NVARCHAR(40) NOT NULL,
                    "FAILURE_CODE" NVARCHAR(160),
                    "HTTP_REQUEST_ID" NVARCHAR(64),
                    "RETRIEVAL_STATUS" NVARCHAR(40),
                    "CACHE_STATUS" NVARCHAR(40)
                )
                """,
            ),
            (
                self.DECISION_TABLE,
                f"""
                CREATE COLUMN TABLE "{self.schema}"."{self.DECISION_TABLE}" (
                    "DECISION_ID" NVARCHAR(64) PRIMARY KEY,
                    "CREATED_AT" TIMESTAMP NOT NULL,
                    "SUBJECT_ID" NVARCHAR(160) NOT NULL,
                    "ACTION" NVARCHAR(40) NOT NULL,
                    "RATIONALE" NVARCHAR(2000) NOT NULL,
                    "EVIDENCE_ACKNOWLEDGED" BOOLEAN NOT NULL,
                    "SNAPSHOT_VERSION" NVARCHAR(40) NOT NULL,
                    "SNAPSHOT_AS_OF" TIMESTAMP NOT NULL,
                    "POLICY_ID" NVARCHAR(80) NOT NULL,
                    "PRINCIPAL_HASH" NVARCHAR(64) NOT NULL,
                    "ACCESS_SCOPE_HASH" NVARCHAR(64) NOT NULL,
                    "CITED_EVIDENCE_IDS" NCLOB NOT NULL,
                    CHECK ("ACTION" IN (
                        'REQUEST_INFORMATION', 'ESCALATE_REVIEW', 'MONITOR'
                    )),
                    CHECK ("EVIDENCE_ACKNOWLEDGED" = TRUE),
                    CHECK (LENGTH("RATIONALE") >= 20)
                )
                """,
            ),
        ]
        created: list[str] = []
        connection = self.connect()
        cursor = connection.cursor()
        try:
            for table_name, sql in statements:
                cursor.execute(
                    "SELECT COUNT(*) FROM SYS.TABLES "
                    "WHERE SCHEMA_NAME = ? AND TABLE_NAME = ?",
                    (self.schema, table_name),
                )
                if int(cursor.fetchone()[0]) == 0:
                    cursor.execute(sql)
                    created.append(table_name)
            audit_columns = {
                "HTTP_REQUEST_ID": "NVARCHAR(64)",
                "RETRIEVAL_STATUS": "NVARCHAR(40)",
                "CACHE_STATUS": "NVARCHAR(40)",
            }
            for column_name, column_type in audit_columns.items():
                cursor.execute(
                    "SELECT COUNT(*) FROM SYS.TABLE_COLUMNS "
                    "WHERE SCHEMA_NAME = ? AND TABLE_NAME = ? AND COLUMN_NAME = ?",
                    (self.schema, self.AUDIT_TABLE, column_name),
                )
                if int(cursor.fetchone()[0]) == 0:
                    cursor.execute(
                        f"ALTER TABLE {self.qualified_audit_table} "
                        f'ADD ("{column_name}" {column_type})'
                    )
                    created.append(f"{self.AUDIT_TABLE}.{column_name}")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()
        return tuple(created)

    def insert_chunks(
        self,
        chunks_and_vectors: Iterable[tuple[CorpusChunk, list[float]]],
        *,
        embedding_model: str,
        embedding_version: str,
    ) -> tuple[int, int]:
        inserted = 0
        unchanged = 0
        connection = self.connect()
        cursor = connection.cursor()
        try:
            for chunk, vector in chunks_and_vectors:
                chunk.validate()
                if not vector:
                    raise ValueError(f"Chunk {chunk.chunk_id} has an empty vector")
                cursor.execute(
                    f"""
                    SELECT
                        "CONTENT_HASH",
                        "DOCUMENT_ID",
                        "SOURCE_ID",
                        "TITLE",
                        "CORPUS_ID",
                        "REGION",
                        "ACCESS_SCOPE",
                        "CLASSIFICATION",
                        "DOCUMENT_VERSION",
                        TO_NVARCHAR(
                            "EFFECTIVE_FROM",
                            'YYYY-MM-DD"T"HH24:MI:SS'
                        ),
                        CASE
                            WHEN "EFFECTIVE_TO" IS NULL THEN NULL
                            ELSE TO_NVARCHAR(
                                "EFFECTIVE_TO",
                                'YYYY-MM-DD"T"HH24:MI:SS'
                            )
                        END,
                        "APPROVED",
                        "SYNTHETIC",
                        "PROVENANCE",
                        "EMBEDDING_MODEL",
                        "EMBEDDING_VERSION",
                        "EMBEDDING_DIM"
                    """
                    f"FROM {self.qualified_chunk_table} WHERE \"CHUNK_ID\" = ?",
                    (chunk.chunk_id,),
                )
                existing = cursor.fetchone()
                expected = (
                    chunk.content_hash,
                    chunk.document_id,
                    chunk.source_id,
                    chunk.title,
                    chunk.corpus_id,
                    chunk.region,
                    chunk.access_scope,
                    chunk.classification,
                    chunk.document_version,
                    chunk.effective_from,
                    chunk.effective_to,
                    chunk.approved,
                    chunk.synthetic,
                    chunk.provenance,
                    embedding_model,
                    embedding_version,
                    len(vector),
                )
                if existing:
                    if tuple(existing) != expected:
                        raise ValueError(
                            f"Chunk {chunk.chunk_id} already exists with different "
                            "content, governance metadata, or embedding provenance"
                        )
                    unchanged += 1
                    continue

                cursor.execute(
                    f"""
                    INSERT INTO {self.qualified_chunk_table} (
                        "CHUNK_ID", "DOCUMENT_ID", "SOURCE_ID", "TITLE",
                        "CHUNK_TEXT", "CONTENT_HASH", "CORPUS_ID", "REGION",
                        "ACCESS_SCOPE", "CLASSIFICATION", "DOCUMENT_VERSION",
                        "EFFECTIVE_FROM", "EFFECTIVE_TO", "APPROVED", "SYNTHETIC",
                        "PROVENANCE", "EMBEDDING_MODEL", "EMBEDDING_VERSION",
                        "EMBEDDING_DIM", "EMBEDDING", "CREATED_AT"
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        TO_REAL_VECTOR(?), ?
                    )
                    """,
                    (
                        chunk.chunk_id,
                        chunk.document_id,
                        chunk.source_id,
                        chunk.title,
                        chunk.chunk_text,
                        chunk.content_hash,
                        chunk.corpus_id,
                        chunk.region,
                        chunk.access_scope,
                        chunk.classification,
                        chunk.document_version,
                        chunk.effective_from,
                        chunk.effective_to,
                        chunk.approved,
                        chunk.synthetic,
                        chunk.provenance,
                        embedding_model,
                        embedding_version,
                        len(vector),
                        json.dumps(vector, separators=(",", ":")),
                        datetime.now(timezone.utc).replace(tzinfo=None),
                    ),
                )
                inserted += 1
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()
        return inserted, unchanged

    def search(
        self,
        query_vector: list[float],
        *,
        corpus_id: str,
        region: str,
        access_scope: str,
        embedding_model: str,
        embedding_version: str,
        as_of: str,
        min_similarity: float,
        top_k: int = 4,
    ) -> list[RetrievedChunk]:
        if not 1 <= top_k <= 50:
            raise ValueError("top_k must be between 1 and 50")
        if not query_vector:
            raise ValueError("Query vector must not be empty")
        if not -1.0 <= min_similarity <= 1.0:
            raise ValueError("min_similarity must be between -1 and 1")
        as_of_value = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
        if as_of_value.tzinfo is not None:
            as_of_value = as_of_value.astimezone(timezone.utc).replace(tzinfo=None)
        vector_json = json.dumps(query_vector, separators=(",", ":"))
        connection = self.connect()
        cursor = connection.cursor()
        try:
            cursor.execute(
                f"""
                SELECT TOP {top_k} *
                FROM (
                    SELECT
                        "CHUNK_ID",
                        "DOCUMENT_ID",
                        "SOURCE_ID",
                        "TITLE",
                        "CHUNK_TEXT",
                        COSINE_SIMILARITY(
                            "EMBEDDING", TO_REAL_VECTOR(?)
                        ) AS "SIMILARITY",
                        "SYNTHETIC",
                        "PROVENANCE"
                    FROM {self.qualified_chunk_table}
                    WHERE "CORPUS_ID" = ?
                      AND "APPROVED" = TRUE
                      AND "SYNTHETIC" = FALSE
                      AND ("REGION" = ? OR "REGION" = 'GLOBAL')
                      AND (
                          "ACCESS_SCOPE" = ?
                          OR "ACCESS_SCOPE" = 'PUBLIC_DEMO'
                      )
                      AND "EFFECTIVE_FROM" <= ?
                      AND ("EFFECTIVE_TO" IS NULL OR "EFFECTIVE_TO" > ?)
                      AND "EMBEDDING_MODEL" = ?
                      AND "EMBEDDING_VERSION" = ?
                      AND "EMBEDDING_DIM" = ?
                ) AS "PERMITTED_CANDIDATES"
                WHERE "SIMILARITY" >= ?
                ORDER BY "SIMILARITY" DESC
                WITH HINT (NO_VECTOR_INDEX)
                """,
                (
                    vector_json,
                    corpus_id,
                    region,
                    access_scope,
                    as_of_value,
                    as_of_value,
                    embedding_model,
                    embedding_version,
                    len(query_vector),
                    min_similarity,
                ),
            )
            chunks = [
                RetrievedChunk(
                    chunk_id=row[0],
                    document_id=row[1],
                    source_id=row[2],
                    title=row[3],
                    chunk_text=row[4],
                    similarity=float(row[5]),
                    synthetic=bool(row[6]),
                    provenance=row[7],
                )
                for row in cursor.fetchall()
            ]
            if any(chunk.synthetic for chunk in chunks):
                raise RuntimeError(
                    "HANA retrieval returned a synthetic chunk despite the "
                    "mandatory SYNTHETIC=FALSE predicate"
                )
            return chunks
        finally:
            cursor.close()
            connection.close()

    def append_audit(self, record: dict[str, Any]) -> None:
        required = {
            "request_id",
            "created_at",
            "subject_id",
            "principal_hash",
            "access_scope_hash",
            "bundle_hash",
            "evidence_source_ids",
            "retrieved_chunk_ids",
            "prompt_version",
            "generation_mode",
            "response_hash",
            "validation_status",
        }
        missing = sorted(required.difference(record))
        if missing:
            raise ValueError(f"Audit record is missing required keys: {missing}")
        connection = self.connect()
        cursor = connection.cursor()
        try:
            cursor.execute(
                f"""
                INSERT INTO {self.qualified_audit_table} (
                    "REQUEST_ID", "CREATED_AT", "SUBJECT_ID", "PRINCIPAL_HASH",
                    "ACCESS_SCOPE_HASH", "BUNDLE_HASH", "EVIDENCE_SOURCE_IDS",
                    "RETRIEVED_CHUNK_IDS", "PROMPT_VERSION", "GENERATION_MODE",
                    "MODEL_NAME", "MODEL_VERSION", "MODEL_REQUEST_ID",
                    "RESPONSE_HASH", "VALIDATION_STATUS", "FAILURE_CODE",
                    "HTTP_REQUEST_ID", "RETRIEVAL_STATUS", "CACHE_STATUS"
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    record["request_id"],
                    record["created_at"],
                    record["subject_id"],
                    record["principal_hash"],
                    record["access_scope_hash"],
                    record["bundle_hash"],
                    json.dumps(record["evidence_source_ids"], separators=(",", ":")),
                    json.dumps(record["retrieved_chunk_ids"], separators=(",", ":")),
                    record["prompt_version"],
                    record["generation_mode"],
                    record.get("model_name"),
                    record.get("model_version"),
                    record.get("model_request_id"),
                    record["response_hash"],
                    record["validation_status"],
                    record.get("failure_code"),
                    record.get("http_request_id"),
                    record.get("retrieval_status"),
                    record.get("cache_status"),
                ),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def list_audit(
        self,
        *,
        subject_id: str,
        principal_hash: str,
        access_scope_hash: str,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise ValueError("Audit limit must be between 1 and 100")
        connection = self.connect()
        cursor = connection.cursor()
        try:
            cursor.execute(
                f"""
                SELECT TOP {limit}
                    "REQUEST_ID", "CREATED_AT", "SUBJECT_ID",
                    "EVIDENCE_SOURCE_IDS", "RETRIEVED_CHUNK_IDS",
                    "PROMPT_VERSION", "GENERATION_MODE", "MODEL_NAME",
                    "MODEL_VERSION", "MODEL_REQUEST_ID", "RESPONSE_HASH",
                    "VALIDATION_STATUS", "FAILURE_CODE", "HTTP_REQUEST_ID",
                    "RETRIEVAL_STATUS", "CACHE_STATUS"
                FROM {self.qualified_audit_table}
                WHERE "SUBJECT_ID" = ?
                  AND "PRINCIPAL_HASH" = ?
                  AND "ACCESS_SCOPE_HASH" = ?
                ORDER BY "CREATED_AT" DESC, "REQUEST_ID" DESC
                """,
                (subject_id, principal_hash, access_scope_hash),
            )
            return [
                {
                    "request_id": row[0],
                    "created_at": row[1].isoformat() + "Z",
                    "subject_id": row[2],
                    "evidence_source_ids": json.loads(row[3] or "[]"),
                    "retrieved_chunk_ids": json.loads(row[4] or "[]"),
                    "prompt_version": row[5],
                    "generation_mode": row[6],
                    "model_name": row[7],
                    "model_version": row[8],
                    "model_request_id": row[9],
                    "response_hash": row[10],
                    "validation_status": row[11],
                    "failure_code": row[12],
                    "http_request_id": row[13],
                    "retrieval_status": row[14],
                    "cache_status": row[15],
                    "persistence": "SAP_HANA",
                }
                for row in cursor.fetchall()
            ]
        finally:
            cursor.close()
            connection.close()

    def append_decision(self, record: dict[str, Any]) -> None:
        allowed_actions = {"REQUEST_INFORMATION", "ESCALATE_REVIEW", "MONITOR"}
        required = {
            "decision_id",
            "created_at",
            "subject_id",
            "action",
            "rationale",
            "evidence_acknowledged",
            "snapshot_version",
            "snapshot_as_of",
            "policy_id",
            "principal_hash",
            "access_scope_hash",
            "cited_evidence_ids",
        }
        missing = sorted(required.difference(record))
        if missing:
            raise ValueError(f"Decision record is missing required keys: {missing}")
        if record["action"] not in allowed_actions:
            raise ValueError("Unsupported workbench decision action")
        rationale = str(record["rationale"]).strip()
        if len(rationale) < 20:
            raise ValueError("Decision rationale must contain at least 20 characters")
        if record["evidence_acknowledged"] is not True:
            raise ValueError("Decision evidence must be acknowledged")
        cited = list(record["cited_evidence_ids"])
        if not cited:
            raise ValueError("Decision must cite at least one evidence source")

        connection = self.connect()
        cursor = connection.cursor()
        try:
            cursor.execute(
                f"""
                INSERT INTO "{self.schema}"."{self.DECISION_TABLE}" (
                    "DECISION_ID", "CREATED_AT", "SUBJECT_ID", "ACTION",
                    "RATIONALE", "EVIDENCE_ACKNOWLEDGED", "SNAPSHOT_VERSION",
                    "SNAPSHOT_AS_OF", "POLICY_ID", "PRINCIPAL_HASH",
                    "ACCESS_SCOPE_HASH", "CITED_EVIDENCE_IDS"
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["decision_id"],
                    record["created_at"],
                    record["subject_id"],
                    record["action"],
                    rationale,
                    True,
                    record["snapshot_version"],
                    record["snapshot_as_of"],
                    record["policy_id"],
                    record["principal_hash"],
                    record["access_scope_hash"],
                    json.dumps(cited, separators=(",", ":")),
                ),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def list_decisions(
        self,
        *,
        subject_id: str,
        access_scope_hash: str,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise ValueError("Decision limit must be between 1 and 100")
        connection = self.connect()
        cursor = connection.cursor()
        try:
            cursor.execute(
                f"""
                SELECT TOP {limit}
                    "DECISION_ID", "CREATED_AT", "SUBJECT_ID", "ACTION",
                    "RATIONALE", "EVIDENCE_ACKNOWLEDGED", "SNAPSHOT_VERSION",
                    "SNAPSHOT_AS_OF", "POLICY_ID", "PRINCIPAL_HASH",
                    "CITED_EVIDENCE_IDS"
                FROM "{self.schema}"."{self.DECISION_TABLE}"
                WHERE "SUBJECT_ID" = ?
                  AND "ACCESS_SCOPE_HASH" = ?
                ORDER BY "CREATED_AT" DESC, "DECISION_ID" DESC
                """,
                (subject_id, access_scope_hash),
            )
            return [
                {
                    "decision_id": row[0],
                    "created_at": row[1].isoformat() + "Z",
                    "subject_id": row[2],
                    "action": row[3],
                    "rationale": row[4],
                    "evidence_acknowledged": bool(row[5]),
                    "snapshot_version": row[6],
                    "snapshot_as_of": row[7].isoformat() + "Z",
                    "policy_id": row[8],
                    "principal_hash": row[9],
                    "cited_evidence_ids": json.loads(row[10] or "[]"),
                    "persistence": "SAP_HANA",
                    "receipt_status": "APPENDED",
                }
                for row in cursor.fetchall()
            ]
        finally:
            cursor.close()
            connection.close()
