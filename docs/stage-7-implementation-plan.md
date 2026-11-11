# Stage 7 implementation plan

## Inspection and existing architecture

The repository is a FastAPI/Pydantic + SQLAlchemy 2/PostgreSQL application, Alembic migrations 0001–0010, React/TypeScript foundation and PostgreSQL durable background jobs with Redis ingestion hints. Stage 3 owns immutable raw/delivery evidence and retries; Stage 4 owns versioned normalization, findings and quarantine; Stage 5 owns deterministic candidates, results, allocations and auditable reviews; Stage 6 owns immutable financial verification snapshots/checks/discrepancy occurrences. Existing currency metadata and exact minor units remain authoritative. The initial complete regression suite is run before changes; actual results are recorded in the final report.

## Missing capabilities and reuse

Trust/anomaly packages are placeholders. No trust policy/evaluation history, completeness profiles, historical anomaly baselines, statistical/model lifecycle or anomaly review history exists. Existing data-quality summary APIs must remain unchanged. Reuse tenant-scoped operator authorization, audit, monetary parsing, normalization findings, matching evidence/reviews, financial verification results, discrepancy state and Stage 3 worker entry point. Do not rematch or recalculate financial truth.

## Design

Pin bounded, authorized snapshots with an explicit as-of time. Five dimensions independently evaluate match evidence, completeness, evidence quality, lifecycle-aware freshness and the actual Stage 6 outcome. Versioned predicate weights yield transparent weighted-pass percentages; missing requirements remain unknown. Overall classifications use explicit critical-failure/missing-evidence gates, never an average. Synthetic/manual provenance cannot become verified provider evidence. Past evaluations retain pinned results and previous-evaluation references.

Completeness profiles select provider/event/workflow/source and mandatory/optional fields. Reuse Stage 4 findings for invalid financial/schema data; supplemental completeness checks do not override normalization.

Anomaly rules consume canonical events, native financial records and operational ingestion outcomes. Independent detector families: explicit rule thresholds and Stage 6 failure signals; Z-score, modified Z-score/MAD, IQR, rolling mean/std, moving-window and trend deviations; optional seeded Isolation Forest. Currency/provider/event/account populations remain separate and tenant scope is mandatory. Historical baselines use only data available before the target reporting window; sparse/zero-variance populations have explicit outcomes. Statistical findings are neither fraud verdicts nor financial discrepancies. Monetary quantities remain exact strings/integers/Decimal; only dimensionless statistical features and model calculations may use floats.

Isolation Forest uses validated compatible populations, fixed seed, bounded training and prediction. Store a safe JSON tree artifact (no pickle or caller-provided executable artifact), training IDs/hash, feature baseline, library/model version and evaluation metrics. Training/evaluation are background jobs. Registration, version activation/deactivation/rollback and predictions remain auditable; no silent model replacement.

## Database and background architecture

Forward migration 0011 adds only versioned assessment configuration, shared durable assessment jobs, trust evaluations/dimensions, quality results, anomalies/occurrences/baselines/reviews and model/version/deployment records. Reuse existing financial, discrepancy and audit models. Tenant-aware composite FKs, unique idempotency keys, lookup/queue indexes, immutable snapshots/results/artifacts and append-only reviews are required. Shared worker mode executes bounded trust/quality/detection/model jobs atomically with retries and tenant locks. No financial source table is updated.

## APIs

Implement requested trust, quality, anomaly, review and model endpoints under /api/v1; add explicit configuration/model registration and assessment-job status endpoints where necessary to make workflows usable. Static anomaly paths precede UUID routes. Reuse development operator auth and reject client tenant selection; production RBAC remains outside this stage. Paginate/filter collections; audit writes and retain structured request logging.

## Tests and performance

Run Stage 1–6 regressions first and after implementation, with real PostgreSQL/Redis and actual Alembic upgrades. Add at least 25 labelled synthetic scenarios, independent dimension/gate/provenance/freshness tests, statistical formulas/no-leakage/population tests, seeded model artifact/prediction/evaluation tests, review/idempotency/concurrency/rollback/retry/immutability/tenant tests and migration schema checks. Measure labelled precision/recall/F1/FPR/FNR separately by detector family. Benchmark 1k/10k/100k where feasible, three repetitions, environment/source hashes, raw/aggregate timings and peak RSS; distinguish pure engine from database/API timings. Document absent provider API telemetry rather than fabricate it.

Stop after Stage 7. No provider integration, MCP, AI, dashboard redesign, fraud decisions or financial execution.

## Measured design correction

Initial evaluation exposed an Isolation Forest weakness on 1,000 repeated observations with only 11 distinct amount values: the amount-only model missed the held-out extremes. Preserve that initial report under reports/evaluations/stage-7-initial-tied-population.*. Add a configurable, versioned minimum-distinct-value gate (default20) so insufficient feature diversity does not yield a model. Remeasure on a richer seeded integer-only amount population and report its separately labelled holdout results. The richer population is not a claim of real-world accuracy; the tied-population failure and rejection remain documented. Historical trend extrapolation is also limited to a configured multiple of the observed time span; insufficient horizon coverage returns INSUFFICIENT_BASELINE_DATA.
