# RQ1 - Cross-application endpoint discovery (P1)

Inputs: six original workbooks under `paper_artifact/data/RQ1/Data/`.
Code: frozen `vendor/RQ1/APIGraphSense.py`, `daegc.py`, `caculate.py`.
Evidence: [original metrics](../results/RQ1/original_metrics.json),
[metric excerpts](../results/RQ1/logs), [paper comparison](../results/RQ1/paper_comparison.csv).

```bash
python paper_artifact/RQ1/run.py --dataset memos --seed 42 --run-id first
python paper_artifact/scripts/run_all.py --rq RQ1 --run-id all-six
```

Allowed datasets: `train-ticket`, `humhub`, `memos`, `overleaf`, `nextcloud`, `dify`.
Outputs: `paper_artifact/runs/RQ1/<dataset>_seed42_<run-id>/run.json`, `stdout.log`,
`enhanced_api_docs.json`, the executed source and workbook.

`run.json` records exact source/input hashes, environment, metrics, original
targets, and whether all four reported values match to four decimal places.
Metrics are fractions (multiply by 100 for percentages). The original mean
PGA/RGA/FGA is 95.92/94.36/94.91%. The separate
`core_results_summary.json` belongs to later filtered reruns; it does not
generate the original table.

PGA/RGA/FGA use the frozen evaluator, which is an exact method/path-set
comparison. Original purity is based on observed URL labels, not an independent
human request-level annotation. See the evaluator source before substituting a
different metric definition.
