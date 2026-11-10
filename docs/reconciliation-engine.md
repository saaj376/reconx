# Stage 5: Deterministic reconciliation and matching

## Boundary and architecture

Stage 5 compares **explicit, immutable canonical FinancialEvents produced by Stage 4**. It reuses ReconciliationRun, RunInputEvent, MatchGroup, MatchGroupEvent, Discrepancy and AuditEvent. Native SettlementBatch, Payout and LedgerEntry remain source evidence; this engine does not calculate their amounts or invent duplicate canonical wrappers. Normalize their declared observations through Stage 4 first. Stage 2 settlement/payout allocation tables continue their existing purpose and are not treated as Stage 5 pairwise matches.

No AI, embeddings, probability model, fee/net/reserve calculation, accounting validation, anomaly scoring, live provider API, MCP tool, dashboard or money movement is introduced.

```mermaid
flowchart TD
  Events[Explicit Stage 4 canonical event IDs] --> Create[Authorized run creation]
  Create --> Snapshot[Immutable run manifest + normalized provenance + policy + available balances]
  Snapshot --> Queue[Durable reconciliation execution record]
  Queue --> Worker[Existing Stage 3 worker entry point: reconciliation]
  Worker --> Blocking[Bounded reference / composite candidate blocking]
  Blocking --> Rules[Exact / composite / temporal evaluation]
  Rules --> Constraints[Tenant / currency / sign / lifecycle / reference / time constraints]
  Constraints --> Graph[Mutual uniqueness or declared batch component]
  Graph --> Allocation[Exact integer partial / pool allocation plan]
  Allocation --> Capacity[Transactional live capacity revalidation]
  Capacity --> Groups[Existing match groups + members + new pair allocations]
  Graph --> Review[Ambiguous / conflict / pending review]
  Groups --> Results[Immutable per-record results and evidence]
  Review --> Results
  Results --> Issues[Deduplicated discrepancies + per-run occurrences]
  Results --> Audit[Append-only audit trail]
```

A run's existing Stage 2 row is immutable. Mutable execution status/retries/statistics live in ReconciliationExecution rather than weakening the original snapshot guards. Its `reconciliation_run_id` is the public run ID. POST creation snapshots evidence; POST execute only queues work. Matching never runs inside those HTTP handlers.

## Model reuse and migration

Migration `0009_matching` adds seven tables:

| Entity | Purpose |
| --- | --- |
| MatchingPolicyVersion | Immutable tenant/name/version policy definition and SHA-256 |
| ReconciliationExecution | One mutable queue/status record per immutable run; unique request/snapshot hashes |
| MatchCandidate | Immutable source/target sets, rule/version, decision, eligibility, evidence and allocation plan |
| ReconciliationResult | One immutable initial classification and conserved balances per run/input event |
| MatchAllocation | Explicit source/target/candidate/group/run, integer amount, currency/exponent, allocation type and evidence |
| ReviewDecision (`matching_review_decisions`) | Immutable accept/reject/defer history, reviewer, comments, request key and sequence |
| ReconciliationIssueOccurrence | Links recurring discrepancies to each detecting run without duplicating the discrepancy |

Discrepancy gains nullable deduplication_key, discrepancy_type, rule_id/version and an immutable evidence object. Existing category values remain compatible; precise Stage 5 types are additional fields. No prior migration is rewritten. The [canonical ER diagram](architecture/canonical-data-model.mmd) includes these relationships.

All financial/workflow entities have UUID identities, tenant-aware foreign keys and timezone-aware timestamps. Candidate JSON membership is checked against both the frozen input manifest and its left/right dataset roles. Results must reference run input membership. Allocations reference matching currencies/exponents, explicit group membership and frozen eligible candidate plans. Evidence/decisions cannot be updated/deleted/truncated. Mutable execution inputs cannot be rewritten.

## Inputs, selection and normalization revisions

Requests identify source/target datasets by name and event IDs. Either side may be empty to represent missing records, but the combined manifest cannot be empty. Inputs cannot appear on both sides. Tenant scope is resolved from the existing server-side operator authorization; foreign-tenant/unknown IDs return 404.

Selection captures optional UTC date range, provider and currency filters. Excluded inputs remain visible with reasons instead of silently disappearing. Non-Stage-4 observations, invalid/unknown precision, exhausted balances, multiple selected canonical revisions of one raw event, oversized magnitude or filter failures are excluded. Missing timestamps cannot produce a match. Stage 4's original timestamp, offset, semantics, attempt ID and extracted identifiers are copied into the immutable snapshot.

