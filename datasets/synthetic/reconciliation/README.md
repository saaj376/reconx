# Synthetic reconciliation golden dataset

Every record in `golden.json` is synthetic. The fixed tenant/provider UUIDs identify fixtures only and must never be presented as provider data. Each named case includes a complete explicit policy, canonical-record-shaped inputs and expected per-record classifications.

The 23 cases cover the 20 requested scenarios plus many-to-many allocation, candidate-budget exhaustion and weak composite review. Stage 5 tests run these independently of input ordering and reuse representative cases through real PostgreSQL/Stage 4 normalization. Amounts are integer minor units with explicit currency/exponent; no floats occur.

Batch cases declare guaranteed batch-reference bridges. Their sorted-ID waterfall is an allocation representation within a known pool, not a guessed individual economic identity. Split captures/refunds explicitly declare event-type and parent-reference relationships. Different providers' IDs are never implicitly interchangeable.

`test_waterfall_conservation_exhaustive` checks 343 generated amount combinations for exact conservation and endpoint capacity. Database tests additionally exercise concurrent claims, forced over-allocation SQL, replay/retry, immutable evidence, namespace constraints and tenant authorization. Hypothesis is not installed in this environment; these generated exhaustive properties require no additional dependency.

See [engine documentation](../../../docs/reconciliation-engine.md) and [verification report](../../../docs/runbooks/stage-5-verification.md) for supported contracts and actual results.
