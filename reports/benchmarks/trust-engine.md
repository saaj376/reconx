# Stage 7 synthetic trust and anomaly benchmarks

Pure Stage 7 functions over prebuilt labelled synthetic observations and synthetic evidence fixtures; generation excluded, one warm-up, GC before each repetition, fresh subprocess/RSS high-water per size. Trust/quality outputs consumed incrementally; detection returns all check results. The statistical phase is timed directly within the combined detector call; it is not inferred from subtraction. Statistical baseline uses at most 256 historical samples; Isolation Forest training uses N records with 50 trees and max_samples=256 per tree, one statistical amount/median feature, contamination=0.01 and at least 20 distinct training values. Training amounts use a seeded sum of six bounded integer uniforms centered at 10000 minor units; 1% of benchmark targets are 50000 minor units. No ingestion, normalization, matching, financial verification, database persistence or HTTP throughput is claimed.

Timestamp: 2026-11-11T17:04:16.718851+00:00

| Records | Repetitions | Trust/sec | Quality checks/sec | Detection seconds | Statistical phase seconds | IF train seconds | IF predict seconds | Peak RSS MiB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1000 | 3 | 7559.17 | 369285.46 | 0.099421 | 0.094362 | 0.067115 | 0.145752 | 177.77 |
| 10000 | 3 | 7820.97 | 375516.65 | 0.782377 | 0.718833 | 0.118534 | 1.320586 | 262.66 |
| 100000 | 3 | 7656.93 | 372178.66 | 7.910129 | 7.386286 | 0.662571 | 13.364915 | 1118.34 |

## Labelled synthetic evaluation

Metrics refer to different labelled fixtures per method, not pooled accuracy or fraud performance.

| Method | TP | FP | TN | FN | Precision | Recall | F1 | FPR | FNR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| rule | 13 | 0 | 12 | 0 | 1 | 1 | 1 | 0 | 0 |
| statistical | 4 | 0 | 21 | 0 | 1 | 1 | 1 | 0 | 0 |
| isolation_forest | 40 | 1 | 219 | 0 | 0.97560975609756097560975609756097560975609756097560975609756097560975609756097561 | 1 | 0.98765432098765432098765432098765432098765432098765432098765432098765432098765432 | 0.0045454545454545454545454545454545454545454545454545454545454545454545454545454545 | 0 |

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
    "MemFree:         4578620 kB",
    "MemAvailable:    8325196 kB"
  ],
  "git_commit": "4bb61804dbb1c9912271a984124b382ed67dd2d9",
  "working_tree_dirty": true,
  "engine_version": "trust-anomaly-1.0.0",
  "engine_sha256": "4ab555f14ed4b2104d4b5f3b74020ed4914f51ba650a2e65a0ca25d320b6bf49",
  "runner_sha256": "72100ab0b3e12297174b3daa2496979c1e17335b8207e6257ee58cc37b9c63ee"
}
```

Database query measurements:
```json
{
  "status": "measured",
  "methodology": "50 warmed indexed SELECTs of five dimension names/scores, Python host to Docker PostgreSQL; not HTTP latency",
  "evaluation_id": "e546c8f5-de2e-4d6a-856f-c184607ed78e",
  "rows_returned": 5,
  "raw_milliseconds": [
    0.7354560002568178,
    0.5151770001248224,
    0.41386600059922785,
    0.28969300001335796,
    0.4214349992253119,
    0.15680499927839264,
    0.13702199976250995,
    0.12906099982501473,
    0.1523729988548439,
    0.14590700084227137,
    0.12082600005669519,
    0.11327600077493116,
    0.10621799992804881,
    0.10511099935683887,
    0.10765499973786063,
    0.10478799958946183,
    0.10269599988532718,
    0.11628999891399872,
    0.10721699982241262,
    0.12651300130528398,
    0.1257190015166998,
    0.11582899969653226,
    0.10543899952608626,
    0.11503300083859358,
    0.1083979987015482,
    0.10663200009730645,
    0.11231499956920743,
    0.10432700037199538,
    0.10485500024515204,
    0.10322900016035419,
    0.10261200077366084,
    0.10412400115455966,
    0.10316800035070628,
    0.10193900016020052,
    0.10536000081629027,
    0.1040679999277927,
    0.1043699994625058,
    0.10350800039304886,
    0.10094199933519121,
    0.0999549993139226,
    0.10123100037162658,
    0.10299599853169639,
    0.10327699965273496,
    0.09966499965230469,
    0.10171100075240247,
    0.1107379994209623,
    0.10389400085841771,
    0.10359299994888715,
    0.10447400018165354,
    0.10690500130294822
  ],
  "postgresql_version": "17.11",
  "p50_ms": 0.10543899952608626,
  "p95_ms": 0.41386600059922785,
  "p99_ms": 0.5151770001248224,
  "timestamp": "2026-11-11T17:07:20.382095+00:00"
}
```
