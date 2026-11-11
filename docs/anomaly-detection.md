# Explainable anomaly detection — Stage 7

An anomaly identifies unusual behavior or points to an existing deterministic violation. It is not a fraud verdict, a new financial discrepancy, an instruction to block an account, or approval to move money. Stage 6 remains the authority for financial verification.

## Architecture

```mermaid
flowchart TD
    Sources[Canonical events / native statements / recorded operations] --> Snapshot[Tenant-authorized as-of snapshot]
    Snapshot --> Rules[Explicit configured rules + reused Stage 6 failures]
    Snapshot --> Historical[Compatible historical observations]
    Historical --> Baseline[Cutoff-frozen statistical baselines]
    Baseline --> Statistics[Z / MAD / IQR / rolling / moving-window / trend]
    Historical --> Train[Optional background Isolation Forest training]
    Train --> Versions[Immutable safe JSON model versions]
    Versions --> Evaluate[Labelled temporal holdout evaluation]
    Evaluate --> Gate{Configured release thresholds pass?}
    Gate -->|no| Inactive[Keep version inactive]
    Gate -->|yes, explicit operator action| Activate[Versioned activation / rollback]
    Activate --> Predict[Background compatible-population predictions]
    Rules --> Findings[(Independent anomalies and immutable evidence)]
    Statistics --> Findings
    Predict --> Findings
    Findings --> Review[Auditable human review]
```

## Rule detection

The rule catalogue exposes IDs, versions, descriptions, default severities and enabled status. Immutable AnomalyPolicy versions set optional absolute amount limits in an explicit currency, burst/repetition/failure thresholds, fee ratios, reporting cadence, statistical thresholds, selected methods, enabled rule IDs and severity overrides. These are engineering defaults requiring source-specific calibration, not universal provider schedules.

Implemented families:

- Transactions: explicit large/small amount limits, repeated equal observations, per-population minute bursts, repeated failed states and historical failed-rate increases, refund/capture rate changes, reversal frequency and reused Stage 4/6 lifecycle failures.
- Fees/taxes: configured fee-to-base ratio using explicit same-currency parent relationships, repeated fee observations, historical fee/ratio statistics and actual Stage 6 fee/tax policy failures.
- Settlements: reporting/completion delay, missing capture-to-settlement association after allowance, duplicate source references, explicit adjustment limits, configured native statement frequency, native net-amount statistics and Stage 6 gross/net/reserve/component failures.
- Payouts: source completion delay, duplicate references, configured native payout frequency, native payout-amount statistics, canonical payout reversals and Stage 6 missing/partial/mismatched payout evidence.
- Provider behavior: observed raw-ingestion hourly volumes with complete historical buckets, event-type distribution, ingestion delay, recorded invalid import rows and rejected/quarantined normalization outcomes. Webhook failure coverage is limited to persisted webhook-source observations; pre-persistence HTTP signature failures are not invented as recorded deliveries.

A generic API-failure rule accepts explicit recorded operational observations in the detector contract and has synthetic coverage. Stages 1–6 have no real provider API telemetry ingestion, so operational snapshots return NOT_EVALUABLE for real API-failure monitoring. This is not live provider monitoring capability.

Stage 6 failures retain their financial result/rule/code/native IDs; financial arithmetic is not duplicated. Anomaly fingerprints include the actual financial source rule/code/component, so distinct fee and fee-tax failures cannot collapse into one finding. Existing Stage 5 discrepancy rows are never created or modified by statistical detection or anomaly review.

Example: a synthetic USD amount100000 minor units exceeds a configured USD limit50000. This is an amount-threshold signal, not an assertion that the charge is invalid or fraudulent. Two identical-looking observations can represent two legitimate payments: a repetition finding retains both IDs and does not deduplicate financial effects.

## Statistical baselines and methods

Populations are keyed by tenant, provider, currency, canonical event type, available account context and metric. Amount, ingestion delay, fee/base ratio, settlement net, payout amount and observed platform ingestion-volume metrics are separate. Unknown account context is explicit; no universal payment or merchant identity is inferred. Different tenants/currencies/types never contribute to each other's baselines.

