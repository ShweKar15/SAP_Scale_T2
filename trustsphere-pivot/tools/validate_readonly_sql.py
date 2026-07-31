from __future__ import annotations

import argparse
import re
from pathlib import Path

from hdbcli import dbapi

from build_live_snapshot import checked_schema, env_bool, load_env, load_sql


def extract_view_selects(sql: str) -> list[tuple[str, str]]:
    pattern = re.compile(
        r'CREATE\s+OR\s+REPLACE\s+VIEW\s+("[^"]+"\."[^"]+")\s+AS\s+'
        r"(.*?);(?=\s*(?:CREATE\s+OR\s+REPLACE\s+VIEW|\Z))",
        re.IGNORECASE | re.DOTALL,
    )
    return [(name, body.strip()) for name, body in pattern.findall(sql)]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", required=True, type=Path)
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[1]
    env = load_env(args.env_file)
    schema = checked_schema(env["HANA_SCHEMA"])
    encrypt = env_bool(env, "HANA_ENCRYPT", True)
    validate_certificate = env_bool(
        env,
        "HANA_SSL_VALIDATE_CERTIFICATE",
        True,
    )
    connection = dbapi.connect(
        address=env["HANA_HOST"],
        port=int(env["HANA_PORT"]),
        user=env["HANA_USER"],
        password=env["HANA_PASSWORD"],
        encrypt=encrypt,
        sslValidateCertificate=validate_certificate,
    )
    cursor = connection.cursor()
    checked: list[str] = []
    try:
        for filename in ("01_foundation_quality.sql", "03_point_in_time_features.sql"):
            sql = load_sql(project_root / "sql" / filename, schema)
            views = extract_view_selects(sql)
            if not views:
                raise RuntimeError(f"No view SELECT statements found in {filename}")
            for view_name, body in views:
                cursor.execute(f"SELECT * FROM ({body}) Q LIMIT 1")
                cursor.fetchone()
                checked.append(view_name)
    finally:
        cursor.close()
        connection.close()

    print(
        {
            "ok": True,
            "mode": "read_only_select_validation",
            "views_checked": checked,
        }
    )


if __name__ == "__main__":
    main()