The caller selects canonical revision IDs explicitly. The engine does not silently pick a new revision if mappings change. It also does not reconcile different versions of one raw observation against each other. CanonicalPayment identities are reused only when already explicitly established; none are fabricated.

## Matching policies and identity namespaces

A policy is supplied with authorized run creation, validated by Pydantic and stored immutably by tenant/name/version. Reusing a version with different content fails. The definition pins independent rule version `1` and engine version `matching-1.0.0`; candidate evidence names the rule actually used.

Default rules are conservative:

- Identifiers are compared verbatim: no case-folding, trimming, zero stripping or fabricated universal IDs.
- Same-provider identifiers are comparable only in their own typed namespaces.
- Cross-provider comparison needs an explicit guaranteed ReferenceBridge naming both provider UUIDs, source/target fields and the shared namespace. Equal-looking IDs alone do not prove a relationship.
- An existing identical canonical payment anchor is also reliable explicit evidence.
- Event types must agree unless the policy explicitly declares a compatible source/target pair. Reversal-to-ordinary-event relationships additionally require an explicit parent-reference bridge.
- Composite amount/currency/time alone never generates an automatic match. Composite blocking requires mapped business attributes. Automatic composite matching additionally requires declared business-key uniqueness and explicit provider pairs.
- `allocation_scope` labels the comparison purpose; it does **not** create another balance or reset capacity. Capacity is global per tenant/event across all Stage 5 runs and policies.

Example bridge:

```json
{
  "name": "synthetic-provider-ledger", "version": "v1",
  "allocation_scope": "provider_ledger",
  "bridges": [{
    "source_provider_id": "<provider UUID>", "target_provider_id": "<ledger-source UUID>",
    "source_field": "provider_transaction_id", "target_field": "provider_transaction_id",
    "namespace": "synthetic-merchant-transaction", "guaranteed": true, "batch_identity": false
  }],
  "time_window_seconds": 86400, "amount_tolerance_minor": 0
}
```

Bridges and business-key guarantees are operator-declared mapping contracts, not facts inferred by the engine. Production policy approval/RBAC remains future hardening of the existing development operator boundary.

## Strategies

### Exact reference

Candidate generation indexes reliable provider/field/value namespaces, configured bridges and explicit payment anchors. A pair needs matching reliable identity, exact compatible currency/exponent, permitted event types, valid lifecycle, compatible sign, sufficient availability and time policy. A hard failure is a conflict regardless of reference score.

Example: provider capture `synthetic-tx-1`, USD 100 minor, and ledger capture carrying the guaranteed same ID and amount produce a verified two-member group and one allocation of 100. A second target sharing that ID prevents automatic selection. A shared identity with incompatible financial candidates also blocks automatic acceptance of an otherwise plausible sibling.

### Composite

Composite blocks index the configured field tuple, initially merchant_order_id, with exact amount/currency/type/provider/time checks. The evidence stores compared business fields, matched/failed constraints, amount differences and exact values. Different comparable transaction references are a hard conflict; a composite rule cannot erase them.

Example: two records lack transaction IDs but share an explicitly unique merchant-order key, exact amount/currency/type, declared provider pair and permitted time window. Automatic matching requires `composite_auto_accept=true` and `composite_unique_business_key=true`. Without that guarantee, the unambiguous candidate is pending review rather than silently accepted.

### Temporal

Temporal comparison uses normalized event UTC timestamps, never ingestion or execution proximity. Evidence retains original timestamps, offset/semantics and the exact integer microsecond difference. `exact_window_seconds` defaults to zero; an otherwise reference-qualified pair outside that exact window but inside `time_window_seconds` uses rule `match.temporal`. Outside the configured temporal window is a conflict. Timestamp proximity alone cannot generate or accept a match.

### Partial allocation

Policy `allow_partial` permits a strong explicit relationship to allocate only the available lesser amount, leaving the rest visible. All amounts are positive magnitudes in exact integer minor units; signs and event semantics are checked separately. Unknown precision and unsupported magnitude cannot allocate. An excluded magnitude outside positive BIGINT capacity retains its original signed source amount in the snapshot and has zero allocation-eligible units. No binary floating-point or rounding is used.