A detection request selects provider IDs, an aware UTC-compatible reporting window, historical window length and as-of time. Historical event time must precede the target window start **and historical evidence must already have been available at that start**. Targets must be available by as-of time. Late arrivals cannot leak into an earlier frozen baseline. Canonical revisions of one raw source are not summed as independent activity.

Baseline minimum defaults to20 usable observations. Missing/nonfinite metric values are excluded, never replaced with zero. Outputs include training IDs, sample count, source cutoff, availability cutoff, mean, population standard deviation, median, MAD, quartiles and applicable rolling/trend summaries. Optional `weekday_hour` seasonality restricts a target to matching historical weekday/hour observations. Sparse populations return INSUFFICIENT_BASELINE_DATA, not an anomaly. Zero dispersion returns ZERO_VARIANCE_BASELINE for methods requiring division.

| Method | Explicit calculation |
| --- | --- |
| Z-score | absolute(x − population mean) / population standard deviation; default threshold3 |
| Modified Z-score | 0.67448975 × absolute(x − median) / MAD; default threshold3.5 |
| IQR | outside Q1 − k×IQR to Q3 + k×IQR; linear interpolated quantiles, default k1.5 |
| Rolling | Z-score against the latest max(min_samples,30) historical observations |
| Moving-window | Current metric/window level versus the recent historical window mean, with previous/recent window means retained; default ratio2 |
| Trend | Timestamp-based least-squares slope/intercept and forecast residual; bound=max(z×residual standard deviation, configured fraction of baseline mean) |

Trend extrapolation is limited to a configured multiple of the observed historical time span (default1). A short burst of history cannot establish a valid far-future trend. Degenerate timestamps or insufficient horizon coverage return INSUFFICIENT_BASELINE_DATA. Constant-normal populations do not become anomalous simply because a variance denominator is zero. A configured deterministic threshold or valid window comparison may still identify a documented departure.

These methods use isolated Decimal contexts for monetary-derived statistics and preserve exact original minor values. Optional model features/scores use floating point for statistical computation only. Statistical calculations never alter balances, fees, allocations or financial verification.

Operational hour buckets include only complete windows after observed provider ingestion begins. A newly registered/no-history source is not assigned invented weeks of zero activity. Counts mean platform-observed ingestion, not a claim that a provider had no real financial activity.

## Optional Isolation Forest

The model implementation follows [scikit-learn IsolationForest](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.IsolationForest.html): decision_function = score_samples − offset. It uses one explainable feature, amount divided by the training median magnitude (scale at least1), in one tenant/provider/currency/event/account population. This is an exploratory amount-outlier model; it is not a general payment-risk model.

Configurable registration includes tree count, per-tree sample cap, contamination, seed, minimum samples, minimum distinct values and labelled release thresholds. Default50 trees, max256 samples/tree, seed42, min20 observations and min20 distinct values; default contamination0.05 is a configurable setting, not a known fraud prevalence. Training/prediction use one computation thread and bounded subprocess timeout.

A measured initial tied-value dataset exposed a limitation: 1000 training observations with only11 distinct amounts yielded zero recall on40 held-out extremes. That failure is retained in [the initial report](../reports/evaluations/stage-7-initial-tied-population.md) and [raw results](../reports/evaluations/stage-7-initial-tied-population.json). The final default input gate rejects that population as INSUFFICIENT_FEATURE_DIVERSITY. A diversity gate is a safety prerequisite, **not a guarantee of good detection performance**; every intended population still needs an appropriate labelled evaluation.

The final benchmark uses a separately documented, seeded, integer-only richer amount distribution and an explicit contamination0.01 configuration. Its labelled results are reported separately, with both the initial failure and final gate visible. No measured result is presented as fraud accuracy or real provider performance.

