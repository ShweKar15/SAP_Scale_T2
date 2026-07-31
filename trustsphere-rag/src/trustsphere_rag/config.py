from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


def load_env_file(path: Path) -> dict[str, str]:
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        raise PermissionError(
            f"Credential file {path} must not be group/world accessible; "
            "set mode 0600"
        )
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values


def _binding_credentials_from_vcap(raw: str) -> list[tuple[str, dict[str, Any]]]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("VCAP_SERVICES must contain valid JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("VCAP_SERVICES must contain a JSON object")
    bindings: list[tuple[str, dict[str, Any]]] = []
    for label, services in payload.items():
        if not isinstance(services, list):
            continue
        for service in services:
            if not isinstance(service, dict):
                continue
            credentials = service.get("credentials")
            if isinstance(credentials, dict):
                binding_name = " ".join(
                    str(service.get(key) or "")
                    for key in ("name", "label", "tags")
                )
                bindings.append(
                    (f"{label} {binding_name}".strip().lower(), credentials)
                )
    return bindings


def _binding_credentials_from_root(root: Path) -> list[tuple[str, dict[str, Any]]]:
    if not root.is_dir():
        raise ValueError("SERVICE_BINDING_ROOT must point to a directory")
    bindings: list[tuple[str, dict[str, Any]]] = []
    for binding in sorted(path for path in root.iterdir() if path.is_dir()):
        values: dict[str, Any] = {}
        for item in sorted(path for path in binding.iterdir() if path.is_file()):
            values[item.name] = item.read_text(encoding="utf-8").strip()
        label = " ".join(
            str(values.get(key) or "") for key in ("type", "provider", "label")
        )
        bindings.append((f"{binding.name} {label}".strip().lower(), values))
    return bindings


def _first(
    values: dict[str, Any],
    *keys: str,
) -> str | None:
    for key in keys:
        value = values.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def _service_url(credentials: dict[str, Any]) -> str | None:
    service_urls = credentials.get("serviceurls")
    if isinstance(service_urls, dict):
        value = _first(
            service_urls,
            "AI_API_URL",
            "ai_api_url",
            "api_url",
        )
        if value:
            return value
    return _first(credentials, "AI_API_URL", "api_url", "service_url")


def load_runtime_environment(
    values: dict[str, str] | None = None,
) -> dict[str, str]:
    """Resolve normalized HANA/AI Core settings without persisting secrets.

    Explicit environment variables take precedence. Missing values may be
    populated from Cloud Foundry ``VCAP_SERVICES`` or service-binding files.
    """

    environment = dict(values if values is not None else os.environ)
    bindings: list[tuple[str, dict[str, Any]]] = []
    if environment.get("VCAP_SERVICES", "").strip():
        bindings.extend(
            _binding_credentials_from_vcap(environment["VCAP_SERVICES"])
        )
    binding_root = environment.get("SERVICE_BINDING_ROOT", "").strip()
    if binding_root:
        bindings.extend(_binding_credentials_from_root(Path(binding_root)))

    expanded_bindings: list[tuple[str, dict[str, Any]]] = []
    for label, credentials in bindings:
        database = credentials.get("database")
        if isinstance(database, dict):
            expanded_bindings.append((f"{label} hana database", database))
        ai_core = credentials.get("ai_core")
        if isinstance(ai_core, dict):
            expanded_bindings.append((f"{label} ai-core", ai_core))
        expanded_bindings.append((label, credentials))

    normalized: dict[str, str] = {}
    for label, credentials in expanded_bindings:
        is_hana = "hana" in label or all(
            _first(credentials, key) is not None
            for key in ("host", "port", "password")
        )
        is_ai_core = (
            "aicore" in label
            or "ai-core" in label
            or (
                _first(credentials, "clientid", "client_id") is not None
                and _service_url(credentials) is not None
            )
        )
        if is_hana:
            mapping = {
                "HANA_HOST": _first(credentials, "host", "hostname"),
                "HANA_PORT": _first(credentials, "port"),
                "HANA_USER": _first(credentials, "user", "username"),
                "HANA_PASSWORD": _first(credentials, "password"),
                "HANA_SOURCE_SCHEMA": _first(
                    credentials,
                    "source_schema",
                    "schema",
                ),
                "HANA_APP_SCHEMA": _first(
                    credentials,
                    "app_schema",
                    "user",
                    "username",
                    "schema",
                ),
            }
            normalized.update(
                {
                    key: value
                    for key, value in mapping.items()
                    if value is not None and key not in normalized
                }
            )
        if is_ai_core:
            mapping = {
                "AICORE_CLIENT_ID": _first(
                    credentials,
                    "clientid",
                    "client_id",
                ),
                "AICORE_CLIENT_SECRET": _first(
                    credentials,
                    "clientsecret",
                    "client_secret",
                ),
                "AICORE_AUTH_URL": _first(
                    credentials,
                    "url",
                    "auth_url",
                ),
                "AICORE_API_URL": _service_url(credentials),
                "AICORE_RESOURCE_GROUP": _first(
                    credentials,
                    "resource_group",
                    "resourceGroup",
                ),
            }
            normalized.update(
                {
                    key: value
                    for key, value in mapping.items()
                    if value is not None and key not in normalized
                }
            )

    for key, value in environment.items():
        if isinstance(value, str) and value.strip():
            normalized[key] = value
    return normalized


def checked_identifier(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise ValueError(f"Unsafe SAP HANA identifier: {value!r}")
    return value.upper()


def _required(values: dict[str, str], key: str) -> str:
    value = values.get(key, "").strip()
    if not value:
        raise ValueError(f"Missing required configuration: {key}")
    return value


def _bool(values: dict[str, str], key: str, default: bool) -> bool:
    raw = values.get(key)
    if raw is None:
        return default
    if raw.lower() in {"1", "true", "yes"}:
        return True
    if raw.lower() in {"0", "false", "no"}:
        return False
    raise ValueError(f"{key} must be true or false")


def _token_url(raw: str) -> str:
    value = raw.rstrip("/")
    value = value if value.endswith("/oauth/token") else value + "/oauth/token"
    if urlparse(value).scheme != "https":
        raise ValueError("AICORE_AUTH_URL must use HTTPS")
    return value


def _ai_base_url(values: dict[str, str]) -> str:
    raw = values.get("AICORE_BASE_URL") or values.get("AICORE_API_URL")
    if not raw:
        raise ValueError("Missing AICORE_BASE_URL or AICORE_API_URL")
    value = raw.rstrip("/")
    value = value if value.endswith("/v2") else value + "/v2"
    if urlparse(value).scheme != "https":
        raise ValueError("AICORE_BASE_URL or AICORE_API_URL must use HTTPS")
    return value


@dataclass(frozen=True)
class HanaSettings:
    host: str
    port: int
    user: str
    password: str
    source_schema: str
    app_schema: str
    encrypt: bool = True
    validate_certificate: bool = True

    @classmethod
    def from_values(cls, values: dict[str, str]) -> "HanaSettings":
        source_schema = (
            values.get("HANA_SOURCE_SCHEMA")
            or values.get("HANA_SCHEMA")
            or ""
        )
        app_schema = values.get("HANA_APP_SCHEMA") or values.get("HANA_USER") or ""
        encrypt = _bool(values, "HANA_ENCRYPT", True)
        validate_certificate = _bool(
            values,
            "HANA_SSL_VALIDATE_CERTIFICATE",
            True,
        )
        if not encrypt or not validate_certificate:
            raise ValueError(
                "SAP HANA Cloud connections require encryption and certificate "
                "validation"
            )
        return cls(
            host=_required(values, "HANA_HOST"),
            port=int(_required(values, "HANA_PORT")),
            user=_required(values, "HANA_USER"),
            password=_required(values, "HANA_PASSWORD"),
            source_schema=checked_identifier(source_schema),
            app_schema=checked_identifier(app_schema),
            encrypt=encrypt,
            validate_certificate=validate_certificate,
        )


@dataclass(frozen=True)
class AICoreSettings:
    client_id: str
    client_secret: str
    auth_url: str
    base_url: str
    resource_group: str
    orchestration_deployment_id: str | None = None

    @classmethod
    def from_values(cls, values: dict[str, str]) -> "AICoreSettings":
        return cls(
            client_id=_required(values, "AICORE_CLIENT_ID"),
            client_secret=_required(values, "AICORE_CLIENT_SECRET"),
            auth_url=_token_url(_required(values, "AICORE_AUTH_URL")),
            base_url=_ai_base_url(values),
            resource_group=_required(values, "AICORE_RESOURCE_GROUP"),
            orchestration_deployment_id=(
                values.get("RAG_ORCHESTRATION_DEPLOYMENT_ID") or None
            ),
        )
