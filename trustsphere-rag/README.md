# TrustSphere RAG Framework

This is a framework-first, alert-centric RAG slice using only:

- **SAP HANA Cloud** for structured evidence, governed chunks, vectors,
  permission-filtered similarity search, and audit records.
- **SAP AI Core Generative AI Hub**, managed through **SAP AI Launchpad**, for
  Orchestration V2 embeddings and generation.

There is no dashboard dependency. A small Python CLI is the application glue;
it is not a third hosted data or AI platform.

## Verified live on 2026-07-31

Using the existing Team 02 service file:

- HANA authentication succeeded.
- `REAL_VECTOR`, `TO_REAL_VECTOR`, and `COSINE_SIMILARITY` succeeded.
- AI Core authentication succeeded in resource group `team-02`.
- A running Orchestration deployment was discovered.
- Five explicitly synthetic policy chunks were embedded with
  `text-embedding-3-small` (1,536 dimensions).
- The vectors and metadata were written to HANA.
- HANA performed exact, permission-filtered cosine retrieval.
- Orchestration V2 generated through `gpt-4o-mini`; the provider returned
  `gpt-4o-mini-2024-07-18`.
- The response passed source-ID/fact-key selection and action checks; all model
  prose was discarded and re-rendered deterministically from cited values.
- A redacted audit event was appended to HANA through an insert-only writer.

## Boundary

SAP AI Launchpad is the management and experimentation UI. SAP AI Core is the
runtime that provides the API endpoint. Launchpad alone is not an inference
runtime. The Team 02 credentials include AI Core access, so no additional
account input is currently required.

The current subject is an **alert**, not a case. Most unresolved alerts in the
source are not linked to a case, so calling every queue item a case would be
incorrect.

The organizer-provided Team 02 dataset is supported for this MVP as
`ORGANIZER_PROVIDED_CHALLENGE_DATA`. That mode means exactly what it says: the
records were supplied for the challenge and retrieved from the supplied SAP
HANA tenant. It does **not** claim that the records are independently verified
real-world banking activity.

The system:

1. reads one whitelisted alert from the existing HANA-derived queue snapshot;
2. embeds the question through Orchestration V2;
3. filters the HANA chunk candidate set by corpus, region, access scope,
   effective dates, model, version, and vector dimension;
4. performs exact cosine top-k retrieval;
5. sends a compact evidence bundle, not raw tables, to the model;
6. validates the model's source-ID/fact-key selections, discards its prose, and
   deterministically renders only the cited source values;
7. rejects unsafe or invalid output and returns a byte-stable deterministic
   explanation;
8. optionally appends a redacted audit event containing hashes and provenance,
   not the raw prompt or response.

## Investigation source modes

The normal CLI and web API accept:

- the explicitly governed real-data modes listed in `REAL_DATA_SOURCES.md`; or
- `ORGANIZER_PROVIDED_CHALLENGE_DATA` with a complete, non-secret HANA SQL
  derivation receipt.

Synthetic demo data, fictional data, `TEST_FIXTURE`, and `UNCLASSIFIED` remain
blocked. The local-only `--allow-non-real-test-data` switch exists for unit
tests and cannot be combined with live web mode.

A challenge snapshot must contain:

```json
{
  "snapshot_version": "1.0",
  "generated_at": "2026-07-31T00:00:00+00:00",
  "data_mode": "ORGANIZER_PROVIDED_CHALLENGE_DATA",
  "source": {
    "system": "SAP HANA Cloud",
    "schema": "TEAM_02",
    "mode": "read_only_snapshot",
    "credential_origin": "ORGANIZER_PROVIDED",
    "extraction_method": "HANA_SQL",
    "query_id": "02_open_exposure_queue.sql",
    "query_sha256": "<64 lowercase or uppercase hex characters>"
  }
}
```

`query_sha256` is the SHA-256 of the exact version-controlled SQL text used for
the extraction. `generated_at` must be timezone-aware. Neither field is a
credential. Credentials and authorization headers must never be written into
the snapshot. List, detail, explanation, audit, and decision operations all
fail with HTTP 412 when this receipt is absent or invalid.