Artifacts are immutable safe JSON arrays of tree splits/children/sample counts, offset, feature scale, population, source/training IDs, seed, configuration, library version and artifact hash. Numeric tree parameters are stable decimal strings to survive PostgreSQL JSONB/Decimal round trips. No pickle/joblib deserialization, uploaded executable model, shell command, arbitrary SQL or unrestricted network request is exposed. Golden tests compare exported JSON predictions with the official SDK's decisions.

Prediction evidence records feature value, training scale, isolation score, offset, decision function and version. The one feature explains what was evaluated; it is not a causal explanation or feature-attribution claim. Training and holdout IDs cannot overlap, holdout event time must follow the training window, prediction evidence cannot precede training evidence availability, and active version/as-of authorization is checked. Incompatible populations are rejected, not converted or mixed.

### Model lifecycle

```mermaid
stateDiagram-v2
    [*] --> Registered
    Registered --> Training: queued job
    Training --> Version: immutable artifact and source hash
    Training --> Failed: missing / invalid / insufficient data or budget
    Version --> Evaluated: labelled temporal holdout job
    Evaluated --> Inactive: thresholds fail
    Evaluated --> Active: explicit activation after passing thresholds
    Active --> Inactive: explicit deactivation
    Active --> Active: explicit version change / rollback to evaluated version
```

Training never auto-activates a version. Model creation configuration is immutable; changed registration parameters use a new model registration, while retraining the same registered population creates a new version. Activation requires a latest passing labelled holdout result with normal and anomalous examples; default minimum precision/recall0.8 and maximum FPR0.2. Thresholds and labels are versioned evidence, not production certification. Activation/deactivation/rollback are append-only numbered decisions. Failed evaluation cannot silently replace or approve an active version; operators retain control. Model predictions are stored in immutable job output and detection evidence. False-positive reviews do not silently retrain or alter models.

## Anomaly records and review

Every finding records tenant, source/native/aggregate references, method, rule/model version, category, severity, observed/expected/deviation where numeric, explanation, evidence, source snapshot hash, detection timestamp and review status. Aggregate volume findings reference provider/window buckets and baseline sources, not fabricated transaction IDs. Numeric deviation is retained in immutable detection evidence; entity views expose the first occurrence's deviation.

Severity INFO/LOW/MEDIUM/HIGH/CRITICAL is separate from a statistical score or confidence interpretation. Repeated detection deduplicates the same underlying pattern, while each new job adds immutable evidence and its baseline. A prior FALSE_POSITIVE or RESOLVED review is not erased when a new occurrence arrives.

```mermaid
stateDiagram-v2
    [*] --> NEW
    NEW --> ACKNOWLEDGED
    NEW --> INVESTIGATING
    NEW --> CONFIRMED
    NEW --> FALSE_POSITIVE
    NEW --> DISMISSED
    ACKNOWLEDGED --> INVESTIGATING
    INVESTIGATING --> CONFIRMED
    INVESTIGATING --> FALSE_POSITIVE
    INVESTIGATING --> RESOLVED
    INVESTIGATING --> DISMISSED
    CONFIRMED --> RESOLVED
    CONFIRMED --> FALSE_POSITIVE
    RESOLVED --> INVESTIGATING: explicit reopen
    FALSE_POSITIVE --> INVESTIGATING: explicit reopen
    DISMISSED --> INVESTIGATING: explicit reopen
```

Acknowledged records may also be confirmed, dismissed or marked false positive. Confirmed records may be reopened for investigation. Each action requires a request key and nonblank comment, records server-derived reviewer identity/time and a monotonic decision number, and writes audit. PostgreSQL rejects changing anomaly state without a corresponding new review in that transaction. Reviews never edit original financial records, resolve financial arithmetic automatically or authorize a financial action.

## APIs

All paths use `/api/v1`, the existing protected operator authorization and tenant-scoped service layer. No client tenant ID is trusted. Collections paginate50 by default/max100; static routes precede UUID detail routes.

