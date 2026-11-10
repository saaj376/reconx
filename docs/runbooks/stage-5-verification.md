# Stage 5 implementation and completion report

Verified 2026-11-10. No Stage 6 implementation was started.

## Implemented features

Stage 5 adds deterministic matching of explicit Stage 4 canonical FinancialEvents within the existing ReconX application. It reuses the existing immutable ReconciliationRun, input manifest, MatchGroup, members, Discrepancy and AuditEvent architecture. It does not replace ingestion, normalization, persistence, the API authorization boundary or the frontend.

Completed capabilities:

| Strategy / workflow | Implemented behavior |
| --- | --- |
| Exact reference | Typed provider namespaces, explicit guaranteed cross-provider bridges and existing payment anchors; hard constraints remain authoritative |
| Composite | Configurable business-field tuple, provider pairs, exact currency, explicit minor-unit tolerance and time windows; automatic acceptance requires declared business-key uniqueness |
| Temporal | UTC event times, integer microsecond differences, original timestamp/offset/semantics evidence; no time-only matches |
| Partial | Explicit strong relationship and policy permission; exact minor-unit allocations and remaining balances |
| Batch / many-to-many | Declared shared batch identity, bounded component validation, full group membership and conserved pair distribution; no unrestricted subset search |
| Ambiguity / review | Mutual uniqueness, duplicated stable identity detection, conflicting sibling protection, accept/reject/defer with trusted reviewer, comments, timestamp and immutable history |

Every input receives matched, partially_matched, unmatched, ambiguous, conflict, pending_review or excluded classification. Candidates preserve rule/version, individual comparison dimensions, exact differences, constraint results, proposed allocation plan and explanation. Scores never override a hard constraint or break an ambiguous tie.

Allocation conservation is enforced by PostgreSQL independently of the service. Cross-tenant/cross-currency foreign keys, fixed candidate plans, group membership, deferred conservation and global event-capacity checks remain effective across runs and policies. The allocation_scope field labels purpose; it cannot reset an event's balance.

Repeated creation/execution/review is idempotent. Immutable request/snapshot hashes and policy versions preserve reproducibility. Operators can deliberately request a fresh snapshot with snapshot_revision. Stale available balances produce explicit live_capacity conflicts with both frozen and current values, rather than forced allocation. Discrepancies are deduplicated and linked to every detecting run through occurrence records.

The existing Stage 3 worker entry point now supports reconciliation mode, reusing PostgreSQL durability, bounded backoff/jitter and dependency handling. Bounded polling skips busy tenant locks. All effects of a bounded run commit atomically; rollback leaves no partial groups/allocations/results. Terminal worker failures can be requeued through authorized execution.

## Files and database migration

New implementation files:

```text
backend/app/reconciliation/
  contracts.py       Versioned policy, bridges, snapshot and request schemas
  candidates.py      Bounded namespace/composite blocking
  rules.py           Exact/composite/temporal rules and independent hard constraints
  engine.py          Deterministic graph classification and pool allocation
  service.py         Snapshots, groups, capacities, discrepancies and review transactions
  worker.py          Durable run execution and bounded retry recovery
backend/app/models/matching.py
backend/app/schemas/matching.py
backend/app/api/matching.py
backend/migrations/versions/0009_matching.py
backend/tests/test_reconciliation.py
datasets/synthetic/reconciliation/golden.json
datasets/synthetic/reconciliation/README.md
docs/reconciliation-engine.md
docs/runbooks/stage-5-verification.md
```

Modified files:

- `.env.example`, `docker-compose.yml`: pending/retry/poll limits and reconciler service using the existing worker CLI.
- `backend/app/ingestion/worker.py`: reconciliation mode; existing ingestion modes retained.
- `backend/app/core/config.py`: validated reconciliation limits.
- `backend/app/models/__init__.py`, `models/discrepancy.py`: register additions and extend existing discrepancies without duplicating the entity.
- `backend/app/api/router.py`, `api/entities.py`: protected matching routes; preserve legacy supplied-evidence POST/PATCH routes while avoiding duplicate GET definitions/OpenAPI conflicts.
- `backend/app/schemas/system.py`: report deterministic_reconciliation stage.
- `backend/tests/test_canonical.py`: expected metadata/table counts updated; all original financial/tenant/audit/migration assertions retained.
- `README.md`, reconciliation package README, system architecture and canonical ER documentation/standalone Mermaid: setup, contracts and relationships.

Migration **0009_matching** adds seven tables: matching_policy_versions, reconciliation_executions, match_candidates, reconciliation_results, match_allocations, matching_review_decisions and reconciliation_issue_occurrences. It adds backward-compatible optional type/rule/deduplication fields and defaulted immutable evidence to Discrepancy. Existing run/group/member models are reused. No earlier migration is modified. There are now 41 modeled tables plus Alembic's version table.

