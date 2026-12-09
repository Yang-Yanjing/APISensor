# RQ2 - Noise and arrival order (P1-P2)

## RQ2.1 Original request-header filter (P1)

| Setting | PGA | RGA | FGA | Purity |
|---|---:|---:|---:|---:|
| Standard | 98.25 | 84.85 | 91.06 | 91.24 |
| Interfere | 97.66 | 84.34 | 90.51 | 91.72 |
| Lexify | 83.59 | 82.32 | 82.95 | 92.16 |

These are original saved-log targets, not guaranteed fresh-run outputs.
[Original metrics and hashes](../results/RQ2/original_metrics.json) ·
[original ratio sweeps](../results/RQ2/noise_evaluation_results.csv)

```bash
python paper_artifact/RQ2/run.py --dataset Standard --seed 42 --run-id first
python paper_artifact/scripts/run_all.py --rq RQ2 --run-id all-three
# Ratio-level input example:
python paper_artifact/RQ2/run.py --dataset Lexify_noise_25 --run-id ratio25
```

Frozen RQ2 code and the original workbook are used. The working copy changes
only `Proj`; no revised filter is inserted. Outputs are under `runs/RQ2/`.

### Response-oriented filtering in the supplied local revision

[Saved results](../results/RQ2/corrected_rq2/summary.json) use seed 42 and a
separately revised conservative filter. PGA/RGA/FGA are 54.51/76.26/63.58,
43.10/75.76/54.95, and 37.32/77.27/50.33. These are Table VII of the local PDF,
and are retained with their original configuration and provenance.

```bash
python paper_artifact/RQ2/run_corrected.py --dataset Standard --run-id response-filter
```

## RQ2.2 Concurrent interleaving (P2)

Evidence: [20-run summary](../results/RQ2/concurrency_interleaving_meta_exact/summary.json)
and [per-run records](../results/RQ2/concurrency_interleaving_meta_exact/per_run).
The four levels are 1, 2, 4, and 6; schedule seeds are 42-46; model seed is 42.
The 12,649-request multiset and within-application order are preserved.

```bash
python paper_artifact/RQ2/run_concurrency.py --levels 1 --schedules 42 --run-id smoke
python paper_artifact/RQ2/run_concurrency.py --run-id five-schedules
```

This uses frozen Meta code with its own config and evaluator (three-decimal
logging), not the RQ2 engine. The archived FGA means are 89.90, 89.90, 91.54 and
91.30%. This is an offline ordering test, not a production throughput test.