| Method | Path |
| --- | --- |
| POST | /anomalies/detect |
| GET | /anomalies |
| GET | /anomalies/summary |
| GET | /anomalies/baselines |
| GET | /anomalies/rules |
| GET | /anomalies/{id} |
| GET | /anomalies/{id}/evidence |
| GET | /anomalies/{id}/reviews |
| POST | /anomalies/{id}/acknowledge |
| POST | /anomalies/{id}/investigate |
| POST | /anomalies/{id}/confirm |
| POST | /anomalies/{id}/false-positive |
| POST | /anomalies/{id}/resolve |
| POST | /anomalies/{id}/dismiss |
| GET, POST | /anomaly-models |
| GET | /anomaly-models/{id} |
| GET | /anomaly-models/{id}/versions |
| GET | /anomaly-models/{id}/evaluations |
| GET | /anomaly-models/{id}/deployments |
| POST | /anomaly-models/{id}/train |
| POST | /anomaly-models/{id}/evaluate |
| POST | /anomaly-models/{id}/activate |
| POST | /anomaly-models/{id}/deactivate |

Anomaly filters: status, severity, method, category. Baselines filter by job ID; model lists filter provider/currency. Version/evaluation/deployment lists are scoped to the authorized model. `/assessment-jobs/{id}` exposes queued/completed/failed state, safe errors, counts and structured outputs. Trust/quality/configuration APIs are documented in [trust-engine.md](trust-engine.md).

Example synthetic rule configuration:

```json
{"name":"synthetic-usd-limits","version":"v1","kind":"anomaly","source":"SYNTHETIC fixture policy","definition":{"thresholds_currency":"USD","min_amount_minor":50,"max_amount_minor":50000,"methods":["z_score","modified_z_score","iqr"]}}
```

Register it through `/assessment-configurations`, then submit `/anomalies/detect` with an explicit provider list, aware window_start/window_end, optional as_of, baseline_days and policy_id. To include a model, select an authorized explicitly active `model_version_id`. Training and evaluation always return a durable background job. Detection acknowledges queue persistence, not successful completion.

## Tests, evaluation and benchmarks

The labelled [golden dataset](../datasets/synthetic/trust-engine/golden.json) contains25 normal/anomalous/sparse/seasonal/out-of-order/currency/tenant cases with expected method, severity, evidence and review status. Additional tests cover trust gates, quality profiles, model diversity/zero variance, SDK prediction agreement, failed release evaluations, JSON persistence, history, reviews, retries/crashes, tenant isolation, budgets and actual APIs. Stages1–6 regressions and clean migration/schema comparisons run against real PostgreSQL/Redis.

```bash
backend/.venv/bin/python backend/tests/benchmarks/trust_engine/runner.py \
  --sizes 1000,10000,100000 --repetitions 3
# Optional separate indexed database query timing:
# --query-evaluation-id <persisted-synthetic-trust-evaluation-uuid>
```

Reports include raw repetitions, timing/counts, peak process RSS, environment, source/generator hashes and labelled predictions. Rule/statistical metrics use method-specific golden fixtures; Isolation Forest uses a separate training/temporal holdout population. Precision/recall/F1/FPR/FNR and latency are never pooled into one accuracy percentage. One missing denominator yields an undefined metric, not an invented perfect score. Benchmarks measure pure Stage7 functions, not full ingestion/financial verification/database persistence or API throughput. A separate warmed database query has its own methodology. See [metrics](project-metrics.md), [benchmark report](../reports/benchmarks/trust-engine.md) and [completion report](runbooks/stage-7-verification.md).

## Known limits

No live API synchronization/failure telemetry or real provider source authentication is supplied in this stage. Pre-persistence webhook failures are not counted as known persisted events. Explicit merchant/account metadata is unavailable; unsupported account-specific model registration is rejected. Cadence, seasonality, thresholds and labelled samples need source-specific review. A one-feature model cannot capture multivariate financial risk and can fail on discrete/tied populations; diversity and evaluation gates are not statistical guarantees. Golden/synthetic performance is not fraud performance. Production RBAC, security/compliance approval, real provider integration and sustained-load validation remain later work. Stage8 and all financial/automated fraud actions remain out of scope.
