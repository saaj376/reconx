# Financial integrity and settlement verification — Stage 6

ReconX verifies pinned financial evidence using exact arithmetic and independently testable deterministic rules. Stage 5 establishes matching relationships; Stage 6 establishes whether the selected financial relationships have sufficient consistent evidence. Neither stage moves money, modifies source records, or approves financial operations.

## Architecture and persistence

```mermaid
flowchart TD
    R[Completed reconciliation run and groups] --> S[Tenant-authorized bounded snapshot]
    F[Canonical events and normalized references] --> S
    N[Native settlements, payouts, journal lines] --> S
    P[Versioned equation, fee policies, currency metadata] --> S
    S --> Q[(Durable PostgreSQL verification queue)]
    Q --> W[Stage 3 worker: financial-integrity mode]
    W --> C[Currency and source precision]
    C --> A[Allocation conservation]
    A --> L[Lifecycle and reserves]
    L --> FT[Fee and tax schedules]
    FT --> SP[Settlement and payout verification]
    SP --> J[Double-entry ledger validation]
    J --> D[Explicit overall decision]
    D --> E[(Atomic checks, evidence, discrepancies, audit)]
```

`service.snapshot_sources` takes the same tenant advisory lock as reconciliation and pins the current source evidence. Explicit inputs are authorized using composite tenant relationships. Native settlement/payout allocation closures, lifecycle parents/siblings, normalization references and related journals are loaded within bounded limits. Source financial revisions of the same raw event are not automatically summed: explicitly declared revisions take precedence; ambiguous contextual revisions produce incomplete-evidence checks. New request keys create new historical reports; the same request key and parameters returns the existing run, and conflicting parameters are rejected.

The five added tables are `financial_verification_policies`, `fee_policies`, `financial_verification_runs`, `financial_verification_results`, and `financial_discrepancy_evidence`. They reuse existing settlements, payouts, journals, currency metadata, raw/canonical events, match allocations, discrepancy records and audit. Verification inputs, policies, checks and evidence are protected against updates/deletes/truncation. Run execution fields can change; pinned inputs cannot. The schema has 46 application entities, with Alembic's version table separate.

Forward migration `0010_financial_integrity` adds nullable raw statement links and reversal/reserve component amounts to settlements, nullable raw/adjustment/reversal fields to payouts, journal posting/reversal fields and line-to-financial-event links. Legacy journals default to `recorded`, not `completed`. Unknown historical components remain NULL. Tenant/provider/currency consistency guards supplement existing immutable evidence and allocation constraints. Previous migrations remain unchanged. Rollback is for disposable databases; evidence-bearing deployments require a forward correction.

## Exact money, currency and rounding

Source `original_amount` and currency remain immutable. FinancialEvent retains its Stage 2 exact NUMERIC amount, integer BIGINT minor units and exponent. Financial arithmetic uses integers or Decimal, never binary floats. Rate inputs must be decimal strings/Decimal. NaN, infinities, nonintegral minor units, invalid signs, unsupported precision and signed BIGINT overflow fail closed. Adjustments may carry signs; this financial model treats other event values as nonnegative magnitudes with direction determined by event type.

Currency metadata reuses Stage 4's versioned ISO subset: USD/EUR/GBP/INR/CHF/CAD/AUD/JPY/KRW/KWD/BHD/OMR/TND. It covers zero, two and three decimal places; unsupported currencies or mismatched exponents cannot verify. Snapshot metadata records version and source. This is not a complete historical ISO catalogue; no effective date is invented. Source-normalization precision is validated again, and unvalidated, unfinished or failed financial observations cannot establish completed effects.

Fee calculations use an isolated Decimal context of precision 250 and supported rate precision up to 60 digits. Every rate, base, band, clamp and output is recorded. `EXACT` rejects fractional minor units. Explicit policies may use ROUND_HALF_EVEN, ROUND_HALF_UP, ROUND_DOWN or ROUND_UP, recording the unrounded value and rounding delta. Net amounts and allocations are integer minor units without silent rounding. Check table NUMERIC fields are `expected_amount`, `observed_amount`, `difference`; `amount_unit=minor` explicitly states their denomination, and JSON responses serialize decimal values as strings.

## Gross-to-net equation

The default **illustrative synthetic** model is:

```text
net = gross - fee - tax - refund - capture_reversal + refund_reversal
      - chargeback + chargeback_reversal - reserve + reserve_release
      - reserve_adjustment + adjustment
```