API responses expose both a machine-readable classification and the label
`Organizer-provided challenge data (not independently verified as real-world
activity)` so a UI cannot silently relabel challenge data as real data.

## Layout

- `src/trustsphere_rag/evidence.py` — compact source-linked evidence bundle.
- `src/trustsphere_rag/hana.py` — vector store, exact retrieval, and insert-only audit sink.
- `src/trustsphere_rag/sap_ai.py` — SAP Orchestration V2 adapter.
- `src/trustsphere_rag/validation.py` — executable citation/safety contract.
- `src/trustsphere_rag/fallback.py` — deterministic cited explanation.
- `src/trustsphere_rag/cli.py` — capability, bootstrap, index, and explain flows.
- `src/trustsphere_rag/web.py` — offline-snapshot/live-HANA FastAPI API.
- `src/trustsphere_rag/live_hana.py` — fail-closed startup SQL refresh.
- `src/trustsphere_rag/sql/open_exposure_queue.sql` — packaged read-only queue
  query; names, outcomes, SAR flags, and legacy scores are excluded.
- `database/001_rag_schema.sql` — reviewable HANA schema reference.
- `sample-data/approved-demo-corpus.jsonl` — five synthetic demo-only chunks.
- `tests/test_framework.py` — evidence, retrieval, and failure-mode tests.
- `tests/test_web.py` — API, concurrency, cache, limiter, and decision tests.
- `verification/live-smoke-2026-07-31.json` — sanitized live-run provenance.

## Environment

Never copy service credentials into source files. Use an ignored local
environment file or service binding.

```text
HANA_HOST=...
HANA_PORT=443
HANA_USER=...
HANA_PASSWORD=...
HANA_SOURCE_SCHEMA=TEAM_02
HANA_APP_SCHEMA=TEAM_02_USER
HANA_ENCRYPT=true
HANA_SSL_VALIDATE_CERTIFICATE=true

AICORE_CLIENT_ID=...
AICORE_CLIENT_SECRET=...
AICORE_AUTH_URL=https://.../oauth/token
AICORE_API_URL=https://...
AICORE_RESOURCE_GROUP=team-02

RAG_AUDIT_SALT=...
```

For compatibility, `HANA_SCHEMA` is accepted as the source schema and
`HANA_USER` as the application schema. Team 02 can read `TEAM_02` but cannot
create there, so RAG-owned tables live in `TEAM_02_USER`.

Credential files are rejected unless their filesystem mode is `0600`.

## Run

From this directory:

```bash
../.venv-hana/bin/pip install -r requirements.txt
PYTHONPATH=src ../.venv-hana/bin/python -m unittest discover -s tests -v
```

After the HANA snapshot exporter has connected with the organizer credentials,
run the offline evidence path without an override:

```bash
PYTHONPATH=src python3 -m trustsphere_rag.cli offline \
  --snapshot ../trustsphere-pivot/run-output/triage_snapshot.json \
  --alert-id 16538 \
  --question "Why is this alert first in the queue?"
```

This accepts the organizer challenge mode only when the HANA SQL derivation
receipt above is complete. `--allow-non-real-test-data` is an explicit
local-test override; it is not available through the web API and cannot be
combined with live mode.

Use the SAP-enabled environment for live work:

```bash
PYTHONPATH=src ../.venv-hana/bin/python -m trustsphere_rag.cli check \
  --env-file /path/to/team_02.env
```

Create the isolated application tables:

```bash
PYTHONPATH=src ../.venv-hana/bin/python -m trustsphere_rag.cli bootstrap \
  --env-file /path/to/team_02.env
```

The supplied transaction, alert, company, and country facts are structured HANA
evidence and do not need to be converted into vector chunks. For a
mechanics-only smoke test, the explicitly synthetic corpus can still be
indexed:

```bash
PYTHONPATH=src ../.venv-hana/bin/python -m trustsphere_rag.cli index \
  --env-file /path/to/team_02.env \
  --corpus sample-data/approved-demo-corpus.jsonl \
  --embedding-model text-embedding-3-small \
  --embedding-version latest
```

