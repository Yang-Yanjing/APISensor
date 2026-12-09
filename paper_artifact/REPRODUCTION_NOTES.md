# Reproduction notes (2026-12-09)

The original discovery workflow executes successfully. The saved evidence is
preserved separately from new Windows validation runs. We do not tune seeds,
edit ground truth, or replace observed metrics to obtain a paper target.

## Fresh original-code runs

Windows, Python 3.12.10, CPU, PyTorch 2.2.2, PyG 2.6.1, NumPy 1.26.4,
pandas 2.2.3, scikit-learn 1.5.2, Drain3 0.9.11; model/hash seed 42.
Full machine-readable reports: [validation](results/validation).

| RQ | Dataset | Archived PGA/RGA/FGA (%) | Fresh PGA/RGA/FGA (%) | All four metrics match? |
|---|---|---|---|---|
| RQ1 | Train-Ticket | 100.00 / 84.62 / 91.67 | 100.00 / 84.62 / 91.67 | Yes |
| RQ1 | HumHub | 85.71 / 100.00 / 92.31 | 85.71 / 100.00 / 92.31 | Yes |
| RQ1 | Memos | 96.15 / 100.00 / 98.04 | 96.15 / 100.00 / 98.04 | Yes |
| RQ1 | Overleaf | 100.00 / 93.75 / 96.77 | 100.00 / 93.75 / 96.77 | Yes |
| RQ1 | Nextcloud | 94.74 / 90.00 / 92.31 | 94.74 / 90.00 / 92.31 | Yes |
| RQ1 | Dify | 98.89 / 97.80 / 98.34 | 98.88 / 96.70 / 97.78 | No |
| RQ2 | Standard | 98.25 / 84.85 / 91.06 | 98.20 / 82.83 / 89.86 | No |
| RQ2 | Interfere | 97.66 / 84.34 / 90.51 | 97.65 / 83.84 / 90.22 | No |
| RQ2 | Lexify | 83.59 / 82.32 / 82.95 | 81.73 / 85.86 / 83.74 | No |

These use the frozen author's evaluator, not the newer one-to-one matching
diagnostic. The original logs did not record a complete seed and package
environment, so numerical equality for all settings is not established.

## Concrete discrepancy checks

* The original source generates `final_id` values with `hash(method) % 100`.
  Python hashes vary between processes unless `PYTHONHASHSEED` is fixed at
  startup. Model seeds alone do not fix them.
* The evaluator stores endpoints in a single `discovered_endpoints[final_id]`
  dictionary across hosts. IDs are generated within hosts, so endpoints can
  overwrite each other across origins. The Dify output contains two IDs reused
  by different hosts for different endpoint strings. This is an observed
  evaluator issue, not proof that it accounts for every metric difference.
* In the Dify run, `(POST)api/chat-messages` is additionally missing from the
  evaluated inventory compared with the original log. The other two missing
  labels agree with the archive. See the full local log under `runs/`.
* Frozen RQ1/RQ2 folders have no `api-discovery.ini`; the logger reports that
  defaults are used. The revision harness requires the distinct config shipped
  under `RQ1/B4Drain3`. The packaged portable runner resolves that exact file
  from `vendor/baselines/RQ1/B4Drain3/`. Using the wrong/default config can
  eliminate the selected collision groups and is not a valid reproduction.

```bash
python paper_artifact/scripts/diagnose_ids.py paper_artifact/runs/RQ1/dify_seed42_first/enhanced_api_docs.json
```

The public CSV tool collects endpoint rows within origin dictionaries and
deduplicates by `(origin, method, path)`. It does not reuse the old evaluator's
global ID dictionary or report accuracy without a labeled benchmark.

## Checks performed while packaging

* Original nine RQ1/RQ2 settings executed; comparison reports retained.
* CSV-to-endpoints end-to-end test passed: 6 inputs, 5 retained observations,
  3 endpoint candidates, preserved application boundaries, no static JS path.
* Invalid CSV / relative URL handling tests passed.
* Original saved log metric excerpts and packaged hashes verified.
* Exact-Meta concurrency-1 / schedule-42 rerun matched archived PGA/RGA/FGA/
  purity: 98.20 / 82.80 / 89.90 / 90.30%.
* Collision and efficiency smoke runs are stored with the actual configuration
  and machine details in `results/validation/`; the full efficiency matrix has
  not been newly rerun during packaging.
* The LogCluster author adapter ran on Memos. Optional upstream Optic/npx and
  mitmproxy2swagger installations were not executed.

The Dockerfile and CI workflow are provided. Docker could not be executed on
the packaging host because Docker Desktop's engine was not running; no Docker
test success is claimed.