Every named component must have an explicit amount, including explicit zeros. A missing amount never becomes zero. Versioned VerificationPolicy supplies all signs, provenance, source kind and an explicit minor-unit tolerance (default 0). This is not a PayPal/Visa fee or settlement policy. Documented provider/product rules must be entered and versioned by an authorized operator before making provider-specific claims.

Example: gross 1000, fee 30, tax 3, all other components explicitly 0 gives net 967 minor units (USD 9.67). An observed net of 968 fails with NET_SETTLEMENT_MISMATCH. The [synthetic dataset](../datasets/synthetic/financial-integrity/golden.json) includes exact inputs, expected calculations, classifications, issue codes and required evidence for 30 scenarios.

Statement source IDs/status, currency, gross event period, canonical event type, each component's allocations and aggregate source capacity are checked independently. A correct equation with missing allocated source coverage remains partially verified. A partial settlement preserves the outstanding event amount rather than pretending the full event settled. Multiple statements and settlement allocations are supported; no unrestricted combination search is performed.

## Fee, tax and reserve schedules

FeeDefinition contains provider, applicable event types, currency/exponent, immutable rule ID/version, effective start/end (end exclusive), configuration status, source and rounding. Models: fixed, percentage, fixed+percentage, tiered progressive or volume, minimum, maximum, provider-reported. Tier interpretation must be explicit. Rates are fractions: `0.025` means 2.5%. Min/max clamps apply before explicit rounding. Exactly one active applicable policy must exist; no policy, overlapping policies or provider-reported fee alone is NOT_VERIFIABLE. A reported fee cannot independently prove its own correctness.

Processing fee events point to their transaction base; fee-tax events point to the actual fee base. Reserve schedules use explicitly applicable transaction bases. Observed amounts come from independent canonical fee/tax/reserve events. Only an explicit source-backed statement zero may establish a missing fee observation as zero. A documented fee-provider scope prevents mirrored ledger observations from being priced as extra transactions. It does not remove those observations from currency or allocation checks.

## Lifecycle and reserves

Provider-scoped original identifiers or explicit canonical parent links resolve parents. Different providers' identical strings are not universal identities. Unsupported, missing or ambiguous parents do not pass. Event-time chronology uses normalized aware timestamps and a configured clock allowance, independent of ingestion order.

Authorization/capture/reversal, refund/refund reversal and chargeback/chargeback reversal remain distinct. Individual movements and cumulative movements are bounded by original capacity. A capture's used capacity includes capture reversals plus refunds and chargebacks net of their explicitly linked reversals. Duplicate stable refund/reversal identities fail. Late evidence requires a new pinned verification report; an old snapshot does not silently change.

Reserve events are existing canonical events, not a parallel balance ledger. Creation plus signed parent-linked reserve adjustments minus ordered releases yields an explicit remaining balance and movement history. Over-release fails; missing creation or currency incompatibility cannot pass. Percentage/fixed reserve creation can use versioned reserve schedules. No real provider reserve policy is supplied.

## Payout verification

Payout amount is compared with associated settlement allocations plus an explicitly documented payout adjustment; NULL adjustment is unknown. Settlement/provider/currency/exponent, positive allocations, source document, reference, destination, completed status and dates are validated. Missing/partial payouts leave explicit outstanding balances; overpayment, duplicate references and price differences generate issues. Many settlements per payout and many payouts per settlement are supported through existing native allocations.

Payout reversal checks require the compatible original payout and bounded amount. A source marked reversed cannot establish completed disbursement. Bank-return/re-settlement accounting requires additional source evidence and remains NOT_VERIFIABLE where missing. No result asserts arrival in a bank account.

## Double-entry ledger and allocations

Completed internal journals must have at least two lines and exact debit/credit equality within one currency. Each line has one positive side, a documented account in the pinned chart, source reference and compatible dimensions. Reversal journal account movements must exactly mirror the original. Identical source-backed postings under different identities are detected. Legacy/incomplete journals do not pass; provider transaction lists are never assumed to be an internal accounting ledger. Existing PostgreSQL guards reject unbalanced persisted journals; pure engine tests also exercise malformed imported snapshots without disabling database safeguards.

Stage 5 allocations retain global endpoint caps, positive quantities, direction, currency/tenant consistency and duplicate-effect checks. Member totals must equal group allocations. Native settlement source capacities and settlement-to-payout conservation are checked separately. Tolerance never permits over-allocation or an unbalanced journal. Verification has no write path to allocations, ledger postings or financial source amounts. Snapshot creation serializes with tenant-scoped reconciliation writers and locks mutable native allocation endpoints in the established order.

