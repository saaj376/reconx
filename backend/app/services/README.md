# Foundational persistence

Persistence requires a trusted TenantContext, scopes every read, and assigns tenant/actor identity on writes. Callers own transactions. Journals, run inputs and match memberships are created atomically. Financial evidence is create/read only; provider and discrepancy administrative status changes are narrowly allowed. No ingestion, normalization, matching or settlement algorithms are implemented.
