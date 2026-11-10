# Stage 6 implementation plan

## Existing architecture and inspection

Stages 1–5 use FastAPI/Pydantic, SQLAlchemy 2, PostgreSQL, Alembic, immutable source/canonical evidence, tenant-scoped development authorization, and PostgreSQL-backed background jobs through the Stage 3 worker entry point. Redis is an optional ingestion notification channel. Stage 5 snapshots explicit Stage 4 events and writes conserved allocations, candidate evidence, discrepancies and auditable reviews.

Existing financial models: FinancialEvent (exact NUMERIC/original amount/BIGINT minor units/currency exponent), SettlementBatch and SettlementEventAllocation, Payout and PayoutAllocation, LedgerJournal/LedgerEntry, MatchGroup/MatchGroupEvent/MatchAllocation, ReconciliationRun/Execution, CurrencyMetadata, NormalizationAttempt and Discrepancy/occurrences/AuditEvent.

## Missing capabilities

There is no financial integrity engine. Settlement rows lack explicit chargeback/reserve/reversal component values and source-document links; absent values must remain unknown rather than default to zero. Journals lack posting status and reversal links. Fee/reserve schedules, effective dates, rounding rules and immutable financial verification history are absent. Stage 5 `verified` denotes a matching relationship, not verified financial arithmetic.

## Database changes

Add nullable source-document and additional component fields to existing settlements, nullable source-document/payout-adjustment evidence to payouts, and posting/reversal/source-financial-event links to existing journals/lines. Extend settlement allocation component choices without weakening conservation. Add only versioned verification-policy, fee-policy, verification-run, check-result and discrepancy-occurrence/evidence tables; reuse existing financial, ledger, reserve event, currency and discrepancy entities. Preserve all prior migrations and immutable source rows. Existing rows gain unknown nullable fields, never invented zeros/completion.

## Verification architecture

An authorized request pins a bounded tenant-scoped snapshot of a completed reconciliation run, its current match groups/allocations, selected settlement/payout/journal records, lifecycle parents/siblings, normalized identifiers, fee schedules and currency metadata. Explicit snapshot revisions permit re-verification when out-of-order evidence arrives. Background execution evaluates pure independently testable rules and atomically persists check results, overall status, discrepancies and audit. No original financial records or match decisions are edited.

Domains: amounts/currency; documented signed gross-to-net equation; exact fee/tax/reserve calculations; refunds and distinct reversals; reserve movement balances; source-backed settlement component coverage/periods; payout allocations/adjustments/status; journal balance/accounts/source/reversals/duplicates; Stage 5/native allocation conservation. Decimal contexts and explicit rounding are mandatory; unknown source data/rules block financial verification. Verification scope is explicit; a settlement/ledger-only report never promotes an entire reconciliation run to financially verified.

## API changes

Implement the requested financial-integrity run/result/summary, settlement, payout, ledger, fee-policy/rule and financial discrepancy endpoints. Reuse the existing opt-in tenant-scoped operator authorization and consistent errors. Extend the existing worker with financial-integrity mode; bounded retries and atomic transactions follow Stage 5. Expose financial verification status separately from matching status.

## Testing strategy

Run the Stage 1–5 baseline first. Add at least 30 labelled synthetic golden scenarios with expected calculations, statuses, discrepancy codes and evidence; exact monetary/currency/rounding properties; lifecycle and reserve graph checks; real PostgreSQL snapshot/idempotency/tenant/immutability/concurrency/retry tests; clean migration and existing regressions. Invalid native journals/allocations already rejected by PostgreSQL are tested both at the pure rule layer and as database rejection cases, never inserted by disabling safeguards.

Benchmark reproducible synthetic financial-verification snapshots at 1k/10k events, and 100k only if resources support it. Record repetitions, phase/total timings, throughput, memory, raw outputs, environment, source revision/dirtiness and real database query measurements separately. Export JSON/CSV/Markdown under reports/benchmarks; do not extrapolate these measurements to live provider or end-to-end ingestion performance.

Stop after Stage 6. No trust/anomaly/provider API/MCP/AI/dashboard/payment-execution work is included.
