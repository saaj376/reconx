# Stage 10 verification report

Verified 2026-11-16. The bounded LangGraph investigator is implemented and verified with actual
LangGraph, PostgreSQL and official SDK MCP sessions. The initial API-backed model adapter is implemented
and HTTP-contract tested, but **actual external LLM inference is pending model/key configuration**.
No fixture model is used by the production factory. Stage 8 live PayPal acceptance remains pending.
Stage 11 has not been started.

## Delivered and demonstrated

- Eleven logical workflow nodes plus supported human-review interrupt/Command resume.
- Transaction, settlement, fee, duplicate and daily workflows with bounded follow-up.
- Actual MCP discovery, strict allowlisting/argument/output validation and tenant checking. Seven
  read/investigate tools and fixed resources only; all controlled execution/mutation tools excluded.
- Pluggable structured model interface and official OpenAI Responses API adapter, secret settings,
  explicit missing-model/errors, bounded retries/context/output and conservative token reservations.
- Deterministic fact/monetary extraction, source paths/IDs, currencies/precision, separate trust
  dimensions and known rule/engine/policy versions. No investigator monetary arithmetic.
- Confirmed facts/citations validated against persisted MCP responses. Fabricated IDs, changed amounts,
  altered currencies/claims and unknown model citations cannot become confirmed findings.
- PostgreSQL jobs, call journals, events, checkpoints and writes using safe JSON serialization.
  Recovery reuses completed model/tool results. Ownership and worker fencing bind thread state.
- Authenticated asynchronous create/status/report/evidence/events/resume/cancel APIs, submission
  idempotency/admission limits, logical retention expiry, safe errors and append-only audit.
- Private prompts/state excluded from public APIs/logs; implicit LangSmith tracing disabled.
- Five captured synthetic examples and actual fixture evaluation measurements.

## Actual validation results

| Check | Outcome |
| --- | --- |
| Full backend suite, real PostgreSQL/Redis | **597 passed, 9 live PayPal tests skipped**, 91.63 s |
| Final investigator suite after report-diagnostic/provenance/fencing refinements | **21 passed**, 31.515 s |
| Focused report-model timeout check | Passed; explicit FAILED diagnostic report, no confirmed claims |
| Frontend Vitest | **13 passed**, 3 files |
| Frontend TypeScript/Vite build | Passed |
| Development database migration | `0014_investigations` applied |
| `alembic check` | No new upgrade operations detected |
| Fresh migration/downgrade/re-upgrade/metadata checks | Passed in full regression suite |
| Actual Stage 10 STDIO client | Connected to independent Stage 9 process and retrieved scoped data |
| All five graph workflows | Passed with real database/MCP and explicitly fixture-backed model |
| Human review, clarification and resume | Passed; acknowledgment preserves classifications/financial findings |
| Simulated process crash and lease recovery | Passed; completed model/tool journals not duplicated |
| Cancellation and tenant/actor ownership | Passed |
| Fabricated IDs/citations, changed amounts, cross-tenant responses, mutation attempts | Blocked in tests |
| Model auth/rate-limit/outage/invalid-output/budget handling | Contract/workflow checks passed |
| Whitespace check | `git diff --check` passed |

The full regression ran before final report-diagnostic, provenance, freshness and checkpoint-lock
refinements; the final investigator suite reran all Stage 10 workflows/security/client/evaluation cases
on that final code. No existing financial assertions were weakened; canonical metadata counts were
updated for five additive investigation tables. Existing Python/Starlette and transitive LangSmith
asyncio deprecation warnings are recorded, not skipped failures.

Evidence: [full backend JUnit](../../reports/tests/stage-10-backend.xml),
[investigator JUnit](../../reports/tests/stage-10-investigator.xml),
[measured metrics](../../reports/evaluations/stage-10-metrics.json),
[captured synthetic reports](../../reports/evaluations/stage-10-examples.json).

## Measured fixture evaluation

Five workflows use reproducible synthetic financial source semantics from existing regression fixtures,
real LangGraph/MCP/PostgreSQL and deterministic mock model responses. UUIDs belong to disposable test
schemas and differ per run. Token counters are supplied by the fixture model; they are not live API usage.
The metrics artifact is authoritative for the latest run's exact timings/counts.

- Citation coverage: **100%** of 79 reported facts validated against captured MCP source paths.
- Unsupported claim rate in those five generated fixture reports: **0%**. Separate adversarial tests
  demonstrate rejection/qualification rather than claiming this proves real-model accuracy.
- Initial tool-selection match: **5/5**, under fixture intent output, not live natural-language accuracy.
- Completed workflows: **5/5 after test-actor review acknowledgments**.
- Mean logical read calls: **2.6** per workflow; no mutation or controlled execution call.
- Human-review escalation: **5/5** for incomplete/failed synthetic evidence.
- Cost: **unknown/null**; no price or provider bill was fabricated.
- Exact latency and per-case fixture token counters are in the measured JSON.

At least three actual example outputs are provided: settlement, transaction and fee investigations,
plus duplicate/daily cases. They cite original synthetic backend checks and values. The known settlement
variance is produced by the existing financial engine from explicit synthetic components; the investigator
never calculates it. Lack of a fee anomaly is not turned into a universal PayPal fee rule or invented error.
Trust/freshness degradation and absent evidence remain visible. Confirmed observations are not claims
of successful financial verification.

## Security and recovery limits

The investigator inherits local development authentication and Stage 9 STDIO assumptions. It is not a
production multi-user identity/OAuth deployment. Model outputs cannot change actor, tenant or permission
scopes; financial records are retrieved only through MCP. Administrative and financial mutations are absent.
A model request already sent cannot be revoked on cancellation. Unknown in-flight model outcomes fail
explicitly and remain budget-reserved; exactly-once external billing is not claimed. Failed model jobs
require a new authorized investigation after configuration repair, rather than silent unbounded retries.

Reports deliberately use constrained, evidence-rendered statements instead of accepting arbitrary factual
prose from the model. This limits narrative flexibility and causal inference; unsupported causes remain
hypotheses or unknowns. Candidate/date/history coverage is bounded and disclosed. Some MCP sources lack
precision/version/relationship fields; they stay missing rather than being fabricated or repaired through
direct financial SQL.

Retention defaults to logical 30-day access expiry. Physical erasure of immutable history/backups requires
approved database maintenance and is not automatically performed. Operational quotas are local development
budgets, not a distributed SLA. No browser redesign, vector database, external payment mutation, new
financial algorithm, unrestricted agent, Stage 11 or production-readiness claim is included.

## Setup, outstanding live check and file list

Configure `INVESTIGATOR_ENABLED`, `INVESTIGATOR_LLM_PROVIDER`, `INVESTIGATOR_LLM_MODEL`,
`INVESTIGATOR_LLM_API_KEY`, existing authorized `DEV_API_*`, and private `MCP_ACCESS_TOKEN`.
Start the existing worker CLI in `investigation` mode or the Compose `ai-investigator` service.

[Setup/graph/API/guardrail documentation](../ai-investigator.md),
[architecture assessment and plan](../stage-10-implementation-plan.md),
[complete created/modified files](../../reports/stage-10-files.md).

Outstanding: supply an authorized model/key and verify actual external structured model calls under the
configured account/model. No actual LLM call was made and no live-model performance is claimed.
**Stop after Stage 10. Stage 11 requires explicit user approval.**
