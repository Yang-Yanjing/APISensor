# RQ4 - Runtime, memory and scaling (P3)

```bash
python paper_artifact/RQ4/run.py --fractions 0.1 --seeds 42 --run-id smoke
python paper_artifact/RQ4/run.py --fractions 0.1 0.25 0.5 0.75 1.0 --seeds 42 43 44 --run-id full
```

Input: original RQ2 Standard workbook, prefixes in stored order. The harness
measures filtering/normalization, Drain3, rule splitting, K-means, DAEGC and total.
This is the revision harness, rather than a direct timing of the CSV wrapper.

Saved [raw runs](../results/RQ4/efficiency_raw.json),
[median/min/max summary](../results/RQ4/efficiency_summary.json),
and [environment](../results/RQ4/environment.json) preserve the three-seed CPU
measurements from the Linux run. Full trace: 108.50 seconds, 116.58 requests/s,
7.02 GB peak RSS. The fitted exponent is 1.1689. New machines will have different
times; compare complexity and stage contributions as well as absolute numbers.

The full graph run can require more than 8 GB RAM. Run the 10% case first.
The default measurement samples process RSS; Linux and Windows memory counters
are not identical. Three repeated runs per fraction are required for the paper
summary; a one-seed smoke test only validates executability.
