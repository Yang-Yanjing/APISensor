# Comparison scope and sources

The README's numerical table is exported from the author's original manuscript.
It is also reported in [arXiv v1](https://arxiv.org/abs/2603.23852v1).
[Machine-readable table](../paper_artifact/results/RQ1/paper_comparison.csv).
These numbers describe the historical benchmark adaptations and have not been
recomputed against the latest native upstream releases during packaging.

The supplied baseline scripts use traffic-specific normalizers and clustering
adapters. For example, the archived `apicarv.py` is a Python traffic pipeline,
not the upstream Java/UI carving implementation. The names UniParser, LogPPT,
WebAPISearch and APID2Spec must likewise not imply that the original learned
models, prompts or documentation inputs were independently recovered. Several
versions and settings are absent from the original release. The packaged
baseline runners explicitly identify themselves as author artifact adapters.

Primary sources for workflow descriptions (checked 2026-12-09):

| Method | Upstream source | Intended role |
|---|---|---|
| Optic | [opticdev/optic](https://github.com/opticdev/optic) | OpenAPI linting, diffing and testing; repository archived January 2026 |
| mitmproxy2swagger | [alufers/mitmproxy2swagger](https://github.com/alufers/mitmproxy2swagger) | Reverse-engineer OpenAPI from mitmproxy/HAR captures |
| APICARV | [yrahulkr/apicarver](https://github.com/yrahulkr/apicarver) | Carve API tests/specifications from UI-driven traffic |
| Drain3 | [logpai/Drain3](https://github.com/logpai/Drain3) | Streaming template mining, adapted here to HTTP paths |

The table includes documentation-driven references and traffic tools that use
different information. It supports comparison within the reported benchmark,
not a claim that all methods received identical native inputs or that APISensor
replaces request capture, active crawling, or API testing.

The original noise experiment and later response-filter revision are separate
configurations. The original Standard/Interfere/Lexify FGA is 91.06/90.51/82.95%;
the later single-seed response-filter FGA is 63.58/54.95/50.33%. Both are
preserved under [RQ2](../paper_artifact/RQ2/README.md).