## Rules and classifications

There are 24 named rule families across the 12 required categories. `GET /financial-integrity/rules` exposes IDs, versions, category, description and applicability. Generic rule applicability lists are empty to denote generic checks; fee applicability is explicitly stored in FeeDefinition. Rule logic is ordinary testable Python, not opaque configuration code. Every check records rule/version, status, code, severity, explanation, native/canonical references, exact expected/observed/difference where applicable, evidence and timestamp.

| Overall status | Explicit decision |
| --- | --- |
| VERIFIED | Every required check passed with available evidence |
| VERIFIED_WITH_WARNINGS | Required checks passed; configured monetary tolerance was used |
| FAILED | At least one required invariant failed |
| PARTIALLY_VERIFIED | Some checks passed, others lack required evidence |
| NOT_VERIFIABLE | No sufficient passing financial relationship was established |
| PENDING | Durable job has not completed |

```mermaid
flowchart TD
    Checks[Required check results] --> F{Any failed?}
    F -->|yes| Failed[FAILED]
    F -->|no| Missing{Missing or unsupported evidence?}
    Missing -->|yes| Some{Some passed?}
    Some -->|yes| Partial[PARTIALLY_VERIFIED]
    Some -->|no| Unknown[NOT_VERIFIABLE]
    Missing -->|no| W{Warnings?}
    W -->|yes| Warn[VERIFIED_WITH_WARNINGS]
    W -->|no, required passes exist| Pass[VERIFIED]
```

Stage 5 `match_status=verified` is retained for compatibility and explicitly described as `matching_semantics=relationship_only`. Match group/run views expose a separate latest **full reconciliation scope** `financial_verification_status`. Ledger-only or settlement-only reports cannot certify the entire reconciliation run. This is verification of a declared snapshot, not future activity or completeness of an entire provider account.

## Discrepancies and audit

Failed and unsupported required checks reuse Stage 5 Discrepancy, with precise types such as NET_SETTLEMENT_MISMATCH, FEE_MISMATCH, FEE_TAX_MISMATCH, OVER_REFUND, DUPLICATE_REFUND, RESERVE_RELEASE_MISMATCH, PAYOUT_MISMATCH, MISSING_PAYOUT, LEDGER_UNBALANCED, DUPLICATE_LEDGER_POSTING, ALLOCATION_OVERFLOW, CURRENCY_INTEGRITY_FAILURE and INCOMPLETE_FINANCIAL_EVIDENCE. Source rule/version, expected/observed/difference/currency and references are retained on the immutable check and linked occurrence.

A stable key based on policy, rule, related records and evidence deduplicates canonical issues across reports. Each verification still gets a new immutable FinancialDiscrepancyEvidence link. Previous evidence is never deleted when a later mapping/rule fixes an issue. Existing Stage 5 discrepancy resolution remains an auditable operator workflow and does not make failed arithmetic pass. Queue/execution/failure actions use the existing audit service and safe error codes; logs avoid raw payloads, secrets and dependency exception messages.

## APIs and authorization

All paths below are under `/api/v1`. They reuse the existing opt-in single-tenant development operator bearer authorization. The tenant is server configured; X-Tenant-ID is rejected. Cross-tenant IDs return 404. This is local/test authorization, **not production RBAC or pilot approval**. Fee creation is an operator action under the same existing development capability. Production identity/RBAC is deferred to Stage 12.

| Method | Path |
| --- | --- |
| POST | /financial-integrity/verify |
| GET | /financial-integrity/runs |
| GET | /financial-integrity/runs/{run_id} |
| GET | /financial-integrity/runs/{run_id}/results |
| GET | /financial-integrity/runs/{run_id}/summary |
| POST | /settlements/{settlement_id}/verify |
| GET | /settlements/{settlement_id}/verification |
| POST | /payouts/{payout_id}/verify |
| GET | /payouts/{payout_id}/verification |
| POST | /ledger/verify |
| GET | /ledger/verification/{run_id} |
| GET, POST | /financial-integrity/fee-policies |
| GET | /financial-integrity/rules |
| GET | /financial-integrity/rules/{rule_id} |
| GET | /financial-integrity/discrepancies |
| GET | /financial-integrity/discrepancies/{discrepancy_id} |

