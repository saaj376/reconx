# ReconX measured project metrics — through Stage 6

Generated 2026-11-10T19:38:31.646134+00:00. These are observed source inventories and synthetic test results, not production/provider performance. Benchmark source hash and environment are in the raw report. The working tree is intentionally uncommitted; git commit alone does not identify these changes.

| Metric | Verified result | Evidence |
| --- | --- | --- |
| Application database entities | 46 | Loaded SQLAlchemy Base.metadata; 47 tables including alembic_version after migration |
| Canonical event types | 16 | app/models/enums.py EventType |
| Versioned REST operations under /api/v1 | 123 | FastAPI OpenAPI method inventory |
| Stage 6 REST operations | 17 | app/api/integrity.py |
| Financial rule families | 24 across 12 categories | financial_integrity.engine.catalogue() |
| New financial verification tables | 5 | migration 0010_financial_integrity |
| Stage 6 golden scenarios | 30/30 expected outcomes | labelled synthetic golden.json and pytest |
| Stage 6 pytest cases | 82 passed | test_financial_integrity.py, included in full suite |
| Full backend regression suite | 414 passed, 0 failed, 0 skipped; 29.40 seconds | reports/tests/stage-6-backend.txt |
| Pre-change backend baseline | 327 passed | Initial Stage 6 audit execution; no new benchmark inferred from this |
| Frontend regression suite | 11 passed across 2 files | npm test -- --reporter=dot execution |
| Frontend build | TypeScript and Vite passed | npm run build execution |
| Generated exact fee property assertions | 200 | test_exact_fee_properties; within one pytest case, not 200 separate tests |
| Actual PayPal/Visa API events used in Stage 6 | 0 | All financial fixtures and smoke sources explicitly synthetic |
| MCP tools / AI evaluations | Not implemented in this stage | Reserved for later stages; no claimed metrics |

## Financial verification performance

| Synthetic financial observations | Repetitions | Median seconds | Median observations/sec | Peak process RSS MiB |
| --- | --- | --- | --- | --- |
| 1,000 | 3 | 0.065081 | 15,365.56 | 79.48 |
| 10,000 | 3 | 0.637704 | 15,681.26 | 195.10 |
| 100,000 | 3 | 6.594771 | 15,163.53 | 1343.27 |


These measurements evaluate prebuilt canonical snapshots with one synthetic settlement/payout/journal and an explicit zero-fee policy. Each dataset has mirrored observations, so N events represent N/2 underlying synthetic source transactions. Three repetitions are measured per size with generation excluded. All repetitions produced VERIFIED and zero failed checks/discrepancies; this homogeneous success benchmark is not a financial accuracy dataset. Across sizes there are 111,000 unique observations per generated workload and 333,000 repeated event-evaluations, not 333,000 distinct business transactions. The 30 heterogeneous labelled golden scenarios establish expected outcome behavior separately.

| Events | Settlement phase ms | Payout phase ms | Ledger phase ms |
| --- | --- | --- | --- |
| 1,000 | 3.488 | 0.034 | 0.037 |
| 10,000 | 57.732 | 0.076 | 0.039 |
| 100,000 | 395.905 | 0.076 | 0.047 |


Phase timers are parts of one evaluation. These are one-settlement/payout/journal phase costs at each event count, not per-record API latencies. Peak memory is Linux process RSS high-water including engine, input and output; not retained Python heap or PostgreSQL memory. Read the [benchmark report](../reports/benchmarks/financial-integrity.md), [raw JSON](../reports/benchmarks/financial-integrity.json) and [raw CSV](../reports/benchmarks/financial-integrity.csv).

Real PostgreSQL warm indexed result-query latency (50 repetitions, 56 rows returned): p50 0.604 ms, p95 0.880 ms, p99 0.923 ms. This is local host Python-to-Docker PostgreSQL query latency for a small persisted synthetic report; it is not HTTP latency or end-to-end ingestion/normalization/reconciliation/verification throughput. No large persisted-run or concurrent-load capacity is inferred.

Environment: Linux-7.0.0-38-generic-x86_64-with-glibc2.43; Python 3.14.4; 12 logical CPUs; 12th Gen Intel(R) Core(TM) i5-12450HX; PostgreSQL 17.11. Raw reports retain memory, git revision, engine and generator SHA-256 hashes, warm-up methodology and per-repetition timings.

## Reliability and financial outcomes

The final separate Docker worker smoke completed two synthetic reports: VERIFIED with 56 passing checks; FAILED with 55 passing checks and one net-settlement mismatch/discrepancy. Source amounts remained unchanged, repeat request keys returned the same report, invalid tokens were rejected, and relationship matching status remained separate from financial status. [Raw evidence](../reports/stage-6-worker-smoke.json).

Real PostgreSQL tests cover four simultaneous submissions with one resulting job, concurrent workers with one result set, injected transient failure after result flush with complete rollback, simulated process exit and restart recovery, busy-tenant skipping, retry exhaustion preserving the snapshot, historical report retention, issue deduplication, cross-tenant denial and immutable evidence. These test cases do not establish a production reliability percentage, real outage recovery SLA or compliance certification.

Migration tests upgrade a fresh schema, compare all model definitions/indexes/FKs, downgrade a disposable schema to the foundation and re-upgrade. Running-stack alembic check reports no pending model changes. Existing Stage 1–5 behavior passes regression testing.

Matching precision/recall, ingestion/normalization throughput, HTTP percentiles, full database-persistence throughput, actual provider volumes, trust/anomaly/AI metrics and backup-restore results were not measured by Stage 6 and are not invented here. Resume claims should retain the synthetic/local measurement scope.
