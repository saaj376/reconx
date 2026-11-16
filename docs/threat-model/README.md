Future threat models. Stage 1 exposes only system metadata; authentication and tenant isolation remain future work.

## Stage 9 local MCP boundary

The STDIO host and local OS account are trusted; credentials/tenant/roles are server configuration,
not tool arguments. Remote MCP HTTP is disabled until standards-compliant OAuth/protected-resource
security exists. Each authenticated invocation enforces scopes, tenant predicates, input/query/output
budgets and append-only audit. Source text is excluded or treated as untrusted data. Audit admission
failure prevents controlled service execution; job/artifact writes and completion audit are atomic.
Client cancellation may leave an accepted bounded job; idempotent retry inspects its outcome.
No tool accepts SQL, shell, arbitrary URLs/files, policy changes, overrides or money movement.
See [detailed security assumptions and limitations](../mcp-server.md).

## Stage 10 investigator

Financial data crosses the actual MCP authentication boundary. Model outputs cannot choose tenant,
actor, scopes, endpoints or arbitrary tool arguments. The allowlist excludes all controlled jobs and
financial mutations. Confirmed claims are deterministic fact projections validated against persisted
MCP responses; model-selected IDs and monetary assertions cannot create facts. Private graph state has
server-owned thread IDs, owner fencing, safe JSON checkpointing, access expiry and fixed budgets.
Prompt/query redaction, minimal model context and disabled implicit LangSmith tracing reduce exposure.
Review/resume cannot change financial truth; cancellation cannot revoke a model request already sent.
See [investigator security and limitations](../ai-investigator.md).