Fresh upgrades, disposable-schema downgrade/upgrade, ORM/schema agreement and required-field/tenant constraints passed. New evidence and decision tables are append-only; mutable execution inputs remain protected. Original raw/canonical evidence is unchanged.

## API endpoints

All endpoints use `/api/v1`, the existing development operator bearer token, server-side tenant scope and consistent error envelopes. Collections are paginated; relevant status/type/run/provider-policy selection filters and allowlisted sorting are implemented.

| Method | Path |
| --- | --- |
| POST / GET | `/reconciliation/runs` |
| GET | `/reconciliation/runs/{run_id}` |
| POST | `/reconciliation/runs/{run_id}/execute` |
| GET | `/reconciliation/runs/{run_id}/summary` |
| GET | `/reconciliation/runs/{run_id}/results` |
| GET | `/reconciliation/runs/{run_id}/candidates` |
| GET | `/match-groups` |
| GET | `/match-groups/{match_group_id}` |
| GET | `/match-groups/{match_group_id}/evidence` |
| GET | `/reconciliation/unmatched` |
| GET | `/reconciliation/ambiguous` |
| GET | `/reconciliation/conflicts` |
| GET | `/discrepancies` |
| GET | `/discrepancies/{discrepancy_id}` |
| POST | `/discrepancies/{discrepancy_id}/resolve` |
| GET | `/reviews/pending` |
| GET | `/reviews/{candidate_id}` |
| GET | `/reviews/{candidate_id}/history` |
| POST | `/reviews/{candidate_id}/accept` |
| POST | `/reviews/{candidate_id}/reject` |
| POST | `/reviews/{candidate_id}/defer` |

Review requests contain only request_key and comments; no arbitrary amount/currency/tenant/source edits are accepted. Legacy Stage 2 supplied-evidence routes remain compatible. The [engine guide](../reconciliation-engine.md) documents full schemas, examples, matching assumptions, execution semantics, complexity and limitations.

## Executed test results

| Verification | Result |
| --- | --- |
| Full Stage 1–5 backend suite, real PostgreSQL/Redis enabled | **327 passed**, 0 skipped, 1 deprecation warning; 25.93 seconds |
| Stage 5 tests in the final full suite | **56 passed**, including the signed-BIGINT boundary regression |
| Focused Stage 5 verification before the final boundary case | **55 passed**, 0 skipped; 5.01 seconds |
| Synthetic golden dataset | **23 scenarios passed**, with identical outputs under reversed input order |
| PostgreSQL golden integration cases | 16 representative stored scenarios passed, plus dedicated concurrency/review/failure/authorization checks |
| Generated allocation conservation properties | **343 exact amount combinations passed** within one exhaustive property test |
| Frontend tests | **11 passed** in 2 files |
| TypeScript / production Vite build | Passed |
| Clean migration upgrade/downgrade/upgrade and schema comparison | Passed in full backend suite |
| Running-stack `alembic check` | No new upgrade operations detected |
| `docker compose up -d --build --wait` | Passed; migration exited 0; reconciler and existing background services running |
| `git diff --check` | Passed |
| Real background ingestion → normalization → reconciliation smoke | Passed |

Integration command, from backend:

```bash
.venv/bin/python -c 'from dotenv import load_dotenv; load_dotenv("../.env", override=True); import os; os.environ["RUN_DB_TESTS"]="1"; import pytest; raise SystemExit(pytest.main(["-q","--tb=short"]))'
```

The full run includes all Stage 1–4 tests, expanded required-field checks for the new tables, and all 56 Stage 5 tests. The final full rerun also verifies the minimum signed-BIGINT boundary: its original signed amount is preserved, but its unrepresentable positive allocation magnitude is excluded with zero allocation-eligible units rather than overflowing a result column. The focused rerun verified exact live-versus-snapshot evidence on stale conflicts. No tests were skipped, disabled or weakened to obtain these results.

Hypothesis is not installed in this environment. Exact generated/exhaustive property checks require no new dependency. The remaining warning is Starlette's httpx TestClient deprecation notice. Docker's absent buildx warning did not prevent the classic builder from successfully building the stack.

The first incremental regression run exposed the expected outdated table count (34 versus 41); the metadata expectations were updated while keeping the original integrity assertions. Subsequent full PostgreSQL regressions passed. No unresolved test failure remains.

## Financial safety, determinism and reliability evidence

