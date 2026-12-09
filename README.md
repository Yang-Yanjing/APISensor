# APISensor

**Discover Web API endpoints from captured HTTP traffic.**

[Paper](https://arxiv.org/abs/2603.23852) · [arXiv PDF](https://arxiv.org/pdf/2603.23852) ·
[中文说明](README_zh.md) · [Paper artifact and reproduction guide](paper_artifact/README.md) ·
[Comparison details](docs/COMPARISON.md)

APISensor turns request/response records into an inventory of observed
`origin + HTTP method + path template` candidates. It filters traffic,
normalizes identifiers, mines structural templates with Drain3 and refines
groups with DAEGC. The command-line tool wraps the author's released RQ2
implementation; the original code and evaluation targets are preserved in
`paper_artifact/`.

## Quick start

Use Python 3.10, 3.11 or 3.12. CPU execution is supported.

```bash
git clone https://github.com/Yang-Yanjing/APISensor.git
cd APISensor
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows PowerShell instead: .\.venv\Scripts\Activate.ps1
pip install -e .
apisensor discover examples/traffic.csv -o output/demo
```

The example contains six synthetic requests and produces three endpoint
candidates, retaining five observations and excluding one static JS request:

```text
GET   demo.example   /api/v1/items/{numeric_id}
POST  demo.example   /api/v1/items
GET   other.example  /api/v1/items/{numeric_id}
```

For your own capture:

```bash
apisensor discover traffic.csv -o output/my-app --seed 42
# Relative URL paths need an origin (or a Host request header):
apisensor discover traffic.csv --origin https://app.example -o output/my-app
# Equivalent Python module invocation:
python -m apisensor discover traffic.csv -o output/my-app
```

## CSV input and output

UTF-8 CSV uses `method`, `url`, `headers`, `body` columns. `method` and `url`
are required. `headers` contains a JSON object or captured multiline HTTP
request headers. `body` is the observed payload text. When converting the
original paper workbooks, `head` contains the captured request and `data`
contains the captured response; these original column names are also accepted.
Aliases and capture details are listed in [CSV_FORMAT.md](docs/CSV_FORMAT.md).

The released request-header filter requires a request `Content-Type`. A
GET/HEAD request without that header can be discarded. The tool retains this
behavior for compatibility with the original implementation; missing values
are reported in the run manifest. The response-filter revision is an explicit
separate experiment under `paper_artifact/RQ2/`.

| Output | Contents |
|---|---|
| `endpoints.csv` | Origin, method, parameterized path, observations, observed key names |
| `endpoints.json` | The same endpoint inventory in structured form |
| `openapi.json` | OpenAPI 3.0 candidate paths; parameter constraints and responses need validation |
| `manifest.json` | Input/engine hashes, seed, counts, configuration and runtime |

Query values, request headers and payload values are omitted from the normal
export. Discovery runs locally without calling captured endpoints. Captured
paths and optional verbose diagnostics can still contain application data.
Treat generated specifications as observed candidates: authorization, side
effects and executable schemas require validation before use by an agent.

## Comparison with discovery and API reverse-engineering methods

The following FGA (%) values are the author's **reported original six-project
benchmark**, not a new test of the current upstream tools. Saved APISensor
metrics are backed by [original log excerpts](paper_artifact/results/RQ1/logs).
The full PGA/RGA/FGA table is available as
[CSV](paper_artifact/results/RQ1/paper_comparison.csv). Fresh-run matches and
remaining differences are documented in
[reproduction notes](paper_artifact/REPRODUCTION_NOTES.md).

| Method | Train-Ticket | HumHub | Memos | Overleaf | Nextcloud | Dify |
|---|---:|---:|---:|---:|---:|---:|
| Optic | 76.15 | 14.81 | 70.27 | 40.38 | 20.69 | 19.87 |
| mitmproxy2swagger | 15.29 | 85.71 | 71.43 | 55.65 | 70.18 | 57.42 |
| LogCluster | 92.86 | **94.74** | 83.02 | 29.09 | 48.28 | 65.48 |
| LogNgram | 92.86 | 78.26 | 86.21 | 62.63 | 88.37 | 79.82 |
| UniParser | 92.86 | 78.26 | 82.14 | 70.73 | 88.37 | 79.28 |
| LogPPT | 92.86 | 78.26 | 86.21 | 62.63 | 88.37 | 79.82 |
| LogPPT (GPT5) | 28.57 | 78.26 | 28.07 | 40.48 | 41.86 | 47.06 |
| WebAPISearch | 44.44 | 58.06 | 24.24 | 42.31 | 60.61 | 15.75 |
| APID2Spec | 92.86 | 78.26 | 68.09 | 64.44 | 85.71 | 69.43 |
| APICARV | 92.86 | 78.26 | 86.21 | 62.63 | 88.37 | 79.82 |
| APIDrain3 | 92.86 | 90.00 | 82.14 | 62.50 | 76.92 | 79.82 |
| **APISensor** | 91.67 | 92.31 | **98.04** | **96.77** | **92.31** | **98.34** |

APISensor's reported mean PGA/RGA/FGA is **95.92 / 94.36 / 94.91%**, ranking
first in FGA on four applications. On Train-Ticket, several baselines reach
92.86%, above APISensor's 91.67%.

How the tools fit different workflows:

| Tool / family | Typical input | Main output / role |
|---|---|---|
| **APISensor** | Captured traffic CSV; original workbook via paper runners | Grouped endpoint inventory and candidate OpenAPI |
| [mitmproxy2swagger](https://github.com/alufers/mitmproxy2swagger) | mitmproxy capture or HAR | Reverse-engineered OpenAPI; path parameters configured through URL prefixes |
| [Optic](https://github.com/opticdev/optic) | OpenAPI and observed traffic | Specification validation, diffing and testing |
| [APICARV](https://github.com/yrahulkr/apicarver) | UI-driven tests and captured interactions | API test/specification carving |
| [Drain3](https://github.com/logpai/Drain3) and log parsers | Text records | Templates; require HTTP adaptation for endpoint inventory |
| Documentation-based discovery | Documentation and queries | Described endpoints; additional information compared with traffic-only input |

The benchmark includes artifact-specific adapters. Several supplied baseline
scripts are simplified traffic pipelines and are not the original upstream
neural models or UI harnesses. Upstream projects serve different tasks; see
[comparison scope and sources](docs/COMPARISON.md) before drawing conclusions
about their current releases.

## Reproduce the paper

Start with the [priority-ordered artifact guide](paper_artifact/README.md).
Original RQ1/RQ2 logs, later revised-filter results, collision experiments,
efficiency measurements and fresh packaging runs have separate folders.

```bash
python paper_artifact/scripts/verify_archive.py
python paper_artifact/scripts/prepare_data.py --archive /path/to/APIDiscovery.zip
python paper_artifact/RQ1/run.py --dataset memos --run-id first
python paper_artifact/RQ2/run.py --dataset Standard --run-id first
```

The original traffic ZIP is available from the author's
[Figshare release](https://figshare.com/s/3cd5647be82946acef85).
Original private workbooks and complete logs are kept locally and excluded
from Git; public evidence contains metric excerpts and file hashes.

## Docker and tests

```bash
docker build -t apisensor .
docker run --rm -v "$PWD:/data" apisensor discover examples/traffic.csv -o output/demo
python -m unittest discover -s tests -v
```

The Dockerfile uses Python 3.10; the packaging smoke tests also run on Windows
with Python 3.12. Original graph processing may use several GB of RAM on large
groups. See [RQ4](paper_artifact/RQ4/README.md) for measured costs.

## Cite

```bibtex
@article{yang2026apisensor,
  title={APISENSOR: Robust Discovery of Web API from Runtime Traffic Logs},
  author={Yang, Yanjing and Zhong, Chenxing and Han, Ke and Cheng, Zeru and
          Xu, Jinwei and Zhou, Xin and Zhang, He and Liu, Bohan},
  journal={arXiv preprint arXiv:2603.23852},
  year={2026},
  doi={10.48550/arXiv.2603.23852}
}
```

MIT license; see [LICENSE](LICENSE). Third-party dependencies retain their own
licenses. Paper and data access are linked to their author releases.