Those rows remain marked `SYNTHETIC=true`. Every live HANA similarity query has
a mandatory `"SYNTHETIC" = FALSE` predicate, and the Python boundary also
rejects any synthetic chunk returned despite that predicate. Therefore the
demo corpus cannot enter a real-data or organizer-challenge explanation.

Run the end-to-end alert explainer:

```bash
PYTHONPATH=src ../.venv-hana/bin/python -m trustsphere_rag.cli explain \
  --env-file /path/to/team_02.env \
  --snapshot ../trustsphere-pivot/run-output/triage_snapshot.json \
  --alert-id 16538 \
  --question "Why is this alert first, and what should I verify next?" \
  --corpus-id trustsphere-investigation-v1 \
  --embedding-model text-embedding-3-small \
  --embedding-version latest \
  --chat-model gpt-4o-mini \
  --chat-version latest \
  --min-similarity 0.25 \
  --principal demo-analyst \
  --write-audit
```

For normal operation, place `RAG_AUDIT_SALT` in the private environment file.
The `--audit-salt` option exists only for synthetic smoke tests.

## Investigator web API

The API defaults to the saved queue snapshot and deterministic explanation. It
does not contact HANA or AI Core unless live mode is explicitly enabled.

Start the offline server:

```bash
PYTHONPATH=src ../.venv-hana/bin/python -m uvicorn \
  trustsphere_rag.web:app \
  --host 127.0.0.1 \
  --port 8000 \
  --workers 1
```

In offline mode, the default snapshot is
`../trustsphere-pivot/run-output/triage_snapshot.json`. Override it with
`TRUSTSPHERE_RAG_SNAPSHOT` when necessary. Live mode ignores this file.

Endpoints:

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/healthz` | Liveness and explicit offline/live mode |
| `GET` | `/api/v1/alerts` | Current in-memory rows, stable rank pagination |
| `GET` | `/api/v1/alerts/{id}` | Sanitized, source-linked alert evidence |
| `POST` | `/api/v1/alerts/{id}/explanations` | Fixed-intent explanation |
| `GET` | `/api/v1/alerts/{id}/audit` | Sanitized generation receipts |
| `POST` | `/api/v1/alerts/{id}/decisions` | Append a durable HANA decision |
| `GET` | `/api/v1/alerts/{id}/decisions` | Read durable HANA decisions |

Explanation requests accept exactly one of these intents:

```json
{"intent": "WHY_PRIORITISED"}
```

The other supported values are `WHAT_TO_VERIFY` and `MISSING_INFORMATION`.
Arbitrary prompts, model selection, region, access scope, and principal identity
are not accepted from the browser.

The API enforces a shared limit of 80 requests per rolling minute. Explanation
work is limited to two simultaneous blocking SAP jobs and eight admitted jobs
including waiters. Identical requests use a bounded, principal/access/model-
scoped single-flight cache. Every delivery, including a cache hit, receives a
new audit receipt.

This limiter and cache are process-local. Run exactly one Uvicorn worker for the
MVP. Multiple workers or replicas require a coordinated limiter and cache; the
current service must not be presented as deployment-wide rate limiting in that
configuration.

Development CORS permits only `localhost` and `127.0.0.1` on ports 3000, 4173,
and 5173.

### Live web mode

First rerun bootstrap so existing audit tables gain the web provenance columns
and the workbench decision table is created:

```bash
PYTHONPATH=src ../.venv-hana/bin/python -m trustsphere_rag.cli bootstrap \
  --env-file /path/to/team_02.env
```

The private environment file must be mode `0600` and include
`RAG_AUDIT_SALT`. Then start the same single-worker server with live mode
explicitly enabled:

```bash
TRUSTSPHERE_RAG_ENV_FILE=/path/to/team_02.env \
PYTHONPATH=src ../.venv-hana/bin/python -m uvicorn \
  trustsphere_rag.web:app \
  --host 127.0.0.1 \
  --port 8000 \
  --workers 1