Example: capture 100 and refund 20, with an explicit original-capture-to-refund-parent bridge and permitted capture/refund event pair, allocate 20. The capture remains partially matched with 80 remaining; the refund is matched. This establishes the declared relationship, not a refund execution or lifecycle accounting calculation.

A nonzero `amount_tolerance_minor` is explicit policy only. The engine still allocates actual conserved amounts (the minimum), leaving any difference as a remaining balance/discrepancy. Tolerance does not manufacture amounts or make conservation approximate.

### Batch and many-to-many

`allow_batch` requires a shared **declared batch_identity bridge**. The engine forms a bounded connected candidate component, checks a common batch key, every potential distribution edge, currencies/types/time/signs and duplicate stable identities, then compares pool totals. No unrestricted subset-sum or combination search occurs.

Balanced explicit pools can form one-to-many, many-to-one or many-to-many groups. Unbalanced pools need explicit partial permission; otherwise they require review. Stable sorted-ID waterfall distribution records the pair amounts inside a declared pool. It is an allocation representation, **not a claim that the first individual transaction belongs to the first payout**.

Example: explicit pool left [30,70], right [40,60] creates allocations [L1→R1 30, L2→R1 10, L2→R2 60]. Every member and both pool totals conserve exactly. A source pool of 100 against target parts 60+60 allocates at most 100 only when partial allocation was explicitly allowed; the remaining 20 stays visible.

### Ambiguity and review

Ordinary candidate components require mutual uniqueness: one source and one target. Multiple plausible candidates or duplicated stable source/target identities remain ambiguous. Scores do not break ties. A declared pool is the limited exception because the group identity is explicit; individual business identity is not guessed. Oversized/over-budget search returns unresolved states without choosing a truncated winner.

## Candidate budgets and performance

Defaults: 2,000 records per run (configurable to 10,000), 50 candidates per source record (maximum 200), 10,000 total candidates (maximum 100,000), and 100 batch members (maximum 500). Hash indexes block by namespace/reference and composite tuples. Work is approximately O(records + blocked edges), plus bounded Cartesian validation within explicit batch components. Source/target provider pairs and UTC/financial constraints further reject candidates.

A candidate-budget overflow marks eligible run records pending_review and does not accept earlier candidates. No brute-force combinations are attempted. Oversized batch components remain ambiguous. To inspect ungenerated candidates, create a new policy/version with an assessed larger budget; there is no accept-unseen-results endpoint.

Snapshots, normalized provenance and balances are materialized at creation. Execution is one bounded transaction, so progress is queued/zero committed results followed by a complete immutable result set, rather than an unbounded partially committed run. Large workloads must be partitioned into explicit datasets/runs. Admission is globally bounded by `RECONCILIATION_MAX_PENDING`; tenant advisory locks favor correctness over peak throughput. Balance lookup uses indexed event-scoped aggregate queries rather than loading lifetime history.

## Hard constraints and allocation conservation

Hard constraints are evaluated independently of rule score: tenant, currency **and exponent**, type/lifecycle, sign, validation, availability, event time/window, parent references, comparable reference conflict and provider pairs. Failed, cancelled, pending, processing, unknown and merely recorded observations cannot automatically allocate.

Database defenses are independent of the rule score:

1. Composite foreign keys prevent cross-tenant/cross-currency links.
2. READ COMMITTED is required for allocation writes.
3. Tenant advisory locks and event row locks serialize financial capacity checks.
4. Allocation endpoints must be explicit left/right group members and implement an eligible immutable candidate plan.
5. Across **all** Stage 5 runs and scopes, incoming/outgoing allocation magnitudes cannot exceed either event's absolute eligible amount.
6. Deferred checks require every group's member amounts to equal its pairwise allocation totals exactly.
7. Existing Stage 2 per-run member/currency guards remain active.

A direct SQL integration test bypasses the service and confirms over-allocation is rejected. Stage 2 supplied match-group history does not automatically consume the new pair-allocation budget: it has no explicit Stage 5 pairwise relationships. Stage 2 settlement/payout allocation capacities remain separate economic evidence controls.

## Classifications, evidence and deterministic ranking

Initial classifications are matched, partially_matched, unmatched, ambiguous, conflict, pending_review and excluded. Every selected event receives one immutable result with eligible, allocated and remaining amounts and an explicit reason.

Each candidate preserves strategy, rule ID/version, source/target IDs, individual financial/reference/composite/time/lifecycle checks, source values, amount/time differences, score, decision explanation and proposed allocations. Scores are fixed explanatory ranks (100 reliable reference, 60 composite), not probabilities or thresholds that can override constraints. Policy gates, exact tolerance/window thresholds and mutual uniqueness decide acceptance.

