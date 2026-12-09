# RQ3 - Component contributions (P2 / archive)

## RQ3.1 Full-inventory ablation

[Original ablation table](../results/RQ3/original_ablation_table.tex) is preserved
from the author's manuscript. The original ZIP contains an empty RQ3 directory:
the original runner, per-run logs and RQ3-specific labels are unavailable.
Its values are reported results, not a successful reconstruction of that
experiment. The later collision/filter harness must not be presented as its runner.

The filtering audit is runnable independently:

```bash
python paper_artifact/RQ3/run.py filter --run-id first
```

It compares the original request-Content-Type rule, a response-oriented cascade,
and a new leave-one-project-out logistic check. The latter was implemented for
revision; it is not a recovered original model. Saved evidence:
[filter_audit.json](../results/RQ3/filter_audit.json).

## RQ3.2 Collisions (P2)

```bash
python paper_artifact/RQ3/run.py collision --settings Standard --seeds 42 --run-id first
python paper_artifact/RQ3/run.py collision --settings Standard Interfere Lexify --seeds 42 43 44 --run-id full
```

Saved results: [collision_analysis_all.json](../results/RQ3/collision_analysis_all.json).
There are six groups / 23 affected endpoints on Standard and Interfere, five /
21 on Lexify. Drain3 / Rule / K-means / DAEGC attain 41.67 / 76.04 / 69.79 /
41.67% on Standard. The score is a request-level one-to-one cluster assignment
accuracy on selected collisions, despite the original JSON's `fga` field names.
It is not the endpoint-inventory FGA used in RQ1/RQ2.

The harness reconstructs request labels from the embedded endpoint inventory.
Original request-level human annotations were not supplied. Outputs go to
`runs/revision/collision/<run-id>/`; original evidence is retained unchanged.
