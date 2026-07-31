from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from .capabilities import inspect_capabilities
from .config import AICoreSettings, HanaSettings, load_env_file
from .evidence import (
    bundle_from_snapshot,
    source_data_classification,
    source_data_label,
    source_data_mode,
    source_from_retrieved_chunk,
)
from .hana import HanaVectorStore, load_corpus
from .pipeline import audit_record, explain
from .sap_ai import SapOrchestrationClient
from .validation import render_explanation


def _settings(path: Path) -> tuple[HanaSettings, AICoreSettings, dict[str, str]]:
    values = load_env_file(path)
    return (
        HanaSettings.from_values(values),
        AICoreSettings.from_values(values),
        values,
    )


def _print_result(
    bundle: Any,
    result: Any,
    *,
    snapshot_payload: dict[str, Any],
    warnings: list[dict[str, str]] | None = None,
) -> None:
    print(
        json.dumps(
            {
                "subject_id": bundle.subject_id,
                "bundle_hash": bundle.bundle_hash,
                "source_data_mode": source_data_mode(snapshot_payload),
                "source_data_label": source_data_label(snapshot_payload),
                "source_data_classification": source_data_classification(
                    snapshot_payload
                ),
                "generation_mode": result.generation_mode,
                "validation_status": result.validation_status,
                "prompt_version": result.prompt_version,
                "model_name": result.model_name,
                "model_version": result.model_version,
                "model_request_id": result.model_request_id,
                "fallback_reason": result.fallback_reason,
                "warnings": warnings or [],
                "response_hash": result.response_hash,
                "explanation": render_explanation(result.explanation),
            },
            indent=2,
            ensure_ascii=False,
        )
    )


def command_offline(args: argparse.Namespace) -> None:
    snapshot_payload = json.loads(args.snapshot.read_text(encoding="utf-8"))
    bundle = bundle_from_snapshot(
        args.snapshot,
        args.alert_id,
        args.question,
        access_scope=args.access_scope,
        allow_non_real_test_data=args.allow_non_real_test_data,
    )
    result = explain(bundle)
    _print_result(bundle, result, snapshot_payload=snapshot_payload)


def command_check(args: argparse.Namespace) -> None:
    hana, ai_core, _ = _settings(args.env_file)
    print(json.dumps(inspect_capabilities(hana, ai_core), indent=2))


def command_bootstrap(args: argparse.Namespace) -> None:
    hana, _, _ = _settings(args.env_file)
    store = HanaVectorStore(hana)
    created = store.bootstrap()
    print(
        json.dumps(
            {
                "ok": True,
                "app_schema": hana.app_schema,
                "created_tables": list(created),
                "already_present": not bool(created),
            }
        )
    )


def command_index(args: argparse.Namespace) -> None:
    hana, ai_core, _ = _settings(args.env_file)
    store = HanaVectorStore(hana)
    client = SapOrchestrationClient(ai_core)
    chunks = load_corpus(args.corpus)
    embedded: list[tuple[Any, list[float]]] = []
    response_models: set[str] = set()
    dimensions: set[int] = set()
    for chunk in chunks:
        response = client.embed(
            chunk.chunk_text,
            model_name=args.embedding_model,
            model_version=args.embedding_version,
            input_type="document",
        )
        response_models.add(response.model_name)
        dimensions.add(len(response.vector))
        embedded.append((chunk, response.vector))
    if len(dimensions) != 1:
        raise RuntimeError(f"Embedding dimensions changed within run: {dimensions}")
    if len(response_models) != 1:
        raise RuntimeError(
            f"Embedding model provenance changed within run: {response_models}"
        )
    inserted, unchanged = store.insert_chunks(
        embedded,
        embedding_model=args.embedding_model,
        embedding_version=args.embedding_version,
    )
    print(
        json.dumps(
            {
                "ok": True,
                "corpus": str(args.corpus.resolve()),
                "chunks": len(chunks),
                "inserted": inserted,
                "unchanged": unchanged,
                "embedding_model_requested": args.embedding_model,
                "embedding_version_requested": args.embedding_version,
                "embedding_model_returned": next(iter(response_models)),
                "embedding_dimension": next(iter(dimensions)),
            },
            indent=2,
        )
    )