Collections use `limit` 1–100 (default50), nonnegative offset and deterministic ordering. Run filters: reconciliation_run_id, status, verification_status, scope. Check filters: status, rule_id, category. Fee filters: provider_id, currency, kind. Issue filters: verification_run_id, reconciliation_run_id, code. Financial issue IDs identify immutable verification occurrences; nested `discrepancy.id` identifies the deduplicated Stage 5 issue. All requests use typed Pydantic contracts and existing consistent error responses.

Example request (all IDs must already belong to the authorized tenant):

```json
{
  "request_key": "11111111-1111-4111-8111-111111111111",
  "reconciliation_run_id": "22222222-2222-4222-8222-222222222222",
  "settlement_ids": [], "payout_ids": [], "journal_ids": [], "fee_policy_ids": [],
  "policy": {"name":"synthetic-example","version":"v1","source_kind":"synthetic"}
}
```

POST returns 202 after queue persistence; inspect summary/results to learn the outcome. Source IDs may be auto-discovered through existing explicit relationships, but missing relationships remain incomplete evidence. Specify a chart of accounts/source and fee-provider scope where applicable. Do not put credentials in a request policy or shell history. See Swagger `/docs` for full request/fee definitions.

## Background execution and recovery

```bash
docker compose up -d --build --wait
# Already configured as the financial-verifier Compose service:
cd backend
python -m app.ingestion.worker financial-integrity
```

The PostgreSQL run row is the durable queue; Redis availability is not required for Stage 6 correctness. The existing worker entry point and dependency handling are reused; Stage 6 has no separate Redis worker-heartbeat metric. Tenant advisory locks and row locks prevent simultaneous execution. All checks, issues, links, audit and final state commit in one transaction. Process death rolls back, leaving queued work recoverable. Transient failures use bounded exponential backoff with jitter from Stage 3; exhausted/permanent failures preserve the snapshot as failed/NOT_VERIFIABLE. Error strings are sanitized. A new authorized request key creates a new report after remediation; no destructive reset/replay endpoint is added.

Limits: FINANCIAL_VERIFICATION_MAX_PENDING=10000, FINANCIAL_VERIFICATION_POLL_BATCH=100, FINANCIAL_VERIFICATION_MAX_ATTEMPTS=5. Default snapshot budget10000 source records, configurable up to200000. Native/lifecycle graph discovery has bounded iterations and fails closed on truncation. A worker holds one tenant for one atomic report; very large database-persisted reports require deliberate sizing, not unrestricted synchronous matching in HTTP. Snapshot retrieval is bounded but occurs during submission; long-running arithmetic and check persistence happen in the worker.

## Tests and benchmarks

Run all PostgreSQL/Redis regression tests as documented in README. `backend/tests/test_financial_integrity.py` covers the 30 golden scenarios, amount boundaries, 200 generated fee-conservation cases, zero/two/three-decimal currencies, every fee model, policy expiry/ambiguity, unsupported data, immutability, API authorization, concurrent idempotency, atomic rollback, shutdown recovery, busy tenants and retry exhaustion. Existing Stage 1–5 tests include native conservation, tenant guards and migration clean upgrade/downgrade/schema comparison.

```bash
backend/.venv/bin/python backend/tests/benchmarks/financial_integrity/runner.py \
  --sizes 1000,10000,100000 --repetitions 3
# Optional read-only query timing against an explicitly synthetic persisted report:
# append --query-run-id <synthetic-verification-run-uuid>
```

The runner exports JSON, CSV and Markdown under reports/benchmarks. Each size runs in a separate process with three measured evaluations, a documented warm-up, generation time excluded, phase timers and Linux process peak RSS. It measures prebuilt synthetic snapshots, **not ingestion or database persistence throughput**. Separate indexed PostgreSQL query timings do not represent HTTP latency. Environment, source hash, git revision/dirtiness, raw repetitions and aggregates are retained. See [metrics](project-metrics.md), [benchmark report](../reports/benchmarks/financial-integrity.md) and [verification report](runbooks/stage-6-verification.md).

## Limits and next steps

No provider fee/reserve schedule or live PayPal/Visa integration is claimed. Historical currency metadata, unsupported provider accounting models, insufficient bank-return evidence and incomplete native journals remain explicitly unverified. Golden fixtures are synthetic. Scope and chart/policy provenance are supplied by the authorized operator and must be reviewed against actual contractual source data. Production RBAC, compliance review, provider authentication, security certification and full workload/load testing are future work. Stage 7, MCP, AI, anomaly detection and financial execution are not implemented here.
