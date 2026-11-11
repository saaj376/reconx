# Stage 7 synthetic trust and anomaly benchmarks

Pure Stage 7 functions over prebuilt labelled synthetic observations and synthetic evidence fixtures; generation excluded, one warm-up, GC before each repetition, fresh subprocess/RSS high-water per size. Trust/quality outputs consumed incrementally; detection returns all check results. Statistical baseline uses at most 256 historical samples; Isolation Forest training uses N records with 50 trees and max_samples=256 per tree, one statistical amount/median feature. No ingestion, normalization, matching, financial verification, database persistence or HTTP throughput is claimed.

Timestamp: 2026-11-11T16:38:17.998155+00:00

| Records | Repetitions | Trust/sec | Quality checks/sec | Detection seconds | IF train seconds | IF predict seconds | Peak RSS MiB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1000 | 3 | 7637.45 | 373027.60 | 0.086611 | 0.052352 | 0.076447 | 176.14 |
| 10000 | 3 | 7872.49 | 376992.67 | 0.747467 | 0.093089 | 0.775013 | 255.74 |
| 100000 | 3 | 7489.41 | 360952.60 | 7.718459 | 0.478428 | 8.103457 | 1059.21 |

## Labelled synthetic evaluation

Metrics refer to different labelled fixtures per method, not pooled accuracy or fraud performance.

| Method | TP | FP | TN | FN | Precision | Recall | F1 | FPR | FNR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| rule | 13 | 0 | 12 | 0 | 1 | 1 | 1 | 0 | 0 |
| statistical | 4 | 0 | 21 | 0 | 1 | 1 | 1 | 0 | 0 |
| isolation_forest | 0 | 0 | 220 | 40 | None | 0 | 0 | 0 | 1 |

Raw JSON includes case labels/outcomes, model holdout predictions, configuration, environment/source hashes, per-repetition timing/counts, query samples and measurements. CSV contains raw phase timings. Database query metrics are distinct from HTTP latency.

```json
{
  "platform": "Linux-7.0.0-43-generic-x86_64-with-glibc2.43",
  "python": "3.14.4 (main, Aug 20 2026, 10:41:58) [GCC 15.2.0]",
  "numpy": "2.5.4",
  "scikit_learn": "1.9.1",
  "cpu_count": 12,
  "cpu_model": "12th Gen Intel(R) Core(TM) i5-12450HX",
  "memory": [
    "MemTotal:       15546824 kB",
    "MemFree:         1552452 kB",
    "MemAvailable:    5334960 kB"
  ],
  "git_commit": "4bb61804dbb1c9912271a984124b382ed67dd2d9",
  "working_tree_dirty": true,
  "engine_version": "trust-anomaly-1.0.0",
  "engine_sha256": "eb843bb5a6e5ced26188b3cb3d65fb8672ede48a2ad16f2f3056df8589e57bdb",
  "runner_sha256": "9ba54ae440ae74a21b20be985173046cda0da58992ccbf81b5720bcaf494eefc"
}
```

Database query measurements:
```json
{
  "status": "not measured",
  "reason": "No explicit synthetic evaluation ID supplied"
}
```
