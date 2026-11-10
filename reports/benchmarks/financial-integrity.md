# Synthetic Stage 6 financial verification benchmark

Stage 6 pure verification of reproducible mirrored canonical-event snapshots; fixed synthetic zero-fee policy, one settlement/payout/journal; one untimed 10-event warm-up, GC before each of 3+ evaluations; independent process per size; source generation excluded from verification timing. RSS is Linux cumulative process high-water including input/output/engine allocations, not Python-only memory. No ingestion, normalization, live provider, network API, or PostgreSQL persistence throughput is claimed.

Timestamp: 2026-11-10T19:31:41.208665+00:00

| Financial events | Repetitions | Median verification seconds | Median events/sec | Peak process RSS MiB |
| --- | --- | --- | --- | --- |
| 1000 | 3 | 0.065081 | 15365.56 | 79.48 |
| 10000 | 3 | 0.637704 | 15681.26 | 195.10 |
| 100000 | 3 | 6.594771 | 15163.53 | 1343.27 |

## Phase medians

| Events | Settlement seconds | Payout seconds | Ledger seconds |
| --- | --- | --- | --- |
| 1000 | 0.003488 | 0.000034 | 0.000037 |
| 10000 | 0.057732 | 0.000076 | 0.000039 |
| 100000 | 0.395905 | 0.000076 | 0.000047 |

## Environment and raw results

```json
{
  "platform": "Linux-7.0.0-38-generic-x86_64-with-glibc2.43",
  "python": "3.14.4 (main, Aug 20 2026, 10:41:58) [GCC 15.2.0]",
  "cpu_count": 12,
  "cpu_model": "12th Gen Intel(R) Core(TM) i5-12450HX",
  "MemTotal_bytes": 15919955968,
  "MemAvailable_bytes": 8435331072,
  "git_commit": "742075577fcf047b9cf35cce3784c99c1f1a9661",
  "working_tree_dirty": true,
  "dataset_generator_sha256": "ec99fd164579dbe3a8c6fb33c69c08fbd4ec63e77ced80a96667c5ca211f41d5",
  "financial_engine_source_sha256": "9e359d384195e71e61f6f9f81c5e11cda8db20b954d8bc6437f01989d22a6756",
  "engine_version": "integrity-1.0.0"
}
```

Database query measurements:
```json
{
  "status": "measured",
  "methodology": "50 warm indexed SELECTs of first 100 check ID/status/expected-amount rows from one persisted synthetic verification; local host Python to Docker PostgreSQL; not HTTP latency",
  "postgresql_version": "17.11",
  "synthetic_verification_run_id": "5c64a6ae-1cb7-4bd9-9b55-0690b1db87ac",
  "rows_returned": 56,
  "repetitions": 50,
  "raw_milliseconds": [
    0.42021399713121355,
    0.4328360009822063,
    0.438078997831326,
    0.45533299999078736,
    0.45962200238136575,
    0.47744800394866616,
    0.4796510038431734,
    0.4810860045836307,
    0.4814429994439706,
    0.4833630009670742,
    0.4883920046268031,
    0.49307799781672657,
    0.5030199972679839,
    0.5131829966558143,
    0.5182640015846118,
    0.5215959972701967,
    0.5276709998724982,
    0.5326360042090528,
    0.5349019993445836,
    0.5401519956649281,
    0.5421960013336502,
    0.5650530001730658,
    0.5924799988861196,
    0.5945950033492409,
    0.6039660001988523,
    0.6074169941712171,
    0.613926000369247,
    0.6195229943841696,
    0.6319360036286525,
    0.6654239987256005,
    0.6709919980494305,
    0.6903840039740317,
    0.698432995704934,
    0.7005919978837483,
    0.7118879948393442,
    0.7478990009985864,
    0.7778400031384081,
    0.7803750049788505,
    0.7814759956090711,
    0.7897339964983985,
    0.8134349991451018,
    0.8338699990417808,
    0.8366959955310449,
    0.8466869985568337,
    0.8477289957227185,
    0.8528920006938279,
    0.8797609989414923,
    0.9082640026463196,
    0.9231970034306869,
    0.9862980004982091
  ],
  "p50_ms": 0.6039660001988523,
  "p95_ms": 0.8797609989414923,
  "p99_ms": 0.9231970034306869
}
```

Raw repetition/phase results: `financial-integrity.json` and `financial-integrity.csv`. Timings are local synthetic measurements, not real provider performance or production capacity. No untested throughput is extrapolated.
