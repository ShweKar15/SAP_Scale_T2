# TrustSphere Technical Workspace

The current implementation is intentionally split into three layers:

1. [`trustsphere-pivot`](trustsphere-pivot/README.md) builds and verifies the
   deterministic HANA exposure queue.
2. [`trustsphere-rag`](trustsphere-rag/README.md) turns one alert plus approved
   HANA vector context into a validated, cited explanation through SAP AI Core
   Generative AI Hub, managed from SAP AI Launchpad.
3. [`trustsphere-workbench`](trustsphere-workbench/README.md) provides the
   evidence-first investigator workflow. Its deployable source contains no
   records. The workbench activates only for a provenance-verified real public
   dataset or approved customer dataset loaded through the HANA-backed API.

The leadership dashboard remains deferred until workflow events support honest
operational metrics. Start with the workbench README for the complete local
flow, the RAG README for lower-level verification, or
[`REAL_DATA_SOURCES.md`](trustsphere-rag/REAL_DATA_SOURCES.md) for the
real-data provenance and licensing contract.
