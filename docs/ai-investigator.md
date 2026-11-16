# Stage 10 — bounded AI Investigator

The investigator uses LangGraph 1.2.22 (checkpoint contract 4.3.2), the official MCP SDK and existing
ReconX services. No financial engine, provider adapter, MCP server or UI is replaced. Financial data
is retrieved only through MCP; PostgreSQL access in this module is limited to its own jobs, journals,
events and checkpoints. Stage 11 and dashboard redesign have not begun.

## Workflow and financial grounding

The graph has query understanding, planning, tool selection, MCP execution, evidence collection,
validation, financial analysis, evaluation, follow-up, report generation and final validation nodes,
plus a supported LangGraph human-review interrupt. Conditional edges handle clarification, bounded
follow-up, tool/model failures, insufficient/conflicting evidence and completion.

The API model interprets intent and selects known fact IDs for the report. Server-held workflow
plans build typed read-only tool arguments from explicit selectors. Unknown external labels such as
`TXN-2041` require a canonical UUID; UUIDs invented by the model are blocked. Explicit user selectors
cannot be replaced with a broader model-selected workflow. Scope is selection, never authorization.

Available workflows:

- Settlement: settlement health, persisted integrity/source components and related run summary.
- Transaction: explicit lifecycle/matching/integrity context and related reconciliation summary.
- Fee: existing fee integrity checks and anomaly candidates; no universal provider fee assumption.
- Duplicate: existing duplicate checks/candidates, never deletion/merging/reversal.
- Daily: UTC settlement health, provider status and open cases with coverage limitations.

Only seven Stage 9 read/investigate tools and the four fixed resource families are allowed. Controlled
execution tools, report-artifact generation, policy edits, replay, match overrides, refunds, payouts,
transfers, SQL, arbitrary HTTP/files and shell operations are unavailable to the investigator.
Tools are actually discovered over the official SDK. Both discovered input schemas and ReconX's typed
contracts validate arguments. Responses validate their output schema and authenticated tenant.
Independent retrieval is currently sequential to preserve simple budgets, ordering and recovery.

Evidence facts are deterministic projections of retrieved structured values. Each retains its journal
citation, backend entity/source IDs when available, JSON source path, query/source timestamps, provider,
currency/precision, rule/version and known run/engine/policy metadata. Missing metadata remains null.
Money is copied as exact minor-unit integers; the investigator performs no financial arithmetic.
Backend failures remain failures. Individual trust dimensions are retained separately, including degraded
freshness; their differences are not mistaken for contradictions between the same dimension.

The model cannot write free-form confirmed findings or monetary explanations. It selects supplied fact
IDs and limited, explicitly hypothetical categories. The server renders evidence statements, prioritizes
failed/blocked checks and their recorded values, and validates every statement/currency/path/citation
against the persisted MCP responses. Unsupported IDs, changed amounts and altered claims are blocked.
The report separates facts, source/backend-calculated financial values, hypotheses, missing information,
limitations and recommendations. `CONFIRMED_FINDING` means a persisted observation is supported; it
never upgrades a backend financial verification status. Causal explanations that cannot be established
remain hypotheses or unknowns, not polished unsupported prose.

## Persistence, recovery and human review

Migration `0014_investigations` adds five tenant-owned tables: investigations, call journals, events,
checkpoints and pending checkpoint writes. Existing PostgreSQL/SQLAlchemy infrastructure is reused.
The LangGraph-compatible saver implements persistent checkpoint/pending-write operations using a
restricted JSON codec for primitives, containers and LangGraph Interrupts. It uses no pickle or arbitrary
class import/deserialization. Thread IDs are bound to tenant plus investigation; ownership/worker fencing
and byte limits are checked when accessing checkpoints.

Jobs move through PENDING, RUNNING, WAITING_FOR_REVIEW, COMPLETED, FAILED and CANCELLED.
Workers claim rows with SKIP LOCKED and execution-owner fencing. Expired leases resume persisted graph
state with a bounded recovery count. Completed model/tool calls are idempotently journaled by input hash
and reused after recovery. Unknown in-flight model outcomes are not silently billed/executed again;
explicit failure preserves the reservation. Read-only tool calls interrupted before journaling may be
retried within the recovery budget. This does not claim exactly-once external model billing.

Clarification pauses require explicit typed scope. Final review pauses show missing/conflicting/failed
backend evidence. Resume uses LangGraph Command; acknowledgment cannot change amounts, classifications,
permissions or financial truth. Cancellation fences later nodes/commits. A request already sent to a model
provider cannot be unsent; its outcome/usage may be unknown and remains budget-reserved.

Retention defaults to 30 days. Expired investigations become inaccessible through the service/checkpointer.
This is logical access expiry, not automated physical erasure: immutable audit/event/checkpoint history
requires an approved database retention/backup maintenance process. No unsafe automatic deletion is added.

## Configuration

Keep all keys in local `.env` or an environment secret store; placeholders are in `.env.example`.
Existing deterministic APIs remain usable without any model key.

```text
DEV_API_ENABLED=true
DEV_TENANT_ID=<existing authorized development tenant>
DEV_API_TOKEN=<existing private operator credential>
MCP_ACCESS_TOKEN=<same local MCP credential, supplied privately>
INVESTIGATOR_ENABLED=true
INVESTIGATOR_LLM_PROVIDER=openai
INVESTIGATOR_LLM_MODEL=<configured Responses/structured-output-compatible model>
INVESTIGATOR_LLM_API_KEY=<private API key>
```

