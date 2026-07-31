from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

from .config import AICoreSettings, HanaSettings
from .hana import HanaVectorStore


def _oauth_token(settings: AICoreSettings) -> str:
    body = urllib.parse.urlencode(
        {
            "grant_type": "client_credentials",
            "client_id": settings.client_id,
            "client_secret": settings.client_secret,
        }
    ).encode("utf-8")
    request = urllib.request.Request(settings.auth_url, data=body, method="POST")
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.loads(response.read())
    token = payload.get("access_token")
    if not token:
        raise RuntimeError("AI Core token response has no access_token")
    return str(token)


def _get_json(
    url: str,
    token: str,
    resource_group: str,
) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "AI-Resource-Group": resource_group,
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())


def _items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    for key in ("resources", "models", "deployments", "data"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    return []


def inspect_capabilities(
    hana: HanaSettings,
    ai_core: AICoreSettings,
) -> dict[str, Any]:
    store = HanaVectorStore(hana)
    vector_similarity = store.vector_capability()
    chunk_table_exists = store.table_exists(store.CHUNK_TABLE)
    audit_table_exists = store.table_exists(store.AUDIT_TABLE)
    decision_table_exists = store.table_exists(store.DECISION_TABLE)
    token = _oauth_token(ai_core)
    deployments = _items(
        _get_json(
            f"{ai_core.base_url}/lm/deployments",
            token,
            ai_core.resource_group,
        )
    )
    model_payload = _get_json(
        f"{ai_core.base_url}/lm/scenarios/foundation-models/models",
        token,
        ai_core.resource_group,
    )
    models = _items(model_payload)
    model_names = sorted(
        {
            str(item.get("model") or item.get("name") or item.get("modelName"))
            for item in models
            if item.get("model") or item.get("name") or item.get("modelName")
        }
    )
    embedding_models = [
        name
        for name in model_names
        if "embed" in name.lower() or "multilingual" in name.lower()
    ]
    model_versions: dict[str, list[str]] = {}
    for item in models:
        name = str(item.get("model") or item.get("name") or item.get("modelName") or "")
        if not name:
            continue
        version = item.get("version") or item.get("modelVersion")
        if version is not None:
            model_versions.setdefault(name, []).append(str(version))
    model_versions = {
        name: sorted(set(versions))
        for name, versions in sorted(model_versions.items())
    }
    running_deployments = []
    for item in deployments:
        if str(item.get("status", "")).upper() != "RUNNING":
            continue
        running_deployments.append(
            {
                "id": item.get("id"),
                "configuration_name": item.get("configurationName"),
                "scenario_id": item.get("scenarioId"),
                "status": item.get("status"),
            }
        )
    return {
        "hana": {
            "connected": True,
            "source_schema": hana.source_schema,
            "app_schema": hana.app_schema,
            "vector_cosine_self_similarity": vector_similarity,
            "rag_chunk_table_exists": chunk_table_exists,
            "rag_chunk_rows": (
                store.count_rows(store.CHUNK_TABLE) if chunk_table_exists else 0
            ),
            "rag_audit_table_exists": audit_table_exists,
            "rag_audit_rows": (
                store.count_rows(store.AUDIT_TABLE) if audit_table_exists else 0
            ),
            "workbench_decision_table_exists": decision_table_exists,
            "workbench_decision_rows": (
                store.count_rows(store.DECISION_TABLE)
                if decision_table_exists
                else 0
            ),
        },
        "ai_core": {
            "authenticated": True,
            "resource_group": ai_core.resource_group,
            "running_deployments": running_deployments,
            "available_model_count": len(model_names),
            "embedding_model_candidates": embedding_models,
            "model_versions": model_versions,
            "model_names": model_names,
        },
    }
