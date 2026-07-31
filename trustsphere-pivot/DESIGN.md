# TrustSphere Pivot Design

## Decision

TrustSphere will not attempt to rescue the current risk scores with new
weights. The first production-shaped capability is an **exposure-prioritised
investigator queue**, backed by explicit data-quality gates and measured
workflow events.

## First vertical slice

```text
SAP HANA unresolved alerts
        |
        +--> data-quality gates
        |      label conflicts
        |      timing defects
        |      duplicate links
        |
        +--> exposure enrichment
        |      sanctions/FATF exposure
        |      entity/KYC context
        |      monetary percentile
        |      SLA urgency
        |
        +--> deterministic queue
        |      no probability
        |      no legacy score
        |      cited reason codes
        |
        +--> consolidation suggestions
        |      shared resolved entities only
        |      human confirms any merge
        |
        +--> analyst workflow events
               active touch time
               invalid sessions quarantined
```

## Invariants

1. **No outcome leakage:** unresolved-queue SQL must not read
   `RESOLUTION_CODE`, case outcomes, SAR results, or post-alert events to rank an
   alert.
2. **No legacy-score dependency:** the queue must not join
   `TRANSACTION_RISK_SCORES`.
3. **One alert, one row:** duplicate case links cannot multiply queue records.
4. **Point-in-time modelling:** any future PAL/APL feature must use data strictly
   before the alert transaction's initiation time.
5. **No auto-merge:** shared-entity results are consolidation suggestions, not
   automatic case decisions.
6. **No unmeasured savings claim:** efficiency is reported only after valid
   workflow start/stop events exist.
7. **Human accountability:** the system orders and explains; the investigator
   decides and the audit trail records the decision.
8. **Truthful source provenance:** every exported MVP snapshot is produced by
   authenticated, read-only SQL against the organizer-provided HANA schema,
   retains the `ORGANIZER_PROVIDED_CHALLENGE_DATA` classification, and records
   a deterministic query hash without embedding credentials.

## Queue policy `exposure-routing-v1`

The ordering is lexicographic rather than a weighted probability:

| Order | Dimension | Values |
|---|---|---|
| 1 | Regulatory exposure | `CRITICAL`, `HIGH`, `STANDARD` |
| 2 | Workflow urgency | `BREACHED`, `DUE_SOON`, `ACTIVE` |
| 3 | Monetary exposure | current unresolved-population percentile and amount |
| 4 | Consolidation | number of other alerts sharing a resolved entity |
| 5 | Tie-break | oldest alert, then stable alert ID |

`CRITICAL` means a sanctions hit/list or a black-list/non-compliant
jurisdiction. `HIGH` means grey-list/high-risk geography, PEP/adverse-media
context, or high KYC risk. The factors are shown separately so an investigator
can see exactly why the item was ordered.

## Case consolidation

Version 1 uses exact company identifiers only. An alert receives a suggestion
when another unresolved alert shares its originator or beneficiary company.
This is deliberately conservative:

- it never uses fuzzy name matching;
- it never changes a case automatically;
- it preserves every source alert and link;
- a human confirms whether the alerts belong in one investigation.

HANA Knowledge Graph can later extend this to multi-hop rings and paths to
known material-positive entities.

## Feature-recovery experiment

The modelling view is separate from the operating queue. It uses:

- 30-day and 90-day originator velocity/value;
- amount deviation from the originator's prior history;
- round-number, just-under-threshold, and off-hours flags;
- beneficiary degree and new-counterparty context computed only from prior
  transactions;
- static KYC/PEP/sanctions context.

Conflicted labels, unresolved labels, duplicate-case ambiguity, and
post-alert information are excluded. PAL/APL evaluation must use cross-validation
and report AUC, recall at the agreed material-positive guardrail, and calibration.

## Measurement contract

Each analyst work session has an explicit `START` and `STOP`, `PAUSE`,
`DECISION`, or `CLOSE` event. Active touch time is the sum of valid paired
session intervals. Missing, reversed, duplicate, or implausibly long sessions
are flagged and excluded from headline measurements.

The pilot can claim improvement only after comparing like-for-like cases on:

- median and 90th-percentile active touch minutes;
- queue wait time separately from touch time;
- material-positive recall guardrail;
- cases consolidated per investigation;
- data-quality exception rate.
