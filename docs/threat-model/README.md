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
