# Capture CSV format

One row is one observed HTTP request, with its associated captured payload.
UTF-8 and UTF-8 BOM are supported; cells containing commas/newlines use CSV quoting.

| Canonical name | Accepted aliases | Meaning |
|---|---|---|
| `method` | `request_method` | HTTP method (normalized to uppercase) |
| `url` | `request_url` | Full HTTP(S) URL; relative URLs need `--origin` or Host |
| `header` | `headers`, `head`, `request_headers` | Captured request header text or JSON object |
| `data` | `body`, `response`, `request_body` | Observed payload string used for behavioral features |

The original paper workbooks store complete request text in `head` and complete
response text in `data`. Their fifth `ground_truth` column is an inventory of
endpoints, not row labels. The CSV tool discards additional columns and invokes
discovery with exactly four fields, keeping ground truth out of inference.
Do not put a reference endpoint into `url`; use the URL that was actually observed.

```csv
method,url,headers,body
GET,https://demo.example/api/items/101,"{""Content-Type"":""application/json""}","{""id"":101}"
```

The original algorithm filters request records lacking request Content-Type.
Missing fields are not synthesized. In a new capture, record the actual headers
and expect the original filter's GET/HEAD limitation. `manifest.json` reports how
many input requests lack this header. The tool's preprocessing is intentionally
identical to the released pipeline; the response-filter paper revision has its
own runner and result targets.

Export from an original workbook without labels:

```bash
python paper_artifact/scripts/export_csv.py paper_artifact/data/RQ1/Data/memos.xlsx output/memos.csv
apisensor discover output/memos.csv -o output/memos
```

`endpoints.json` is the authoritative origin-scoped inventory. OpenAPI combines
identical method/path shapes at different origins using `x-apisensor-origins`.
WebDAV methods are retained under `x-apisensor-methods`, since OpenAPI's fixed
operation fields do not cover them. Response codes, required query parameters,
authentication and side effects are not inferred or validated.
