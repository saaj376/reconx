Stage 3 ingestion orchestration, source evidence, identity and recovery.

See [ingestion architecture](../../../docs/architecture/ingestion-architecture.md) for the implemented boundary and operational procedures. PostgreSQL owns durable queue state; Redis supplies optional wakeup hints. No normalization or reconciliation occurs here.
