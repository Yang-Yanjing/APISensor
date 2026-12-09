# Original baseline adapters

These are the Python scripts supplied in the author's archive. They are
preserved for traceability; their names do not establish equivalence with the
original upstream models. For example, the APICARV adapter is a simplified
traffic pipeline, not the upstream UI-based Java system.

```bash
python paper_artifact/baselines/run.py --name LogCluster --rq RQ1 --dataset memos --run-id first
```

The launcher changes only the project's hardcoded input selector. It stores
the executed source, workbook hash, logs, exit status and timing under
`runs/baselines`. A successful exit alone does not certify numerical agreement
with a paper row; inspect emitted metrics and the original comparison CSV.

`Optic` needs Node/npx, and `mitmproxy2swagger` needs its own upstream dependency.
WebAPISearch may download GloVe. Those optional dependencies are not installed
by the core tool. APID2Spec's exact mapping to the supplied Doc2Vec pipeline
cannot be independently established, so the runner names that file `Doc2Vec`.
The GPT5 adapter's original model/prompt configuration is not recovered; no
API credential or automatic paid model call is bundled.

The compact FreqTemplate baseline is available in the revision harness:

```bash
python paper_artifact/scripts/run_revision.py frequency --run-id rq1
python paper_artifact/scripts/run_revision.py frequency-rq2 --run-id rq2
```
