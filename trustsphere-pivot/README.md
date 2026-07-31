# TrustSphere Pivot — Exposure Triage Vertical Slice

This package implements the first end-to-end slice of the pivoted TrustSphere
solution using the **organizer-provided challenge dataset already hosted in the
supplied SAP HANA Cloud schema**:

1. expose label, timing, and link-quality defects without silently repairing
   them;
2. rank unresolved alerts by observable regulatory and monetary exposure;
3. surface deterministic case-consolidation candidates;
4. create the event contract needed to measure real analyst touch time.

The source is classified as `ORGANIZER_PROVIDED_CHALLENGE_DATA`. That means the
MVP genuinely reads the supplied records through authenticated HANA SQL, but it
does **not** relabel those records as verified customer, production, or
real-world banking data. The generated explanation layer can cite these source
records; it must retain the same classification.

The queue is **not a predictive risk model**. It does not use the legacy risk
scores, resolved outcomes, or a claimed probability of financial crime. Its
ordering is an explainable operating policy:

1. regulatory exposure;
2. SLA urgency;
3. monetary exposure;
4. consolidation opportunity;
5. oldest alert first as a deterministic tie-breaker.

## Evidence boundary

- The current legacy score components remain unsuitable for re-weighting
  (best-direction AUC approximately 0.50–0.51).
- Conflicted labels are routed to reconciliation and excluded from any future
  training set.
- Existing elapsed-time fields are not treated as analyst effort.
- No cost, review-time, false-positive reduction, or model-lift claim is emitted
  by this package.
- The generated snapshot records its HANA source schema, policy version,
  generation time, query/export row counts, and whether the visible queue is
  truncated.
- Every version 2 snapshot records `extraction_method: HANA_SQL`, an identifier
  and SHA-256 digest for the exact rendered queue and quality-gate SQL, and
  credential-free connection fingerprints.
- The host and authenticated principal are hashed. Passwords, tokens, raw host
  names, raw usernames, and environment-file paths are never written into the
  snapshot.

## Layout

- `sql/01_foundation_quality.sql` — deployable quality and reconciliation views.
- `sql/02_open_exposure_queue.sql` — read-only queue query used by the snapshot.
- `sql/03_point_in_time_features.sql` — leakage-safe behavioural/network feature
  view for later PAL/APL testing.
- `sql/04_workflow_events.sql` — workflow-event and active-touch-time contract.
- `tools/build_live_snapshot.py` — read-only HANA exporter.
- `tools/verify_snapshot.py` — deterministic delivery checks.
- `tests/` — local policy and snapshot-contract tests.

## Build a live snapshot

The exporter needs these settings:

- `HANA_HOST`
- `HANA_PORT`
- `HANA_USER`
- `HANA_PASSWORD`
- `HANA_SCHEMA`
- `HANA_ENCRYPT` (optional; defaults to `true`)
- `HANA_SSL_VALIDATE_CERTIFICATE` (optional; defaults to `true`)

For local use, read the credentials from the supplied environment file. Its
path and contents are not included in the output:

```bash
PYTHONPATH=src ../.venv-hana/bin/python tools/build_live_snapshot.py \
  --env-file /path/to/team_02.env \
  --output run-output/triage_snapshot.json \
  --limit 100
```

For Cloud Foundry, bind/inject the same `HANA_*` values into the application
environment and avoid writing a credentials file:

```bash
PYTHONPATH=src python tools/build_live_snapshot.py \
  --from-environment \
  --output run-output/triage_snapshot.json \
  --limit 100
```

`--env-file` and `--from-environment` are mutually exclusive. TLS certificate
validation is enabled by default in both modes. Disable it only when an
explicitly reviewed platform configuration requires that exception.

The output contract includes:

```json
{
  "data_mode": "ORGANIZER_PROVIDED_CHALLENGE_DATA",
  "source": {
    "system": "SAP HANA Cloud",
    "schema": "TEAM_02",
    "mode": "read_only_snapshot",
    "extraction_method": "HANA_SQL",
    "credential_origin": "ORGANIZER_PROVIDED",
    "query_id": "trustsphere-pivot-exposure-snapshot-v2",
    "query_sha256": "<64 lowercase hexadecimal characters>",
    "exporter": {
      "name": "trustsphere-pivot-live-snapshot",
      "version": "2.0.0"
    },
    "row_counts": {
      "queue_query_rows": 0,
      "quality_query_rows": 1,
      "exported_queue_rows": 0
    }
  }
}
```

The illustrative row counts above are contract examples, not claims about the
live dataset. A real snapshot populates them from the successful HANA query
results.

Then verify the artifact:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 tools/verify_snapshot.py \
  run-output/triage_snapshot.json
```

The deployable view definitions can also be validated against the live source
without creating any database objects:

```bash
PYTHONPATH=src ../.venv-hana/bin/python tools/validate_readonly_sql.py \
  --env-file /path/to/team_02.env
```

## Deployment boundary

The live snapshot query is read-only. The view and workflow-event DDL files are
provided for review but are not applied to HANA automatically. Deploy them only
after the label owner, workflow owner, retention policy, and service account
have been confirmed.
