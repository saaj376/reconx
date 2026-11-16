# Stage 10 assessment and implementation plan

Stage 9 connectivity was checked with the official MCP SDK before implementation. It supplies ten
actual tools, four resource families, typed scoped outputs, local STDIO authentication and audited
read-only evidence. Its registered controlled-execution tools are not suitable for autonomous
investigation and will remain outside this stage's allowlist. Stage 8 live PayPal acceptance is
still pending. No model API credential was configured at this audit.

Existing deterministic engines, provider adapters, financial models, PostgreSQL queues, tenant
context and append-only audits remain authoritative. The investigator will query financial evidence
only through an official SDK MCP client. Its database access is limited to its own job, checkpoint,
execution/evidence journal and history; it will not query financial tables to bypass MCP.

## Implementation sequence

1. Pin LangGraph and implement typed graph state, validated queries/reports and server-held budgets.
2. Add provider-independent structured model interfaces and an API-backed OpenAI implementation.
   Missing/failed model configuration is explicit, not replaced by a hidden fixture model.
3. Discover actual MCP capabilities over STDIO. Allow read/investigate tools and bounded resource
   reads only. Validate arguments, outputs, tenant, size, deadlines and discovery schemas.
4. Build the eleven logical graph nodes with workflow-specific bounded plans and conditional
   follow-up, error, review and completion routing. Clarify ambiguous/external labels instead of
   inventing canonical IDs. Use supported interrupt/Command resume.
5. Collect provenance and deterministic facts/monetary values from validated tool outputs. Model
   reports may select known fact IDs and supported hypothesis categories; free-form unsupported
   claims/amounts never become confirmed findings. No financial arithmetic or mutations in the LLM.
6. Add PostgreSQL investigation jobs, immutable tool/model execution journals, events and compatible
   persistent LangGraph checkpoints. Tenant/actor ownership binds thread IDs. Background workers use
   existing CLI dispatch and durable database scheduling; bounded recovery resumes graph state.
7. Add authenticated create/status/report/evidence/events/resume/cancel APIs, idempotency, admission
   limits, cancellation, retention metadata, audit and safe error classification.
8. Test all workflows with labelled model fixtures and real LangGraph/MCP/PostgreSQL, including
   interrupts, recovery, tenant boundaries, fabricated claims, injected text, budgets and failures.
   Measure actual fixture evaluation metrics and publish at least three synthetic examples.
9. Run regression/migration/frontend checks, document setup and actual live-model limitations, and
   stop after Stage 10. No dashboard redesign, new financial algorithms, Stage 11 or unrestricted agent.

## Boundaries

The STDIO MCP principal remains the existing local development tenant. Investigation ownership is
server-resolved and rechecked for every operation. Neither model output nor resume input can change
permissions. Credentials/prompts/private state are not public API outputs or logs. Read-only tool
replay is idempotently journaled; no graph node can initiate money movement or administrative changes.
