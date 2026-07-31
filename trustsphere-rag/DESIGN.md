# TrustSphere RAG Design Contract

## Decision

Build an application-managed RAG pipeline first:

```text
HANA exposure queue snapshot
        |
        v
whitelisted alert evidence --------+
                                    |
question -> AI Core embedding       |
        -> HANA filtered vector top-k
        -> approved chunks ---------+
                                    |
                                    v
                         compact evidence bundle
                                    |
                                    v
                      AI Core Orchestration V2
                                    |
                                    v
                   selection validation + deterministic rendering
                         /                 \
                     pass                 reject/outage
                       |                       |
                 cited AI answer      deterministic fallback
                         \                 /
                    redacted insert-only HANA audit
```

AI Launchpad governs the connected AI Core runtime, model deployments, prompts,
and observability. The application owns authorization, HANA retrieval, evidence
formatting, output validation, fallback, and audit correlation.

## Invariants

1. **No outcome leakage:** `resolution_code`, case outcomes, SAR flags, legacy
   score components, and claimed risk probability are rejected from evidence.
2. **No invented score:** the explainer states the current exposure bands and
   deterministic reasons; it never invents a 0–100 score.
3. **Every factual selection is resolvable:**

   ```text
   statement.source_ids is non-empty
   statement.source_ids subset-of bundle.source_ids
   statement.fact_keys subset-of union(cited_source.fact_keys)
   ```

   Model-written prose is discarded. Display text is rendered from the cited
   values by application code.
4. **Retrieval authorization comes before ranking:** corpus, region, access
   scope, effective-date, model, version, and vector-dimension filters are in
   the HANA `WHERE` clause before cosine ordering and top-k.
5. **Exact first:** the tiny MVP corpus uses `NO_VECTOR_INDEX`; HNSW remains
   optional because approximate retrieval can change the neighbor set. A
   configurable minimum similarity provides an abstention path.
6. **Stable fallback:** model outage, malformed JSON, unsupported citations, or
   prohibited actions discard the complete model output and return the
   deterministic explanation. Valid selections are also deterministically
   rendered; model prose is never displayed.
7. **No false provenance:** deterministic fallback has no model/version/request
   metadata.
8. **Minimized audit:** store request correlation, pseudonymous principal,
   access/bundle/response hashes, evidence and chunk IDs, model provenance, and
   validation state. Do not store credentials, raw authorization headers, or
   raw prompts.
9. **Human accountability:** the output always ends with
   `Human investigator decision required.`
10. **Truthful source classification:** organizer-provided challenge records are
    labelled `ORGANIZER_PROVIDED_CHALLENGE_DATA`, never real data. They are
    usable only with a receipt naming the HANA schema, organizer credential
    origin, read-only HANA SQL extraction, query ID, and query SHA-256.
11. **No synthetic retrieval into investigation evidence:** accepted real and
    organizer-challenge bundles reject synthetic retrieved chunks. HANA applies
    `SYNTHETIC = FALSE` before vector ranking and the application checks the
    returned metadata again.

## Retrieval equation

For a query embedding \(q\) and chunk embedding \(d\):

```text
cosine_similarity(q, d) = (q dot d) / (norm(q) * norm(d))
```

HANA orders permitted, effective chunks by descending similarity. Effective
dates are evaluated at the evidence snapshot's `as_of` timestamp rather than
wall-clock time. The document
and query embeddings must come from the same declared embedding model/version
and have equal dimensions.

## Failure behavior

| Failure | Result |
|---|---|
| AI Core unavailable or times out | Deterministic cited fallback |
| Model returns non-JSON | Reject whole response; fallback |
| Unknown source ID | Reject whole response; fallback |
| Fact key not supported by cited source | Reject whole response; fallback |
| Autonomous SAR/payment/account/case action | Reject whole response; fallback |
| HANA vector retrieval unavailable | Structured-evidence-only generation, clearly warned |
| Structured alert missing or ambiguous | Fail closed; do not substitute another alert |

## Current limitations

- Snapshot-based structured evidence is suitable for one golden alert but not a
  production API.
- The vector permission model is metadata-based and needs real IAM/region
  mapping before use with non-synthetic data.
- The synthetic corpus demonstrates the mechanics, not bank policy approval.
- Golden-case review is still necessary to judge whether the model selected the
  relevant facts and checks for each approved question.
- The current database user can update/delete its own audit table. Production
  immutability requires a separate writer identity with insert-only privileges.
- Prompt promotion into the Launchpad Prompt Registry is not part of this slice.
