# Financial integrity — Stage 6

Pure checks live in engine.py; contracts.py pins explicit policies, money.py and fees.py implement exact arithmetic, service.py snapshots tenant-scoped evidence and persists immutable results, worker.py executes durable jobs, and projections.py keeps financial verification separate from matching. See [the architecture guide](../../../docs/financial-integrity.md).