The initial adapter calls the official OpenAI Responses API with structured JSON-schema output and
`store=false`. It uses a provider interface/registry so additional adapters can be added without changing
graph logic. No model default is assumed. Missing configuration, authentication failures, rate limits,
timeouts, incomplete/invalid output and provider outages produce explicit safe errors; there is no hidden
production fixture-model fallback. Model calls have bounded retries. API-reported model snapshot and
input/output token usage are journaled. Cost remains null because the response does not provide an actual
bill and no price is invented. LangSmith tracing is explicitly disabled around graph execution so a global
tracing environment does not export private state implicitly.

Default limits: 60 graph steps, 8 logical tool/resource calls, 3 model calls, 40,000 reserved tokens,
1,200 output tokens/call, 12,000 context bytes, 512 KiB checkpoint budget, 120 seconds active execution,
20 investigation submissions/hour per actor and 50 pending/running jobs globally. Token reservation is
conservative and covers bounded retry allowance; reserved usage is separate from reported usage. Waiting
for human review does not consume active execution time. Detailed settings are in `configuration.py`.

## Running and APIs

```bash
uv pip install --python backend/.venv/bin/python -r backend/requirements-dev.txt
cd backend
.venv/bin/alembic upgrade head
.venv/bin/python -m app.ingestion.worker investigation
```

The existing Compose stack also includes an `ai-investigator` worker. It remains idle when disabled.
The worker launches a fixed Stage 9 STDIO server as a read/investigate principal and does not forward
model API keys to it. This inherits Stage 9's local development security assumptions; no production
multi-user identity/RBAC or remote MCP OAuth is claimed.

All routes require existing bearer authentication and server-resolved tenant/actor ownership:

| Method | Path under `/api/v1` | Behavior |
| --- | --- | --- |
| POST | `/investigations` | Idempotent asynchronous submission with query and optional typed scope |
| GET | `/investigations/{id}` | Status, safe error/review reason, model/workflow metadata and usage |
| GET | `/investigations/{id}/report` | Structured report when available, including partial reports for review |
| GET | `/investigations/{id}/evidence` | Paginated evidence/call references, not raw prompts or private state |
| GET | `/investigations/{id}/events` | Paginated safe node/status history |
| POST | `/investigations/{id}/resume` | Idempotent supported clarification or review acknowledgment |
| POST | `/investigations/{id}/cancel` | Cancel/fence an active or paused investigation |

Example submission:

```json
{"request_key":"<new UUID>","query":"Why was this transaction not reconciled?","scope":{"transaction_ids":["<authorized canonical UUID>"]}}
```

Clarification:

```json
{"request_key":"<new UUID>","decision":"clarify","scope":{"transaction_ids":["<canonical UUID>"]}}
```

Review acknowledgment:

```json
{"request_key":"<new UUID>","decision":"acknowledge"}
```

Acknowledgment closes the review; it never marks a failed financial check verified. A failed model job
remains explicitly failed; after configuration repair submit a new idempotent investigation. The API never
returns internal checkpoint state, unrestricted prompts, raw provider bodies or model credentials.

## Examples and measured evaluation

[Five actual synthetic workflow reports](../reports/evaluations/stage-10-examples.json) and
[measured metrics](../reports/evaluations/stage-10-metrics.json) are generated by the test evaluation.
Sources use 1,000 USD minor-unit captures, explicit fees/tax/settlement/payout/ledger evidence and a
known one-minor-unit settlement variance. The existing financial engine supplies the expected/observed
values and failed equation checks; the investigator does not compute that variance.

The settlement example cites recorded equation failures and amounts. The transaction example links
matching and integrity evidence while keeping relationship matching separate from financial verification.
The fee example reports missing fee-variance evidence instead of inventing a PayPal schedule/error.
Duplicate and daily examples likewise disclose bounded candidate/history/date coverage and missing facts.
All examples are labelled synthetic, use fixture model responses and reference isolated test schemas
removed afterward. They are not live Sandbox cases or evidence of real-model accuracy.

Tests measure supported citation coverage, blocked/unsupported claims, initial tool selection, terminal
completion after test-actor review acknowledgments, call efficiency, latency and review escalation.
Fixture-reported token counters are not live API token measurements; cost is unknown. Actual values and
limitations are in the metrics JSON and [verification report](runbooks/stage-10-verification.md).

```bash
RUN_DB_TESTS=1 backend/.venv/bin/python backend/tests/run_stage8.py tests/ai_investigator -q
RUN_DB_TESTS=1 backend/.venv/bin/python backend/tests/run_stage8.py -q
npm --prefix frontend test
npm --prefix frontend run build
```

Tests use real LangGraph, real PostgreSQL and official SDK sessions, including Stage 10's actual STDIO
client. Model responses/HTTP contracts are explicitly mocked for isolated/reproducible tests. No LLM key
was configured during implementation, so actual external model inference remains unverified. Stage 8 live
PayPal acceptance remains separately pending. No Stage 11 work is included.

## Official references

- [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
- [LangGraph interrupts/resume](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
- [Official MCP SDK](https://github.com/modelcontextprotocol/python-sdk)
