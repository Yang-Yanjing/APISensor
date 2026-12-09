# APISensor paper artifact

Paper: [arXiv:2603.23852](https://arxiv.org/abs/2603.23852) · [PDF](https://arxiv.org/pdf/2603.23852)

This directory preserves the author's original APIGraphSense implementation and
recorded experiments, alongside later revision experiments. The CSV tool is at
the [repository root](../README.md). A saved result, a verified archive, and a
fresh successful rerun are recorded separately.

## Start here: reproduction priority

Run all commands from the repository root using Python 3.10-3.12.

| Priority | Task | Entry point | Cost / evidence |
|---|---|---|---|
| P0 | Validate saved evidence | `python paper_artifact/scripts/verify_archive.py` | Seconds, standard library only; no model run |
| P0 | Exercise the CSV tool | `apisensor discover examples/traffic.csv -o output/demo` | Small public synthetic trace |
| P1 | [RQ1: six applications](RQ1/README.md) | `python paper_artifact/RQ1/run.py --dataset memos --run-id first` | Original inputs + frozen discovery/evaluator |
| P1 | [RQ2.1: original noise experiment](RQ2/README.md) | `python paper_artifact/RQ2/run.py --dataset Standard --run-id first` | Original request-header filter |
| P2 | [RQ2.2: concurrent schedules](RQ2/README.md#rq22-concurrent-interleaving) | `python paper_artifact/RQ2/run_concurrency.py` | 4 levels x 5 schedules, frozen Meta engine |
| P2 | [RQ3.2: collision refinement](RQ3/README.md) | `python paper_artifact/RQ3/run.py collision --settings Standard --seeds 42 --run-id first` | Reconstructed request labels; not inventory FGA |
| P2 | [RQ3: filtering audit](RQ3/README.md) | `python paper_artifact/RQ3/run.py filter --run-id first` | Original, conservative and LOPO filters |
| P3 | [RQ4: time and memory](RQ4/README.md) | `python paper_artifact/RQ4/run.py --fractions 0.1 --seeds 42 --run-id first` | Full matrix is 5 sizes x 3 seeds; >=8 GB RAM advised |
| Archive | RQ3.1 global ablation | [Saved table](results/RQ3/original_ablation_table.tex) | Original ZIP's RQ3 folder is empty; exact runner unavailable |

## Inputs

The local author workspace already contains the 21 original Excel workbooks in
`data/`. They are Git-ignored because captured requests contain authentication
and application data. The public checkout imports the author's original ZIP:

1. Download `APIDiscovery.zip` from the author's [Figshare artifact](https://figshare.com/s/3cd5647be82946acef85).
2. Import only benchmark inputs with hash validation:

```bash
python paper_artifact/scripts/prepare_data.py --archive /path/to/APIDiscovery.zip
# Alternatively, import an existing extracted directory:
python paper_artifact/scripts/prepare_data.py --source /path/to/APIGraphSense
```

[inputs.json](inputs.json) records exact file paths, byte sizes and SHA-256 hashes.
No ground-truth label is required by the public CSV discovery tool. The paper
workbooks use their fifth column as an endpoint inventory for evaluation; it is
not a row-aligned request annotation.

## Versions and result provenance

| Evidence | Location | Interpretation |
|---|---|---|
| Original RQ1 and RQ2 | `results/RQ1`, `results/RQ2/original_metrics.json` | Metrics extracted from author logs dated December 2025 |
| Original noise-ratio sweeps | `results/RQ2/*evaluation_results.csv` | Existing author CSVs; include missing/skipped runs |
| Revised filtering / collision / efficiency | `results/RQ3`, `results/RQ4` | Later experiments, different preprocessing or evaluation scope |
| Revised RQ2.1 | `results/RQ2/corrected_rq2` | Single seed 42, response-oriented filter: FGA 63.58 / 54.95 / 50.33 |
| RQ2.2 | `results/RQ2/concurrency_interleaving_meta_exact` | Five schedules at each concurrency, model seed 42 |
| Fresh packaging validation | `results/validation` | Actual runs made while packaging, including mismatches |
| Local paper supplied by author | `paper/APISensor-local-revision.pdf` | RQ2.1 Table VII, RQ2.2 VIII, ablation IX, collisions X, efficiency XI |
| Public paper | [arXiv v1](https://arxiv.org/abs/2603.23852v1) | Earlier published version; numbering and filtering results differ |

The local paper PDF already includes both request-header and response-oriented
filter experiments. Do not replace the original three archived metrics with the
response-filter metrics or interpret them as the same configuration.

## Layout and rerun policy

```text
RQ1/ ... RQ4/      per-RQ README and launchers
results/RQ*/      saved evidence, targets, summaries and metric-only log excerpts
scripts/          shared runners, hash checks and revision harness
vendor/           byte-preserved RQ1, RQ2 and Meta code
paper/            supplied paper PDF and original figures
data/             original private workbooks (local/imported; Git-ignored)
private_archive/  complete original logs (local; Git-ignored)
runs/             fresh outputs (Git-ignored; never overwrite archived evidence)
```

[SOURCE_PROVENANCE.json](SOURCE_PROVENANCE.json) records source identities and
adapter changes. [manifest.json](manifest.json) hashes packaged evidence.
`run_legacy.py` changes only the hardcoded input selector for RQ1/RQ2, then
executes the original script in a new directory. Meta is byte-identical. The
original RQ1/RQ2 folders do not contain `api-discovery.ini`; they use Drain3's
default after a warning. Meta contains its own configuration. Supplying Meta's
configuration to RQ1/RQ2 changes the experiment and must be a separate profile.

Frozen evaluators compare deduplicated exact method/path strings and use
`final_id` dictionaries without an origin component. Python method hashes and
cluster IDs can therefore affect cross-origin evaluation. See
[reproduction notes](REPRODUCTION_NOTES.md) and the actual validation reports.
