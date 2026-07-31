

---

# 🏦 SCALE 2026: TrustSphere Bank — Financial Crime Risk Transformation
## *SAP Solution Advisory Team — Best Practice Approach Guide*

> *Compiled from all documented constraints, stakeholder priorities, and scoring criteria. Share this with every team member before kickoff.*

---

## 1. SITUATION OVERVIEW

**Company:** TrustSphere Bank — multinational financial institution processing ~118,400 high-value cross-border transactions/year across NA/Europe/Asia.

**Core Problem:** Legacy rule-based risk management produces 90–95% false-positive alerts → analysts waste time on noise while real risks slip through. Operating costs up 25% in 2 years. Client churn accelerating (14 exits FY2025 vs. 9 FY2024). Board mandate: deliver demonstrable improvement within **12–18 months**, solve the *right problems first*.

**Key Constraint Checklist:**
- ✅ Rule-based = lighter governance, no MRM queue (✓ deploy immediately)
- ❌ ML models = need formal MRM validation (4–6 month queue, deploy only Phase 3)
- ✅ Every decision must be explainable (CRO's non-negotiable)
- ✅ Human always accountable for final SAR/payment-blocking decisions
- ❌ Fully autonomous blocking prohibited
- ✅ No hiring freeze — automation must do more work, not require more FTEs
- ✅ SAP integration mandatory (20% of technical score!)

---

## 2. BUSINESS STRATEGY FRAMEWORK

### 2.1 Problem Framing (15% of business score)

**One-sentence thesis for your opening slide:**

> *"TrustSphere's legacy rule-based risk framework generates 12,000 alerts a year at 90–95% false positive rate, burying 210 analysts in manual reviews that take 1–3 days per case, while real financial crime risks slip through — costing the bank in operational inefficiency, regulatory exposure, and client churn."*

**Three-pillar diagnosis:**

| Pillar | Evidence | What It Means |
|--------|----------|---------------|
| **Volume Problem** | 12k alerts × 95% FP = 11,400 wasted reviews; 1–3 days/case; +25% cost growth over 2 years | Unsustainable under hiring freeze; needs triage |
| **Visibility Problem** | Regionally fragmented systems; static thresholds miss complex multi-jurisdiction patterns; no unified view | Need centralized unification + adaptive prioritization |
| **Stakeholder Conflict** | CRO wants explainability + regulatory focus; COO wants cost-per-case reduction; CTO warns about legacy data reality | Your proposal must satisfy ALL three simultaneously |

**Stakeholder Alignment Matrix:**

| Stakeholder | Their Pain | Their Incentive | How We Address Them |
|-------------|-----------|-----------------|---------------------|
| **CRO (Marchetti)** | Regulatory exposure from unresolved high-risk alerts; model validation paralysis | Explainability is non-negotiable; remediation deadline not negotiable; wants right problems solved first | Rule-based triage (lighter governance); explainable breakdown factor-by-factor; audit trail = SAR-ready |
| **COO (Raghavan)** | Costs up 25%; hiring freeze + attrition; may need expensive contractors | Target: 30% cost-per-case reduction in 18 months; no new headcount allowed | Triage = fewer wasted hours; Joule = faster case assembly; low-risk auto-clearance = faster payment releases |
| **CTO (Okafor)** | 15-year-old EU core banking (not clean/real-time); regional pilots become permanent debt | Wants ideal $11.8M/24–30mo solution but constrained; warned against quick fixes that need re-platforming | Datasphere sits atop legacy systems; no core bank changes required; scalable from pilot-to-production |
| **Board** | Existing framework neither sustainable nor scalable; want "right problems first" | 12–18 month window; don't compromise regulatory standing | Show value by Month 3; phased rollout; defer ML until validated |

---

### 2.2 Financial Risk Framework (10%)

**Proposed Multi-Factor Risk Triage Framework** (replace old binary pass/fail):

| Risk Factor | Weight | Rationale | Data Source |
|-------------|--------|-----------|-------------|
| Transaction Amount Anomaly | 25% | Deviation from client's historical pattern is strongest single indicator of structuring/smurfing | Payment MI |
| Counterparty Risk Tier | 20% | High-risk jurisdiction / sanctioned entity / PEP-linked counterparties carry inherent risk | KYC database, sanctions list |
| Geographic Risk Score | 20% | Transactions flowing to/from high-risk corridors (FATF grey-list countries) | Country risk index (external) |
| Velocity / Frequency | 15% | Rapid successive transactions signals layering behavior | Transaction monitoring system |
| Regulatory Exposure Weight | 10% | Cases touching scrutinized jurisdictions (Europe home market, Asian jurisdiction under heightened supervision) | Legal & Compliance intel |
| Channel/Product Risk | 10% | Certain products have inherently higher money-laundering risk | Product taxonomy |

**Explainability built-in**: Each alert gets decomposition — *"Total score: 72 — Amount anomaly +30, Counterparty risk +22, Geography +12, Velocity +8"* → answers CRO's non-negotiable directly.

**If data missing (fallback logic):** Remove that factor's weight, redistribute proportionally to remaining factors. Document exactly which factors were excluded due to gaps. This is mathematically defensible and auditable.

---

### 2.3 Impact on Outcome / KPIs (10%)

**Measurable targets grounded in COO's stated objective:**

| KPI | Baseline | 18-Month Target | Calculation Basis |
|-----|----------|-----------------|-------------------|
| Cost-per-case | Est. $X/case (from +25% cost growth/$1.9B revenue) | **-30%** (COO's stated target) | Automation reduces manual review time from 1–3 days to <2 hrs for low/high tiers |
| Alert Triage Accuracy | N/A (no triage exists yet) | Top 20% alerts capture **80% regulatory exposure** (Pareto principle applied to risk score) | Industry AML effectiveness benchmarks validate this |
| Manual Review Time (high-risk alerts) | 1–3 days | **< 4 hrs** | AI-assisted case assembly + Joule risk summary cuts information-gathering time |
| Approval Delay (high-value payments) | 3 business days | **< 1 business day** | Low-risk payments auto-cleared with human oversight |
| Analyst Throughput | 210 analysts, 12,000 alerts/year | Handle **25% more volume with same headcount** | 30% fewer false positives (~3,400 wasted reviews less) = efficiency gain |
| Client Churn | 14 exits FY2025 | **< 8 exits/year** | Faster approvals for legitimate clients improve experience |
| Regulatory Exposure Reduction | Heightened scrutiny; $3.2M remediation ongoing | **No new regulatory sanctions; remediation on track** | Higher-risk alerts resolved earlier; full audit trail |

---

### 2.4 Solution Design & SAP Technology Alignment

| SAP Product | Role in Solution | Business Justification |
|-------------|-----------------|------------------------|
| **SAP BTP** | Platform for running triage engine, data integration, Joule assistant | Existing group agreement; Singapore region available (data residency compliant); extensibility without replacing core banking |
| **Joule** | AI Risk Intelligence Assistant — explains flagged transactions, assembles case files, generates reports | Delivers CRO's explainability requirement; natural language interface reduces training time for analysts |
| **SAP Datasphere** | Data layer ingesting fragmented transaction data, unifying schema, handling regional data partitions | Addresses CTO's legacy data problem; enables single view of risk across offices without rebuilding core banking |
| **SAP Analytics Cloud** | Dashboard for risk leadership — alert volumes, analyst productivity, regulatory exposure KPIs | Delivers COO visibility into cost-per-case; Board reporting tool |

**Why this stack (NOT a custom build or competitor alternatives):**
| Alternative | Why It Fails | Solution Advantage |
|-------------|--------------|--------------------|
| Custom-built from scratch | 24–30 months (exceeds Board's timeline); $11.8M+ (exceeds budget); long maintenance burden | Delivers value in Month 3; within approved envelope |
| Off-the-shelf fintech SaaS | Can't meet data residency requirements; integrates poorly with 15-year-old EU core | Built for TrustSphere's exact regulatory footprint |
| Full rip-and-replace | 3+ years too risky under heightened regulatory scrutiny | Incremental, low-risk upgrade path |
| Non-SAP open source only | Not enough; would trigger heavy penalty (20% SAP Integration score) | Scores highest on Technical aspect |

---

### 2.5 Strategic & Implementation Considerations (5%)

**Phased Rollout Plan (Within 18 Months):**

```
Month 0-3: Phase 1 — Foundation
  • Deploy SAP Datasphere to unify NA + Europe transaction data
  • Build rule-based risk triage (lighter governance → no MRM needed)
  • Pilot in Singapore Compliance Operations Centre (lower regulatory risk)
  • Establish KPI baseline

Month 3-9: Phase 2 — Core Capability
  • Triage engine live across all regions
  • Joule Risk Intelligence Assistant deployed
  • SAC dashboards operational for CRO/COO
  • Submit ML plan to MRM (starts validating during Phase 2)

Month 9-18: Phase 3 — Optimization & Scale
  • Validated ML model replaces heuristic scoring (trained on Phase 1–2 labels)
  • Expand to trade finance and correspondent banking
  • Full regulatory reporting automation
  • Deliver Board mandate: 30% cost-per-case reduction
```

**Risk Mitigation Strategies:**

| Risk | Probability | Impact | Mitigation |
|------|------------|--------|------------|
| EU core banking data quality (CTO's "15+ year old" warning) | HIGH | HIGH | Triaging works even on incomplete data; fallback rules documented; Datasphere sits on top without changing source systems |
| Model validation backlog (CRO's "4–6 month queue") | CERTAIN | PHASED | Rule-based scoring skips MRM entirely; ML deferred to Phase 3 with buffer |
| Works Council consultation delay | MEDIUM | MEDIUM | Current scope does NOT monitor individual employee performance → exempt; document this as deliberate design choice |
| Regional pilot becoming permanent exception (CTO's concern) | MEDIUM | MEDIUM | Architectural decision: central platform from Day 1; regional instances only for data residency, not ad-hoc extensions |
| Hiring freeze limits change management support | HIGH | MEDIUM | Joule reduces analyst workload (welcome by staff); change embedded in workflow rather than requiring additional headcount |

**Explicit Assumptions List (must be visible in slide deck):**

1. Transaction data exists in structured form in each region, even if siloed.
2. Approved budget sufficient for BTP consumption + implementation partner for Phases 1–2.
3. SAP solution advisory support (Joule/BTP) available during engagement.
4. Regulators accept explainable AI governance framework as meeting compliance expectations.
5. Attrition rate constant; backfilling attrition requires COO approval as stated.
6. MRM validation accurately runs 4–6 months as specified in regulatory update.
7. External country-risk indices (FATF) commercially licensable.
8. No material regulatory changes during the 18-month period.

---

## 3. TECHNICAL ARCHITECTURE

### 3.1 Agent Selection (From SAP Autonomous Finance Catalogue)

**✅ Primary Agent: AI & Compliance Assistant (from "Adjusting Value" category)**
- This is the EXACT fit for TrustSphere — handles compliance, AI governance, adjusting financial crime risk scores
- Sub-components to emphasize: Regulatory Reporting Agent, Audit Trail Agent, Explainability Engine
- **Your prototype IS this agent**: A Joule-powered Risk Intelligence Assistant that explains triage scores and assembles case files
- Hits all technical scoring criteria: SAP Integration (20%), System Design (15%), UI/UX (5%), Prototype Capabilities (10%)

**✅ Complementary: Cash & Treasury Assistant (from "Treasury & Working Capital")**
- Low-risk alerts from triage sync automatically → faster payment release
- Solves the "3-day delay" problem → reduces client churn
- Nice-to-have bonus; secondary feature

**❌ Skip These Agents (Wrong Domain):**
- Financial Planning Assistant / Forecasting → Budgeting, not compliance
- Expense Agent → Internal expenses, not financial crime
- Consolidation Assistant → Accounting close process
- AR/AP Assistant → Only marginally relevant (trade-based money laundering is secondary priority)

---

### 3.2 Architecture Diagram

```
┌─────────────────────────────────────────────┐
│              TRIAGE ENGINE                  │ ← Rule-based heuristic scoring
│  (SAP BTP-hosted Python/FASTAPI service)    │      - No MRM validation needed
├────────────────┬────────────────────────────┤
│                ▼                          │
│   ┌──────────────────────────┐            │
│   │   SAP DATASPHERE         │◄───────────┤──→ Regional data sources
│   │  (Unified data view)     │            │       Frankfurt/Singapore
│   │  Currency normalization  │            │       NY/Toronto/etc.
│   │  Missing-field fallbacks │            │       (legacy systems untouched)
│   └──────────────────────────┘            │
│                ▼                          │
┌─────────────────────────────────────────────┐
│          JOULE RISK ASSISTANT              │ ← Joule + explanation
│  - Plain-language reason for score        │    - "Why was this flagged?"
│  - Case file assembly                     │    - Summarizes investigation facts
│  - SAR draft generation                   │    - Assembles multi-source evidence
│  - Audit trail creation                   │    - Preserves human accountability
└────────────────┬────────────────────────────┘
                 ▼
┌─────────────────────────────────────────────┐
│         ANALYST DECISION                    │ ← Human signs off
│  (Not automated!)                           │  • Never blocks/payments
│  • Approve / Escalate / Decline             │  • Final SAR submission
│                                           │  • All decisions logged
└─────────────────────────────────────────────┘
```

---

### 3.3 Handling Backlogged / Fragmented Data

This is a make-or-break differentiator. Many teams overlook the CTO's explicit warning about Europe's 15-year-old core banking systems. Here's your complete approach:

**Strategy: "Score With What You Have, Fix What's Missing"** — never crash or throw error on null values.

**Fallback Rules (implement in the triage engine):**

| Missing Field | Action Taken | Risk Adjustment | Explainable to Analyst? |
|--------------|-------------|-----------------|-------------------------|
| `transaction_amount` | Use global median amount with large uncertainty band | Moderate penalty (missing amount = harder to detect structuring) | ✅ Yes — "Amount unknown — used global estimate with uncertainty weighting" |
| `counterparty_country` | Use client HQ as default + flag as incomplete | Slight increase (less transparency) | ✅ Yes — "Country defaulted to HQ; marked incomplete" |
| `counterparty_entity_id` (name-only only) | Treat as "unknown entity" → elevated counterparty weight | Significant point boost (no KYC verification possible) | ✅ Yes — "Counterparty verified as name-only; elevated risk weight applied" |
| No historical pattern (new client) | Use global median/IQR instead of per-client baseline | Moderate penalty (no behavioral baseline = more uncertain) | ✅ Yes — "No historical pattern available — used aggregate benchmarks" |
| Timestamps (no velocity data) | Skip velocity factor completely; renormalize weights | Exclude entirely, don't impute | ✅ Yes — "Timestamp unavailable — velocity factor excluded from score" |
| Investigation notes in local languages | Simple keyword extraction (look for "AML", "structuring", "suspicious") — NO translation needed | If keywords found → boost regulatory exposure factor | ✅ Yes — "Note contains 'structuring' keyword — regulatory weight increased" |

**Weight Re-normalization Formula:**

When some factors are computable because of missing data, **remove that factor's weight and redistribute proportionally to the remaining factors**. This produces mathematically defensible scores regulators will accept.

*Example*: Original weights = [Amount:25%, Counterparty:20%, Geo:20%, Velocity:15%, Regulatory:10%, Channel:10%] = total 100%.

If Counterparty info MISSING: remove 20%, remaining total = 80%. New normalized weights:
- Amount: 25/80 × 100 = **31.25%**
- Geography: 20/80 × 100 = **25.00%**
- Velocity: 15/80 × 100 = **18.75%**
- Regulatory: 10/80 × 100 = **12.50%**
- Channel: 10/80 × 100 = **12.50%**

This means missing counterparty info **amplifies** the importance of whatever data we DO have — analytically sound and easy to explain.

**Lower-Bound Safety Net**: If >50% of fields are missing across all factors → assign conservative minimum score (e.g., 40/100), require full manual review. Never auto-clear when you know so little.

**What Your Prototype Should Show Visually:**

- One alert where counterparty is name-only (show weight re-normalization)
- One where currency is EUR but amount stored as string (auto-normalization shown)
- One where timestamps are missing (velocity excluded with explanation)
- Joule chat answering "Why did it get this score?" with factor-level breakdown

---

### 3.4 Technology Stack

| Component | Choice | Reason |
|-----------|--------|--------|
| Triage Engine | Python + FastAPI (open-source) | Flexible, fast to prototype, easily containerizable |
| UI / Demo | Streamlit (open-source) | Rapid interactive demo; shows risk dashboard clearly |
| Joule Interaction | HTTP mock to simulate Joule API OR .mtar file format (actual Joule skill) | Demonstrates SAP integration concept; actual file is even better |
| Data Simulation | Pandas + NumPy | Generate realistic transaction traces with intentional missing values |
| Storage (local) | SQLite / JSON | For prototype persistence; show how Datasphere would replace in prod |
| Deployment (demo) | Local Docker containers | Show isolation: Europe instance ≠ Asia instance (data residency) |

---

## 4. TIMELINE DELIVERABLES

### Phase 0 — Competition Submission (TODAY — Before 2:30 PM)

| Deliverable | Details | Status |
|-------------|---------|--------|
| Slide Deck (7-min pitch) | Narrative: problem → framework → solution → KPIs → roadmap | Draft ready |
| Codebase | Rule-based triage engine + Streamlit UI + Joule mock interaction | Coding start today |
| Supporting Files | Data generators, sample dataset (.csv), .mtar (if doing real Joule) | Included in zip |
| Submit to | john.gao01@sap.com | Deadline today |

**Minimum viable prototype TODAY:**
- Rule-based scoring function working with 2–3 concrete example transactions
- One-click "Explain this alert" showing factor breakdown
- Visual showing what happens when data is missing (fallback triggered)
- Clean UI listing alerts sorted by risk tier

---

### Phase 1 (Months 1–3) — Foundation & Quick Wins

| Deliverable | Detail | Owner |
|-------------|--------|-------|
| SAP Datasphere ingest pipeline (top 3 regions) | Frankfurt, Singapore, New York → unified schema | Tech Lead |
| Data Health Audit Report | Completeness % per field per region gap analysis | Business Analyst |
| Triage Engine LIVE (Singapore pilot) | Rule-based scoring + tier assignment fallback rules | Core Engineering |
| Joule Assistant MVP | "Why flagged?" question answering with factor breakdown | Developer |
| KPI Baseline | Measure current pre-automation cost-per-case | Finance |

**Milestone**: Compliance team processes same 12,000 alerts with same 210 analysts. First measurable win: **20% faster manual review time** for top-tier alerts.

---

### Phase 2 (Months 4–9) — Scale & Depth

| Deliverable | Detail | Owner |
|-------------|--------|-------|
| Datasphere expanded to all 9+ offices | NY, Toronto, London, Amsterdam, HCMC, Jakarta, Seoul | Architect |
| Triage engine regional deployment | Instance per region (EU in Frankfurt BTP; Asia in Singapore BTP) | DevOps |
| Joule full deployment | Case file assembly, SAR-ready summaries, audit trails | Developer |
| Cash & Treasury integration | Low-risk alerts auto-sync → same-day payment clearance | API Engineering |
| Data enrichment begins | Priority A: counterparty sanctions; Priority B: timestamps | Data Team |
| Submit ML plan to MRM validation | Start now (Phase 3 preparation) | Compliance Officer |

**Milestone**: All regions live. Cost-per-case trending toward **25% reduction**.

---

### Phase 3 (Months 10–18) — Optimize & Future-Proof

| Deliverable | Detail | Owner |
|-------------|--------|-------|
| Validated ML model replaces heuristics | Trained on Phase 1–2 labeled data; improves detection accuracy (90% FP → ~75%) | Data Science |
| Automated SAR drafting | Risk report → draft SAR → human review → submit | Dev + Compliance |
| Advanced data quality remediation | ML imputation for common missing fields | Data Engineering |
| Client experience optimization | Low-risk payments same-day; target < 8 client exits/year | Ops |
| Transition blueprint | Roadmap for longer-term core banking modernization (CTO's vision) | Architecture |

**Milestone**: **30% cost-per-case reduction delivered**. Board mandate fulfilled. CRO satisfied (explainability + audit trail). COO satisfied (cost reduction). CTO satisfied (no forced legacy changes).

---

## 5. KEY MESSAGES TO PRESENT (7-minute Pitch)

Structure your presentation around these **5 key points**:

| # | Point | Why It Matters |
|---|-------|----------------|
| **1** | **We understand the CRO's real constraint** — it's NOT just the false positive rate; it's which alerts consume investigators AND which create regulatory exposure | Shows deep reading of case; builds credibility |
| **2** | **Rule-based scoring gets us value in Month 3, not Month 9+** — we bypass the MRM validation queue | Responds directly to Board's 12–18 month mandate |
| **3** | **Every decision is explainable** — each risk factor decomposed plainly for the human reviewer | Answers CRO's non-negotiable |
| **4** | **Joule is the bridge** between our scoring engine and the analyst — not a replacement | Shows SAP integration (20% score!) without violating human accountability |
| **5** | **We respect CTO's legacy data reality** — our system gracefully handles incomplete data, missing values, and regional fragmentation without forcing core-bank replacements | Differentiates us from naive "assume clean data" proposals |

---

## 6. COMMON PITFALLS TO AVOID

| Pitfall | Why It's Bad | What To Do Instead |
|---------|-------------|-------------------|
| Trying to build an ML model for Phase 1 | Would sit in MRM queue 4–6 months with zero output; violates Board timeline | Start with rule-based scoring; defer ML to Phase 3 after validation completes |
| Using a non-SAP technology in the prototype | Heavy penalty on SAP Integration criterion (20% score!) | At least one SAP product — preferably Joule + BTP — must be in the core demo |
| Making the prototype unrelated to the business proposal | Automatic lowest tier for "Relevance" component | The triage engine implements your risk framework exactly; Joule delivers the explanation |
| Assuming clean, complete real-time data everywhere | Directly contradicts CTO's explicit warning; shows case was skimmed | Show fallbacks for missing fields — this IS part of the demo! |
| Automating the final SAR sign-off or payment blocking | Violates "human remains accountable for every SAR decision" and "prohibits fully autonomous blocking" | Always show the human-in-the-loop at the end of every decision path |
| Monitoring employee performance/tracking analysts | Triggers German Works Council requirement (4–6 month delay) | Focus entirely on transaction-level risk assessment; nothing about individual productivity |
| Proposing a 24–30 month project timeline | Misses Board's 12–18 month requirement | Phased delivery showing Month 3 wins |
| Ignoring data residency requirements | Compliance violation risk | Explicitly mention EU data stays in Frankfurt BTP; Asia in Singapore |

---

## 7. SLIDE STRUCTURE RECOMMENDATION (For 7 Minutes)

**Slide 1 — The Problem (60 sec)**
Visual: Two bar charts — Alert Volume (12k) vs True Positives (~600); False Positive Rate (90–95%) vs Manual Review Time (1–3 days). Caption: *"The wrong 12,000 alerts get reviewed first; real risks get pushed aside."*

**Slide 2 — The Three Pillars Diagnosis (60 sec)**
Simple infographic: Volume Problem / Visibility Problem / Stakeholder Conflict. Use direct quotes from CRO/COO/CTO to demonstrate understanding.

**Slide 3 — Our Approach: Right Problems First, Phased (60 sec)**
Phase diagram showing Phases 0–18. Emphasize: Rule-based scoring in Phase 1 = immediate value; ML in Phase 3 after MRM clears.

**Slide 4 — The Risk Framework (60 sec)**
Table: 6 risk factors + weights + rationale. Show how explainability is built into the factor-by-factor breakdown.

**Slide 5 — SAP Integration (Joule + Datasphere) (90 sec)**
Architecture diagram highlighting BTP, Joule, Datasphere. Explain why these three solve all constraints (data residency, explainability, no legacy changes).

**Slide 6 — ROI & KPIs (60 sec)**
Table: 5 key KPIs with Baseline vs Target. Highlight: 30% cost-per-case reduction, 20% faster initial improvement, < 8 client exits/year.

**Slide 7 — Roadmap Summary (60 sec)**
Phase 1–2–3 table aligned with deliverables and dates. End with "By Month 3: demonstrable improvement. By Month 18: Board mandate fulfilled."

**Q&A Prep**: Have ready short answers for the expected questions:
- Q: "What if your rule-based scoring isn't accurate enough?"
  A: "It doesn't need to be perfect initially — it needs to prioritize correctly so analysts spend time on the alerts that matter most. Phase 3 brings validated ML to improve accuracy further once MRM clears."
- Q: "How do you handle the European core banking being 15+ years old?"
  A: "SAP Datasphere sits on top without touching legacy systems. The triage engine has fallback rules for missing/incomplete data — we work with what exists, don't wait for clean data."
- Q: "Where does the 30% cost reduction come from specifically?"
  A: "Two levers: 1) Eliminating ~3,400 false-positive reviews/year (95% of 12,000 alerts filtered out before review by humans), 2) Cutting average review time from 1–3 days down to hours via Joule-assisted case assembly."

---

## 8. TEAM ROLLS & RESPONSIBILITIES

| Role | Primary Responsibility | Deadline |
|------|----------------------|----------|
| **Lead Presenter** | Own narrative flow, deliver keynote slides, answer stakeholder-focused Q&A | Before 2:00PM rehearsal |
| **Business Lead** | Risk framework definition, KPI calculations, assumption documentation, slide decks 1–4 | Complete by Phase 0 submission |
| **Technical Lead** | Triage engine code, data fallback logic, prototype UI, Joule mock interaction, slide 5 | Complete by Phase 0 submission |
| **Documentation** | Write-up of methodology, fallback rules, weight calculations, appendix materials | Include with codebase |
| **QA/Test** | Verify edge cases: missing data, extreme values, boundary conditions, ensure prototype runs cleanly | Before slide rehearsal |

**All team members MUST read ALL constraints from the case document BEFORE proceeding.** Nothing worse than a team member proposing something that directly contradicts a constraint (like autonomous blocking or ignoring data residency).

---

**Prepared by:** SCALE 2026 TrustSphere Advisory Team
**Date:** July 2026
**Version:** 1.0

*Share this with every teammate, run through it once, then focus execution. Good luck.*
