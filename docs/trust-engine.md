# Trust Engine — Stage 7

ReconX evaluates five separate evidence dimensions over a pinned, tenant-authorized snapshot. Trust does not rematch transactions, recalculate fees or settlements, change source records, or authorize a financial action. Statistical anomalies remain independent signals; they are neither fraud verdicts nor financial discrepancies.

## Architecture

```mermaid
flowchart TD
    N[Stage 4 normalization and findings] --> S[Bounded authorized snapshot with explicit as-of]
    M[Stage 5 matching evidence and reviews] --> S
    F[Stage 6 verification results and discrepancies] --> S
    R[Immutable raw evidence, delivery provenance and audit] --> S
    P[Versioned trust policy and completeness profiles] --> S
    S --> Q[(PostgreSQL assessment job queue)]
    Q --> W[Existing Stage 3 entry point: assessment mode]
    W --> D[Five independent trust dimensions]
    D --> G[Explicit hard gates and thresholds]
    G --> H[(Immutable evaluation, dimensions and quality history)]
    H --> A[Tenant-authorized read APIs]
```

`trust_engine/snapshots.py` reads existing Stage 1–6 entities; `engine.py` is pure evidence evaluation; `quality.py` supplements existing normalization findings. `service.py` owns immutable configuration, snapshot submission, atomic persistence, review and model lifecycle. `worker.py` uses the existing tenant lock and background entry point. Statistical/model implementations are in `anomaly_detection/`. No second financial integrity engine is created.

Submission requires explicit canonical event IDs, a reconciliation run ID or a financial verification run ID. All related IDs are authorized in the backend. Explicit verification and reconciliation scopes must agree. Historical sources must already have been ingested by the requested as-of time. Completed matching results and full-reconciliation-scope financial reports are selected from evidence available by that time. Component-only ledger/settlement reports never certify a whole reconciliation relationship.

Source revisions remain separate; detection/model populations select the latest canonical revision available at the snapshot time. Matching retains its explicitly selected Stage 5 input revisions. Original payloads and source values remain immutable. Provider event IDs are not universal payment identities.

## Five dimensions

| Dimension | Evidence and independently evaluated predicates |
| --- | --- |
| Match confidence | Stage 5 classification, accepted allocations, candidate constraints, amount/currency agreement, explicit namespaced references or declared unique composite/batch identity, timestamp evidence, competing candidates and auditable reviews |
| Data completeness | Applicable mandatory/optional profile fields, actual Stage 4 findings/provenance, available identifiers and Stage 6 incomplete workflow evidence |
| Evidence quality | Original payload/hash preservation, normalization attempt, source provenance, matching/financial evidence and audit references |
| Data freshness | Source event versus ingestion delay, reporting age, reconciliation age and verification age under a lifecycle-aware policy |
| Financial integrity | Actual Stage 6 status/check coverage and unresolved discrepancies; no independent financial recalculation |

The absence of a reference conflict is **not** strong identifier evidence. Strong reference credit requires a stored equal comparison in a named namespace; composite credit requires the stored unique-business-key policy plus matching comparisons. Allocation-based amount agreement uses the existing Stage 5 constraint/conservation decision; it does not redo matching.

### Scores and rationale

Every dimension exposes its 0–100 integer score, status, individual rule IDs/versions/weights/outcomes, supporting evidence, missing evidence, explicit calculation, explanation and evaluation time. There is no combined numerical trust score.

```text
score = floor(100 × sum(weights of passed predicates) / sum(all predicate weights))
```

Unknown predicates earn no credit and are explicitly listed; they are not silently removed from the denominator. Generic defaults prioritize invariant/source prerequisites over supporting signals:

| Dimension | Default relative weights |
| --- | --- |
| Match | uniqueness3, hard constraints3, amount/currency3, identity2, temporal1, review1 |
| Completeness | mandatory fields3, normalization3, references1, workflow coverage2 |
| Evidence | raw3, normalization2, provenance3, matching1, financial evidence2, audit1 |
| Freshness | ingestion delay2, reporting age2, reconciliation age1, verification age1 |
| Financial | verification result4, check coverage3, unresolved issues3 |

These are documented engineering policy defaults, **not empirically calibrated probabilities**. Weights, high/moderate thresholds and freshness allowances are immutable versioned configuration. High defaults to90 for every dimension; moderate defaults to60 for every dimension. Operators must version policy changes and validate them against their source coverage. Weights cannot be zero or negative and cannot remove mandatory financial/source gates.

### Overall classification and hard gates