Initial results never change after review. Result APIs additionally compute effective classification and balances from committed run allocations and latest review decisions. A reviewed accepted pair can therefore be effectively matched while its original ambiguous state remains auditable.

## Reproducibility, idempotency and concurrent runs

The snapshot pins source/target membership, selected normalization attempts, source facts, available balances, policy definition/hash, engine version and selection filters. Pure `reconcile(snapshot.records, snapshot.policy)` is independent of database timing and input iteration order. Its proposal hash is stored; final persisted result hash additionally reflects transaction-time capacity validation.

Creation is idempotent by request_key and canonical request hash. Repeating the same dataset/policy request reuses the historical run even with a new request key. To explicitly take a fresh balance snapshot, supply a new `snapshot_revision` UUID. This preserves the old run rather than silently reinterpreting it.

Two different snapshots can be created while balances are still available. Before committing allocations, execution rechecks live capacity. A stale snapshot becomes conflict with live_capacity evidence; it is never silently matched against a changed balance. The **proposal remains reproducible**, while allocation commit eligibility necessarily reflects previously committed claims. Historical snapshots can be explained/recomputed, not re-applied to spend capacity again. A new snapshot may exclude exhausted records.

The existing Stage 3 background-worker entry point accepts mode `reconciliation`; Compose adds one reconciler using that entry point. PostgreSQL execution rows are the durable queue, matching the Stage 3 architecture. Its bounded exponential backoff/jitter and dependency handling are reused. A bounded `RECONCILIATION_POLL_BATCH` scan (default 100) skips busy tenant advisory locks, so replicas can serve other tenants without waiting on the first tenant. One process handles one bounded run; scale explicitly with `--scale reconciler=2`. No new broker/application is introduced.

Job/run locks, candidates, groups, pair allocations, results, discrepancies and audit commit together. Process death or commit failure rolls everything back and leaves queued work retryable. Completed jobs are not executed again. Infrastructure failures use safe codes and bounded retries; terminal failures may be requeued through the authorized execute endpoint. Retry audit records remain append-only. Failed runs cannot leave invalid partial allocations.

## Discrepancies and review

Detailed discrepancy types include missing_provider_transaction, missing_internal_ledger_entry, amount_mismatch, currency_mismatch, reference_mismatch, timestamp_mismatch, duplicate_candidate, partial_settlement, partial_payout, unallocated_balance, conflicting_transaction_lifecycle and ambiguous_matching_candidates.

A stable deduplication key includes comparison purpose, source/target IDs, discrepancy type, rule ID and rule version. One Discrepancy holds the first detection and immutable evidence; ReconciliationIssueOccurrence records each detecting run. Repetition does not create another discrepancy row. A resolved issue detected again reopens with an audit entry; intentionally dismissed issues retain that status. Run filtering includes occurrence links as well as first detections.

Reviewers can compare frozen records/evidence, accept an eligible candidate, reject it or defer it as unresolved. Every action records trusted reviewer identity, comments, timestamp, per-candidate sequence and idempotency key. Accepting creates a new immutable group/allocations and rechecks live capacity. It cannot override hard conflicts or change source amounts, currencies, tenants or payloads. An accepted allocation cannot later be silently rejected or edited. Resolve/dismiss endpoints annotate discrepancy lifecycle with comments and audit; they do not establish a financial match.

```mermaid
sequenceDiagram
  participant Operator
  participant API
  participant DB as PostgreSQL
  participant Worker
  Operator->>API: Create run + explicit datasets/policy
  API->>DB: Commit immutable snapshot + recorded execution
  Operator->>API: Execute run
  API->>DB: Queue existing execution
  Worker->>DB: Tenant lock + queued job lock
  Worker->>Worker: Deterministic blocked candidate evaluation
  Worker->>DB: Revalidate capacities; commit groups/results/issues/audit atomically
  Operator->>API: Compare candidate and accept/reject/defer + comments
  API->>DB: New review decision; accepted allocations recheck constraints/capacity
```

## API reference and authorization

All paths use `/api/v1` and the existing opt-in single-tenant development bearer authorization. Requests cannot supply trusted tenant/reviewer identity. Cross-tenant inputs/reads return 404; tenant headers are rejected. Request/response schemas are Pydantic typed; errors retain `{error:{code,message}}`.

