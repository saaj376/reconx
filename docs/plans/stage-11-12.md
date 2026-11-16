# Stages 11–12 implementation plan

Baseline: 598 passing backend tests; 9 credential-dependent Sandbox tests skipped.
Existing domain services, durable workers, MCP tools, graph checkpoints and evidence
validation are reused. Existing access is explicitly development-only: production
identity, legal review and pilot sign-off remain release blockers.

1. Replace placeholder navigation with authenticated, live API workspaces.
2. Add a tenant-scoped overview projection: currency-separated exact amounts,
   source coverage, event counts and daily activity. Never count lifecycle events as revenue.
3. Connect investigator admission, progress, report and human-review controls.
4. Centralize versioned model instructions and capture native cached-token usage.
5. Add repeatable CI, backup/restore verification and operational release documentation.
6. Run regressions, frontend build and targeted isolation/precision checks; record evidence.

No deployment or production approval is implied by implementation. No money movement,
production PayPal or public MCP endpoint is introduced.