```mermaid
flowchart TD
    Results[Five dimension results] --> Critical{Failed Stage 6 integrity or unresolved critical discrepancy?}
    Critical -->|yes| Blocked[BLOCKED]
    Critical -->|no| Missing{Mandatory source, canonical or financial evidence missing?}
    Missing -->|yes| Insufficient[INSUFFICIENT_EVIDENCE]
    Missing -->|no| Match{Unconfirmed or ambiguous match?}
    Match -->|yes| Low[LOW_TRUST]
    Match -->|no| High{Every dimension at high threshold and authenticated provenance?}
    High -->|yes| Trusted[HIGH_TRUST]
    High -->|no| Moderate{Every dimension at moderate threshold?}
    Moderate -->|yes| M[MODERATE_TRUST]
    Moderate -->|no| Low
```

Financial failure cannot be hidden by averaging. An unresolved critical discrepancy blocks trust. Missing raw evidence, invalid/incomplete canonical data or missing/partial financial verification produces insufficient evidence. Ambiguous matching is not confirmed matching. Synthetic/manual/unverified provenance cannot become HIGH_TRUST merely by lowering score thresholds. Statistical findings do not independently set BLOCKED and do not change financial verification.

Classifications describe the **declared source snapshot**, not a complete provider account, real-world creditworthiness, fraud risk or future financial activity.

## Provenance and freshness

Evidence quality distinguishes synthetic, manual, batch, unverified webhook, transport-authenticated webhook and unknown evidence. Synthetic provenance derives conservatively from existing provider/source labels. A transport-authenticated webhook requires a matching accepted/duplicate delivery hash and the existing server-recorded verification outcome. This is transport authentication, not a claim of actual PayPal/Visa integration or independent provider financial correctness. Exact wire/payload preservation and hash agreement are independently recorded. No credential, signature secret or raw payload is copied into assessment responses/logs.

Freshness uses aware timestamps and separates event time from ingestion time. Default allowed ingestion delay is86400 seconds, pending reporting age172800 seconds, reconciliation/verification age86400 seconds. A financially verified closed reporting lifecycle does not become stale solely because its event date is old. Delayed ingestion remains a separate observation. Pending or incomplete workflows still require recent reporting/reconciliation/verification evidence. Missing provider API synchronization/update clocks are explicitly reported as unavailable; ingestion time is not relabelled as a successful provider sync.

## Data quality and completeness

Profiles select provider, event types, source type (`webhook`, `batch`, `manual`, `any`) and workflow (`transaction`, `settlement`, `payout`, `ledger`). Matching profiles apply cumulatively. Default mandatory fields: minor amount, currency, event timestamp and raw event ID. Merchant order reference is optional. Optional absence produces a warning, not INCOMPLETE. Provider profiles may require specific existing reference fields or native workflow associations; unsupported field names and contradictory mandatory/optional definitions are rejected.

Existing Stage 4 findings are reused with their original rule ID/version, code, field, severity and normalization reference. Stage 7 does not reinterpret unsupported amounts/currencies, invent identifiers or override quarantine. Missing normalization provenance is NOT_EVALUABLE. Supplemental rules cover configured completeness, malformed identifier representation, provider/type duplicate references and Stage 6 missing workflow components. Native settlement/payout/ledger associations are explicit existing relationships, never amount-based guesses.

Outcomes: VALID, VALID_WITH_WARNINGS, INCOMPLETE, INVALID, NOT_EVALUABLE. Results retain findings, source reference, job ID and applied profile versions. Stage 4 `/data-quality/summary`, `/providers` and `/errors` endpoints remain unchanged.

## Persistence and history

Migration **0011_trust_anomaly** adds 13 tables:

- `assessment_policies`: immutable trust, completeness and anomaly configuration versions, source and definition hash.
- `assessment_jobs`: shared bounded durable queue with immutable source/policy snapshots, idempotency key, engine version, retry/execution state and output.
- `trust_evaluations`, `trust_dimension_results`, `data_quality_results`: immutable entity evaluations, five dimensions and supplementary quality findings.
- `anomalies`, `anomaly_evidence`, `anomaly_baselines`, `anomaly_reviews`: independent signals, immutable detection occurrences/baselines and append-only review decisions.
- `anomaly_models`, `anomaly_model_versions`, `anomaly_model_evaluations`, `anomaly_deployments`: compatible-population registration, safe artifacts, labelled release evaluations and explicit activation history.

UUID keys, composite tenant foreign keys, queue/history/review indexes and uniqueness constraints follow the existing architecture. Evidence/configuration/model tables reject update/delete/truncate. Job inputs are immutable; completed jobs are immutable. Only anomaly review status can change, and PostgreSQL requires a new review in the same transaction. Monotonic decision/deployment numbers resolve ordering even when several actions share one transaction timestamp. Existing source, matching, discrepancy and financial verification tables are not changed.