```

Before the server accepts requests, it connects to HANA with those credentials,
executes the packaged read-only open-exposure SQL, validates every returned
row, computes the SHA-256 of the exact rendered SQL, validates the organizer
challenge provenance contract, and builds the in-memory repository from those
rows. If connection, SQL, row validation, or provenance fails, startup fails.
There is no fallback to `TRUSTSPHERE_RAG_SNAPSHOT` in live mode.

For Cloud Foundry/process-environment deployment, set:

```text
TRUSTSPHERE_RAG_LIVE_FROM_ENV=true
```

and provide the same `HANA_*`, `AICORE_*`, and `RAG_AUDIT_SALT` values through
the process environment, `VCAP_SERVICES`, or `SERVICE_BINDING_ROOT`. Explicit
environment variables take precedence over binding-derived values. Do not set
`TRUSTSPHERE_RAG_ENV_FILE` at the same time. The application reads binding
secrets in memory, never writes them into the HANA-derived payload, and exposes
neither credentials, endpoint/user identifiers, nor company names through the
API or model evidence.

Live explanation delivery fails closed if its HANA audit insert fails. Expected
vector failure or an empty approved corpus degrades to the structured HANA
evidence refreshed at startup, while AI timeout or invalid output returns the
validated deterministic explanation.

### Workbench decisions

Only these non-consequential workflow actions exist in v1:

- `REQUEST_INFORMATION`
- `ESCALATE_REVIEW`
- `MONITOR`

A decision requires a normalized rationale of at least 20 characters,
`evidence_acknowledged: true`, and one or more evidence IDs returned by the
alert-detail endpoint. HANA stores the snapshot version/time, routing policy,
pseudonymous principal, access scope, citations, action, rationale, and UTC
receipt time. There are no update or delete API methods.

Offline decision reads and writes return `503 live_persistence_required`; the
server never claims that an in-memory decision was persisted. Database-level
immutability still requires a separate HANA service identity without `UPDATE`,
`DELETE`, or DDL privileges.

## What is deliberately not claimed

- Exposure routing is not predicted financial-crime probability.
- The five demo chunks are not approved bank policy or historical case notes.
- Organizer-provided challenge data is not labelled or claimed as independently
  verified real-world banking activity.
- Model prose is never displayed as factual output. The application
  deterministically renders cited fact keys and values; golden-case review is
  still required to judge whether the model selected the right facts.
- `latest` is convenient for this tenant smoke test, but a production pilot
  should pin approved model/deployment versions and re-embed on version change.
- Live HANA data is refreshed at process startup, not continuously while the
  process is running.
- Structured alert authorization is a demo access scope, not production IAM.
- The audit writer is application append-only, but database immutability still
  requires a restricted service account that lacks `UPDATE` and `DELETE`.
- Prompt `aml-explainer-v1.0` is versioned in code; it has not yet been promoted
  to the Launchpad Prompt Registry.
- The `0.25` cosine threshold is a demo abstention threshold, not a validated
  relevance cutoff. Retrieval uses the snapshot timestamp as the policy
  effective-time boundary.
- The audit row records retrieved chunk IDs but not the complete retrieval
  trace or similarity threshold; expand it before a controlled pilot.
- Alert list and detail are bounded by the rows returned by the packaged startup
  query; arbitrary per-request SQL is deliberately not exposed.
- The shared API limiter, TTL cache, and single-flight registry are valid only
  for the required one-worker MVP.
- Offline generation audit is explicitly labelled `MEMORY_DEMO` and is lost on
  process restart. Durable generation audit and every decision require live
  HANA mode.
- The API uses a fixed demo principal and metadata-based access scope. Real
  investigator authentication and regional authorization remain required
  before non-synthetic use.
- No efficacy, review-time, cost, or unsupported-claim-rate improvement has
  been established by this technical smoke test.

## Inputs needed next

No extra narrative corpus is required for the structured challenge-dataset MVP.
Before enabling narrative vector retrieval, the team must provide or approve:

1. A governed, non-synthetic policy or investigation-note corpus that is safe
   to send to the approved model. Until then, live explanations use only the
   structured HANA-derived evidence.
2. The approved chat and embedding model/deployment versions and spend limit.
3. The analyst region/access-scope rules for the pilot.