def command_explain(args: argparse.Namespace) -> None:
    hana, ai_core, values = _settings(args.env_file)
    snapshot_payload = json.loads(args.snapshot.read_text(encoding="utf-8"))
    store = HanaVectorStore(hana)
    client = SapOrchestrationClient(ai_core)
    warnings: list[dict[str, str]] = []
    retrieved = []
    base_bundle = bundle_from_snapshot(
        args.snapshot,
        args.alert_id,
        args.question,
        access_scope=args.access_scope,
    )
    try:
        query_embedding = client.embed(
            args.question,
            model_name=args.embedding_model,
            model_version=args.embedding_version,
            input_type="query",
        )
        retrieved = store.search(
            query_embedding.vector,
            corpus_id=args.corpus_id,
            region=args.region,
            access_scope=args.access_scope,
            embedding_model=args.embedding_model,
            embedding_version=args.embedding_version,
            as_of=base_bundle.as_of,
            min_similarity=args.min_similarity,
            top_k=args.top_k,
        )
    except Exception as exc:
        warnings.append(
            {
                "warning": "vector_retrieval_failed",
                "error_type": type(exc).__name__,
                "fallback": "structured_evidence_only",
            }
        )

    if retrieved:
        bundle = bundle_from_snapshot(
            args.snapshot,
            args.alert_id,
            args.question,
            access_scope=args.access_scope,
            retrieved_sources=[
                source_from_retrieved_chunk(chunk) for chunk in retrieved
            ],
        )
    else:
        bundle = base_bundle
        warnings.append(
            {
                "warning": "no_relevant_vector_chunks",
                "error_type": "NONE",
                "fallback": "structured_evidence_only",
            }
        )
    result = explain(
        bundle,
        ai_client=client,
        model_name=args.chat_model,
        model_version=args.chat_version,
    )
    if args.write_audit:
        audit_salt = (
            args.audit_salt
            or values.get("RAG_AUDIT_SALT")
            or os.environ.get("RAG_AUDIT_SALT")
        )
        if not audit_salt:
            raise ValueError(
                "RAG_AUDIT_SALT is required when --write-audit is enabled"
            )
        store.append_audit(
            audit_record(
                bundle,
                result,
                principal_id=args.principal,
                audit_salt=audit_salt,
            )
        )
    _print_result(
        bundle,
        result,
        snapshot_payload=snapshot_payload,
        warnings=warnings,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="TrustSphere SAP HANA + AI Launchpad RAG framework"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    offline = subparsers.add_parser("offline")
    offline.add_argument(
        "--snapshot",
        required=True,
        type=Path,
        help=(
            "Accepted real-data snapshot or provenance-complete organizer "
            "challenge-data snapshot"
        ),
    )
    offline.add_argument("--alert-id", required=True, type=int)
    offline.add_argument("--question", required=True)
    offline.add_argument("--access-scope", default="PUBLIC_DEMO")
    offline.add_argument(
        "--allow-non-real-test-data",
        action="store_true",
        help=(
            "Explicit local-test override for non-real snapshots; unavailable "
            "through the web API and incompatible with live mode"
        ),
    )
    offline.set_defaults(function=command_offline)

    check = subparsers.add_parser("check")
    check.add_argument("--env-file", required=True, type=Path)
    check.set_defaults(function=command_check)

    bootstrap = subparsers.add_parser("bootstrap")
    bootstrap.add_argument("--env-file", required=True, type=Path)
    bootstrap.set_defaults(function=command_bootstrap)

    index = subparsers.add_parser("index")
    index.add_argument("--env-file", required=True, type=Path)
    index.add_argument("--corpus", required=True, type=Path)
    index.add_argument("--embedding-model", required=True)
    index.add_argument("--embedding-version", required=True)
    index.set_defaults(function=command_index)

    live = subparsers.add_parser("explain")
    live.add_argument("--env-file", required=True, type=Path)
    live.add_argument(
        "--snapshot",
        required=True,
        type=Path,
        help=(
            "Accepted real-data snapshot or provenance-complete organizer "
            "challenge-data snapshot derived through HANA SQL"
        ),
    )
    live.add_argument("--alert-id", required=True, type=int)
    live.add_argument("--question", required=True)
    live.add_argument("--corpus-id", default="trustsphere-investigation-v1")
    live.add_argument("--region", default="GLOBAL")
    live.add_argument("--access-scope", default="PUBLIC_DEMO")
    live.add_argument("--top-k", type=int, default=4)
    live.add_argument(
        "--min-similarity",
        type=float,
        default=0.25,
        help="Demo abstention threshold; calibrate before a pilot",
    )
    live.add_argument("--embedding-model", required=True)
    live.add_argument("--embedding-version", required=True)
    live.add_argument("--chat-model", required=True)
    live.add_argument("--chat-version", required=True)
    live.add_argument("--principal", default="demo-analyst")
    live.add_argument("--write-audit", action="store_true")
    live.add_argument(
        "--audit-salt",
        help="Demo-only CLI override; use RAG_AUDIT_SALT in normal operation",
    )
    live.set_defaults(function=command_explain)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    args.function(args)


if __name__ == "__main__":
    main()