| Method | Path | Behavior |
| --- | --- | --- |
| POST | `/reconciliation/runs` | Snapshot explicit event IDs/datasets, filters and versioned policy; 202 execution |
| GET | `/reconciliation/runs` | Paginated executions; status filter; created/start/completion/status sorting |
| GET | `/reconciliation/runs/{id}` | Execution, immutable snapshot and versions |
| POST | `/reconciliation/runs/{id}/execute` | Queue or safely requeue terminal failure; 202 |
| GET | `/reconciliation/runs/{id}/summary` | Status, counts, hashes, retries and execution metadata |
| GET | `/reconciliation/runs/{id}/results` | Paginated initial/effective results; classification filter and sorting |
| GET | `/reconciliation/runs/{id}/candidates` | Paginated immutable evaluations; decision filter |
| GET | `/match-groups` | Existing groups with run/status filters and sorting |
| GET | `/match-groups/{id}` | Existing typed member/group view |
| GET | `/match-groups/{id}/evidence` | Group evidence, candidates and explicit pair allocations |
| GET | `/reconciliation/unmatched` | Paginated initial unmatched results; optional run_id |
| GET | `/reconciliation/ambiguous` | Paginated initial ambiguous results; optional run_id |
| GET | `/reconciliation/conflicts` | Paginated initial conflict results; optional run_id |
| GET | `/discrepancies` | Paginated status/category/type/group/run-occurrence filters and sorting |
| GET | `/discrepancies/{id}` | Immutable detection evidence and current issue status |
| POST | `/discrepancies/{id}/resolve` | resolved/dismissed status + required reviewer comments |
| GET | `/reviews/pending` | Unaccepted, not-currently-rejected candidates; optional run_id |
| GET | `/reviews/{candidate_id}` | Frozen source/target comparison and evidence |
| GET | `/reviews/{candidate_id}/history` | Paginated ordered review history |
| POST | `/reviews/{candidate_id}/accept` | Eligible frozen candidate only; new auditable financial allocation |
| POST | `/reviews/{candidate_id}/reject` | Auditable rejection without source changes |
| POST | `/reviews/{candidate_id}/defer` | Auditable unresolved decision |

Collections use limit 1–100 (default 50), offset and `{items,total,limit,offset}`. Sorting is allowlisted, with deterministic ID tie breaks; descending is explicit. Legacy Stage 2 supplied-evidence POST/PATCH routes remain available without duplicate GET route definitions.

Run example:

```json
{
  "request_key": "<UUID>", "source_dataset": "synthetic_provider", "target_dataset": "synthetic_internal_ledger",
  "source_event_ids": ["<Stage 4 canonical event UUID>"],
  "target_event_ids": ["<Stage 4 canonical event UUID>"],
  "policy": {"name":"synthetic-v1","version":"v1","bridges":[]}
}
```

Supply the appropriate explicit bridge or approved composite contract; the example intentionally does not assume that different providers' references share identity. Review bodies contain only `request_key` and `comments`. No endpoint accepts arbitrary reviewed allocation amounts.

## Operations, fixtures and limitations

Start with `docker compose up -d --build --wait`; the migration service applies 0009 before the reconciler starts. Inspect `docker compose logs reconciler` and protected run summaries. Native execution from backend: `.venv/bin/python -m app.ingestion.worker reconciliation`; add `--once` for one work pass.

The [synthetic golden dataset](../datasets/synthetic/reconciliation/golden.json) contains 23 named scenarios with expected per-record classifications and explicit policy assumptions. It is not provider data. Tests execute the same scenarios in different input orders, exercise real PostgreSQL storage/concurrency, and run generated exact allocation-conservation properties.

Limits: only canonical Stage 4 events are executable inputs; declared native ledger/settlement/payout observations need Stage 4 mapping. No arbitrary subset search, inferred FX, unknown-precision allocation, historical revision selector, per-purpose capacity reset, per-candidate cancellation/reallocation or unbounded synchronous processing is provided. Atomic execution exposes queued→completed progress, not partial financial commits. Production operator RBAC/RLS, throughput tuning, data retention and per-replica monitoring remain future deployment work. Accepting a group verifies a declared reconciliation relationship, not gross/net/fee integrity or payment settlement truth.

See [Stage 5 verification report](runbooks/stage-5-verification.md) for actual executed checks and outstanding issues. Stop after Stage 5; no Stage 6 functionality is included.