Every trust evaluation references its prior evaluation where available. Detail responses show previous dimension score differences. Histories preserve policy versions, evidence and evaluation times; backfilled historical evaluations do not replace newer as-of results.

## APIs

All paths below use `/api/v1`. Collection responses use `items,total,limit,offset`, default50/max100; filters are documented in OpenAPI `/docs`.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | /trust/evaluate | Durable trust evaluation |
| GET | /trust/evaluations | Filter by entity/classification/policy |
| GET | /trust/evaluations/{id} | Dimensions, evidence and previous-score changes |
| GET | /trust/entities/{id} | Latest evaluation by source as-of time |
| GET | /trust/entities/{id}/history | Complete evaluation history |
| GET | /trust/policies | Versioned trust policies |
| GET | /trust/dimensions | Five dimension contracts |
| POST | /data-quality/evaluate | Durable quality assessment |
| GET | /data-quality/results | Entity/status/job filters |
| GET | /data-quality/profiles | Versioned completeness profiles |
| GET | /data-quality/rules | Reused Stage 4 and supplementary rules |
| POST | /assessment-configurations | Register immutable policy/profile version |
| GET | /assessment-jobs | Kind/status filters |
| GET | /assessment-jobs/{id} | Job state and structured output |

Anomaly/model endpoints are listed in [anomaly-detection.md](anomaly-detection.md). Request schemas forbid client tenant/actor fields. Server-configured single-tenant development operator authorization is reused. Invalid tokens are rejected, tenant-selection headers are rejected and cross-tenant references cannot be read or processed. This is **not production multi-user RBAC**; later security work must supply production identity/roles. All review/model/configuration/job writes are audited, with existing structured request/correlation logging for reads.

Example (placeholder IDs must be replaced with authorized existing records):

```json
{
  "request_key":"11111111-1111-4111-8111-111111111111",
  "reconciliation_run_id":"22222222-2222-4222-8222-222222222222",
  "verification_run_id":"33333333-3333-4333-8333-333333333333",
  "profile_ids":[]
}
```

Submit to `/trust/evaluate`, retain the 202 job ID, then query `/assessment-jobs/{id}` and `/trust/evaluations`. Repeating the same request key/parameters returns the same durable job; changing parameters with that key is rejected. New request keys create historical evaluations. To register a provider profile, POST an assessment configuration with kind `completeness`, a version/source and a CompletenessProfile definition; then select its UUID in `profile_ids`.

## Execution, limits and recovery

```bash
docker compose up -d --build --wait
# Already configured as Compose assessor; standalone equivalent:
cd backend
python -m app.ingestion.worker assessment
```

Trust, quality, detection, baseline calculation, model training, model evaluation and prediction run through the shared PostgreSQL queue. Redis is not required for their durability. The worker uses the existing tenant advisory lock and row lock, skipping busy tenants. Atomic result transactions make retries/process termination safe: partial results roll back, queued work remains recoverable. Temporary dependency errors use existing bounded exponential backoff/jitter. Permanent validation errors and exhausted retries preserve the snapshot with a safe terminal error code. Model subprocesses have a timeout, one library computation thread and JSON-only IPC.

Defaults: max10000 source records per bounded query, max100000 emitted results/checks, max100000 operational buckets, max50MiB source snapshot, max10000 pending jobs, poll batch100, max5 attempts, model timeout60 seconds. Source-budget/snapshot errors reject submission; result-budget/time errors cannot produce a successful evaluation. Large jobs execute atomically, with queued/completed/failed status rather than live incremental progress. Remediation uses a new request key/policy or smaller scope; historical failed jobs are retained.

## Verification, performance and limitations

See [Stage 7 completion report](runbooks/stage-7-verification.md), [measured metrics](project-metrics.md), [raw benchmark report](../reports/benchmarks/trust-engine.md), [labelled synthetic fixtures](../datasets/synthetic/trust-engine/golden.json) and the [implementation plan](stage-7-implementation-plan.md). Measurements distinguish pure functions from persistence/API latency. Synthetic scores and anomaly labels are not real provider reliability, fraud accuracy, production readiness or compliance certification.

Current sources lack real provider API failure/synchronization telemetry and explicit merchant/account attributes. Those fields are marked unavailable; transaction/order references are not fabricated into merchant/account identities. Grouping uses existing tenant/provider/currency/event type and an explicit unknown-account population; registering an unsupported account-specific model is rejected. Historical raw evidence remains traceable through IDs/hashes, without expanding credential/PII exposure. Stage 8, live provider adapters, MCP, AI, dashboard redesign, financial mutations and automated fraud/account-blocking decisions are out of scope.
