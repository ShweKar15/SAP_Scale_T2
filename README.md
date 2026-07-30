# TrustSphere Risk Intelligence Console — build guide

Everything here is wired to your **real 200-row scored dataset** (the CSV you
uploaded), your **real factor weights** (Amount Anomaly 25%, Geographic Risk 20%,
Counterparty Risk 20%, Velocity/Frequency 15%, Channel/Product Risk 10%,
Regulatory Exposure 10%), and is built to run against **real SAP HANA Cloud**
through a **real CAP OData v4 service**, rendered with **real SAPUI5 `sap.m`
controls**.

## What's in this folder

```
trustsphere-risk/
  package.json          CAP project config (sqlite for local dev, hana-cloud for prod)
  db/schema.cds          Data model — matches your CSV columns exactly
  db/data/...csv          Your real 200 rows, seeded for local + HANA deploy
  srv/risk-service.cds    OData service (path: /risk) exposing Transactions
  srv/risk-service.js     Server-side hook: stamps decidedAt on status change
  app/risk-console/webapp/
    manifest.json          App descriptor — declares the OData v4 model
    Component.js
    index.html
    view/App.view.xml       UI — top bar, KPI strip, queue, detail, Joule panel
    controller/App.controller.js   Loads data, parses factors, handles actions
    css/style.css           Your navy/teal branding applied to real sap.m controls
```

## Step 1 — Get this into BAS (10 min)

Easiest path: zip is provided — in your BAS workspace, open a terminal and:

```bash
# from your BAS terminal, after uploading/extracting the zip into your workspace
cd trustsphere-risk
npm install
```

If `npm install` complains about missing `@sap/cds-dk` globally, run:
```bash
npm install -g @sap/cds-dk
```

## Step 2 — Run it locally first, against seeded data (10 min)

Before touching real HANA, prove the app works end-to-end against the local
sqlite copy of your same data:

```bash
cds watch
```

This should print a service URL. Open (in BAS, use "Open in New Tab" on the
forwarded port):

- `http://localhost:4004/risk/Transactions` → should return your 200 rows as JSON
- `http://localhost:4004/risk-console/webapp/index.html` → should show the dashboard

**If the UI loads but shows no data**: open browser dev tools → Network tab →
check the request to `/risk/Transactions?$top=300` — if it's 404, your CAP
service path doesn't match; check `srv/risk-service.cds` still says
`@(path: '/risk')`.

## Step 3 — Point it at your real HANA Cloud instance (20–30 min)

This is the step that makes it a genuine SAP integration instead of a local
demo. In BAS:

1. In the BAS side panel, find **SAP HANA Projects** (or use `cds bind`) and
   bind your workspace to your existing HANA Cloud service instance.
2. Deploy the schema + your real seeded data to it:

```bash
cds deploy --to hana-cloud
```

This creates the `Transactions` table in your real HANA Cloud instance and
loads your 200 rows into it — for real. From this point on, every read the
UI does, and every Escalate/Review/Clear write, goes to your actual database.

3. Run again with the production profile so it uses HANA instead of sqlite:

```bash
cds watch --profile production
```

**If you'd rather point this at a table that *already exists* in HANA** (e.g.
your team already has a table with a different name from your DB Studio
work), tell me the exact table/column names and I'll adjust `db/schema.cds`
to use `@cds.persistence.exists` + `@cds.persistence.name` annotations
instead of letting CAP create its own table. Given the time you have left,
letting CAP deploy its own table (Step 3 above) is the safer path — it still
lives in your real HANA Cloud instance, it's just CAP-managed rather than
hand-built.

## Step 4 — Sanity-check the demo flow

1. Load the app → KPI strip should show real counts (out of your 200 rows,
   currently 1 High / 64 Medium / 135 Low from your data — this is a good
   talking point: it *is* the "false positive" story from the case).
2. Click an alert in the queue → detail panel should show the factor
   breakdown as progress bars, and a grounded narrative in the Joule panel.
3. Click **Escalate** → toast confirms, audit strip appears with a real
   timestamp, and if you refresh the page the status persists (proof it's
   actually written to the database, not just held in browser memory).

## Step 5 (optional, only if you have time) — Real AI Launchpad call

Right now the Joule panel's narrative is built **programmatically** from your
real factor data (no LLM call) — this is already fully explainable and
defensible in Q&A ("every number is read straight from the scored record").
That's a legitimate design choice, not a shortcut: it's the same "no
autonomous decision, lighter governance" argument that keeps you out of the
Model Risk Management validation queue.

If you want to layer in a real Claude/GPT call from your AI Launchpad Model
Library for a more natural writing style on top of the same grounded facts,
say so and I'll write the `srv/risk-service.js` addition — it's a
server-side call (never client-side, never autonomous, always summarizing
data that's already computed) using the model deployment you have configured
in the Generative AI Hub. Given your deadline, I'd only do this after Steps
1–4 are working end-to-end.

## What to say in the pitch about this prototype

- **Triage engine**: rule-based, weighted, deterministic — the scoring
  already lives in HANA, not invented in the demo. This is why it doesn't
  need Model Risk Management validation (per the CRO's stated hard
  constraint) and can ship inside the 18-month window immediately.
- **SAP integration**: HANA Cloud (real data) + CAP (OData v4 service) +
  SAPUI5/Fiori (real `sap.m` controls) — three SAP technologies, not one.
- **Explainability**: every score decomposes into named, weighted factors
  with the exact contribution shown — satisfies the CRO's non-negotiable
  "a human investigator can understand why."
- **Human accountability**: the AI panel never blocks or clears anything —
  it explains; a person clicks Escalate/Review/Clear, and that decision is
  what gets written to the audit trail.
