# ReconX measured project metrics

## Stage 6 preserved measurements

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


## Stage 7 measured results

Generated 2026-11-11T17:07:20.673901+00:00. Current source inventory: **59 application entities**, 60 PostgreSQL tables including alembic_version, **161 versioned REST operations**, **38 Stage 7 operations**, **five trust dimensions**, **six statistical methods**, **30 anomaly catalogue entries** (including a generic API-telemetry interface whose real data coverage is unavailable). Inventory counts are not evidence of functional correctness; tests below verify behavior. No real provider adapter or MCP tool was added.

| Validation | Observed result |
| --- | --- |
| Initial Stage 1–6 regression baseline | 414 passed in 50.11 seconds |
| Final Stage 1–7 backend suite | 489 passed, zero failures/skips, 41.95 seconds |
| Stage 7 test cases | 62 passed, including 25 labelled golden scenarios |
| Frontend | 11 tests passed; TypeScript/Vite build passed |
| Schema | Additive migration0011, clean upgrade/downgrade/re-upgrade and metadata/FK/index checks passed; running-stack alembic check passed |
| Separate-worker restart | Trust accepted durably while assessor stopped, completed after restart, same request ID reused |
| Separate-worker trust source scope | Two synthetic records, ten dimensions, Stage 6 VERIFIED reused; both MODERATE_TRUST because provenance is synthetic |
| Separate-worker model lifecycle | 30 synthetic training records, two labelled holdout records, explicit activation/prediction/deactivation verified; this is integration evidence, not accuracy evaluation |
| Original financial state | Source capture amount and Stage 6 verification unchanged after trust/detection/review/model workflows |

### Synthetic function performance

| Records per workload | Repetitions | Trust/sec | Quality checks/sec | Rule + statistical seconds | Statistical phase seconds | IF training seconds | IF prediction seconds | Peak RSS MiB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1,000 | 3 | 7,559.17 | 369,285.46 | 0.099421 | 0.094362 | 0.067115 | 0.145752 | 177.77 |
| 10,000 | 3 | 7,820.97 | 375,516.65 | 0.782377 | 0.718833 | 0.118534 | 1.320586 | 262.66 |
| 100,000 | 3 | 7,656.93 | 372,178.66 | 7.910129 | 7.386286 | 0.662571 | 13.364915 | 1118.34 |

These are pure Stage7 functions over prebuilt synthetic source/evidence fixtures. Trust/quality results are consumed incrementally; detection retains all result objects. Each workload contains N target observations and N separate synthetic model-training observations. Repetitions and nested workload sizes are not distinct persisted transactions. Statistical baselines use at most256 historical observations; Isolation Forest uses50 trees, max256 samples per tree, contamination0.01, seed42, one statistical amount/median feature and the full N-row training input. Source generation is excluded. Peak RSS is process high-water including Python, inputs, outputs and loaded libraries; no database/API persistence throughput is inferred.

Read-only PostgreSQL query (five dimension names/scores, 50 warmed repetitions): p50 **0.105ms**, p95 **0.414ms**, p99 **0.515ms**. This is not HTTP latency. Environment/raw timings and hashes: [report](../reports/benchmarks/trust-engine.md), [JSON](../reports/benchmarks/trust-engine.json), [CSV](../reports/benchmarks/trust-engine.csv).

### Separate labelled synthetic evaluations

| Detector family / labelled population | TP | FP | TN | FN | Precision | Recall | F1 | FPR | FNR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| rule | 13 | 0 | 12 | 0 | 100.00% | 100.00% | 100.00% | 0.00% | 0.00% |
| statistical | 4 | 0 | 21 | 0 | 100.00% | 100.00% | 100.00% | 0.00% | 0.00% |
| isolation_forest | 40 | 1 | 219 | 0 | 97.56% | 100.00% | 98.77% | 0.45% | 0.00% |

Rule/statistical labels are method-specific configurations of the25 golden scenarios (13 rule-positive, four statistical-positive). They are not a universal fraud-detection dataset. Isolation Forest uses1000 richer seeded integer-only training observations and a separate temporal holdout of260 records:220 labelled normal and40 deliberately injected amount extremes. Its configuration and every holdout label/prediction are in the raw report. These metrics are not pooled and do not establish real provider or fraud performance.

The initial tied-value model's failure is retained:0/40 extremes detected with11 distinct training amounts. [Initial evidence](../reports/evaluations/stage-7-initial-tied-population.md). The final default model gate rejects that population as INSUFFICIENT_FEATURE_DIVERSITY. Remeasurement on a richer, explicitly different population is not presented as an improvement measured on the same dataset. Diversity alone does not guarantee accuracy; failed labelled evaluations block model activation.

Reliability measurements are executable test outcomes, not production recovery percentages or SLAs. Fault injections cover atomic rollback, concurrent submissions/workers, simulated process exit, bounded retries/exhaustion, immutable evidence, review controls, source/result budgets, historical cutoffs and tenant isolation. Actual local stopped/restarted-worker evidence is in [the smoke report](../reports/stage-7-worker-smoke.json). Full Stage1–6 regression behavior remains intact. Real API/webhook edge telemetry, merchant/account source coverage, production RBAC, sustained persisted-load benchmarks and fraud/provider accuracy remain unmeasured or unavailable; no figures are invented.