- Exact, composite, temporal, partial/refund, split capture, settlement/payout and many-to-many cases pass under explicit policies.
- Reversals cannot be ordinary captures; reference scores cannot override lifecycle/currency/tenant/amount/time failures.
- Same amounts without appropriate identifiers do not produce automatic matches. Ambiguous and duplicate candidate graphs remain ambiguous.
- No binary floating-point monetary arithmetic occurs; input contracts require exact integer minor units and normalization-established exponents.
- Every generated pool allocation conserves both sides and never exceeds an endpoint's available amount.
- The minimum signed-BIGINT amount remains unchanged in canonical evidence and is safely excluded when its positive magnitude cannot fit the existing allocation representation.
- The direct SQL over-allocation test constructs a second valid frozen candidate/group, bypasses the service, and receives the database's Source allocation exceeds remaining capacity error.
- Global capacity remains consumed even under another policy/purpose label. Exhausted records are excluded on a fresh run.
- Four concurrent identical creation requests produce one run; concurrent same-run workers produce one allocation set.
- Different concurrent snapshots cannot consume the same capacity twice; the later stale snapshot records explicit conflict evidence.
- A failure injected after all results/groups/allocations were flushed rolls the entire transaction back. Retry and simulated process shutdown/restart create one eventual allocation set.
- Retry exhaustion marks the execution failed with a safe code and audit; authorized requeue completes safely.
- Busy tenant locks are skipped rather than blocking all worker replicas.
- Snapshot/policy/candidate/allocation mutations fail database guards. Recomputed pure proposal hashes match stored run evidence.
- Human acceptance is append-only and idempotent. Competing acceptance cannot reuse consumed capacity. Hard-conflict candidates cannot be approved.
- Cross-tenant run creation/reads remain scoped or return 404. Review bodies cannot carry edited financial properties.
- Repeated detection reuses one discrepancy with separate run occurrences; historical matching/review evidence remains available.

## End-to-end running-stack smoke

FastAPI TestClient issued authorized requests against real PostgreSQL/Redis while the **separate running Compose ingestion, normalization and reconciliation workers** processed them. Processing functions were not called directly by the smoke harness.

Five clearly synthetic observations entered Stage 3 and normalized through Stage 4. One provider/ledger pair shared an explicitly guaranteed transaction namespace and differed by 60 seconds. The other source had two plausible duplicate-identity ledger candidates.

Initial Stage 5 results were **2 matched and 3 ambiguous**, with a temporal rule and exact 60,000,000-microsecond evidence for the first pair. Authorized review accepted one ambiguous pair; repeating that review reused the same decision. A competing acceptance returned 422 because its source capacity was already consumed. Re-executing the completed run remained completed without another allocation.

Final assertions: **5 unchanged raw events, 5 canonical events, 2 pair allocations totaling 300 minor units, and 2 match groups**. No financial event was fabricated by reconciliation. The labeled synthetic tenant `6ba4afc0-e96a-436d-8993-ed710a9cc50a` was retained in the isolated development database as audit evidence.

The smoke is an API-in-process / real-background-process test, not an external-network webhook, browser dashboard or production failover certification. Local API/frontend remain available at localhost:8000/docs and localhost:5173; PostgreSQL/Redis retain the isolated development ports 5433/6380. No production credentials or financial data were used. Operational access in the default running API remains disabled until the existing development credentials are configured; smoke credentials existed only in process memory.

## Known limitations and outstanding issues

No critical Stage 5 acceptance failure or failing test remains. Material supported-scope limits:

1. Inputs are explicit Stage 4 canonical event IDs. Native settlement, payout and ledger evidence needs a reviewed Stage 4 representation; Stage 5 does not invent wrappers, net amounts or balancing entries.
2. Batch matching requires an explicitly guaranteed shared pool identity and bounded component. Arbitrary subset/combinatorial search is not supported. Pool waterfall edges represent conserved allocation, not inferred individual transaction identity.
3. Unknown precision, unsupported magnitude and invalid/unusable lifecycle states do not allocate. No inferred currency conversion, rounding or monetary tolerance exists beyond explicit integer policy tolerance.
4. Pure proposals are reproducible from the pinned snapshot/policy. Live commit eligibility also checks prior committed allocations; stale snapshots become auditable conflicts, not re-applicable claims. Fresh balances require snapshot_revision. Global capacity is not reusable for another comparison purpose.
5. Existing Stage 2 runs remain immutable recorded snapshots; use Stage 5 execution endpoints for actual status/progress. Atomic bounded runs expose queued→complete progress, not partially committed financial results.
6. Initial results/hashes remain immutable after review. Effective API fields and append-only group/review history show current reviewed allocations; original summary statistics describe the initial execution.
7. Rules/policies are deterministic and versioned, but provider namespace/business-key guarantees are operator declarations. Production policy approval, multi-user RBAC/RLS, retention, throughput/load tuning and per-replica monitoring remain deployment work beyond the current development access boundary.
8. Fault tests exercise real transactions with deterministic injected failures; physical host/network/production disaster-recovery certification was not performed. The frontend remains its original shell as requested; no full dashboard was added.

All six requested matching capabilities are implemented within these explicit limits, allocation/tenant/currency invariants pass, every persisted decision is traceable, review is auditable, background execution and safe retries work, golden fixtures pass, migration checks pass, and Stage 1–4 regressions remain intact.

**Stage 5 is complete for the documented contracts. Stop here. Stage 6 financial integrity and settlement verification remains unimplemented and requires explicit approval.**
