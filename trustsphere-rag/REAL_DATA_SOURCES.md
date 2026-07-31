# TrustSphere Real-Data Source Contract

TrustSphere does not treat generated, simulated, fictional, or unclassified
records as investigation evidence. A source must be accepted by licence and
provenance checks before its records may enter HANA, the RAG evidence bundle, or
the workbench.

## Recommended public-data stack

### Elliptic Bitcoin transaction graph

- Source: https://www.kaggle.com/datasets/ellipticco/elliptic-data-set/data
- Evidence type: real anonymized Bitcoin transaction graph
- Scale: 203,769 transaction nodes and 234,355 directed edges
- Labels: licit, illicit, and unknown research labels
- Licence: CC BY-NC-ND 4.0
- Intended TrustSphere role: transaction-flow and investigation queue
- Boundary: this is cryptocurrency activity, not conventional bank-payment
  data; most records are unlabeled; labels must remain source labels and must
  not be presented as TrustSphere findings
- Required user action: confirm non-commercial/research use and accept the
  dataset provider's access terms before download

### OFAC Sanctions List Service

- Source: https://ofac.treasury.gov/other-ofac-sanctions-lists
- Evidence type: current official sanctions entries and identifiers
- Intended TrustSphere role: sanctions evidence, not automatic guilt or alert
  disposition
- Refresh: record the source publish time and file hash on every ingest

### FATF high-risk and monitored jurisdictions

- Source:
  https://www.fatf-gafi.org/en/publications/High-risk-and-other-monitored-jurisdictions.html
- Evidence type: current official public jurisdiction statements
- Intended TrustSphere role: versioned jurisdiction context
- Boundary: FATF explicitly applies a risk-based approach; list status alone is
  not a transaction-level conclusion

### GLEIF Golden Copy

- Source:
  https://www.gleif.org/en/lei-data/gleif-golden-copy/download-the-golden-copy
- Evidence type: legal-entity identifiers, reference data, and relationships
- Licence: CC0
- Intended TrustSphere role: entity resolution and corporate relationship
  evidence

## Required ingest manifest

Every source load must persist:

- dataset identifier and native record identifier;
- authoritative source URL;
- licence identifier and accepted-use basis;
- retrieval timestamp and source publication timestamp;
- original file SHA-256;
- parser and transformation version;
- original source label plus label vocabulary;
- real-data classification;
- row counts, rejected rows, and reconciliation totals.

Accepted classifications are:

- `REAL_PUBLIC_DATASET`
- `REAL_PUBLIC_BLOCKCHAIN`
- `REAL_REGULATORY_DATA`
- `APPROVED_CUSTOMER_DATA`

Anything else fails closed.
