"""Verify packaged evidence hashes and the original RQ1/RQ2 metric extracts (stdlib only)."""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    manifest = json.loads((ROOT / 'manifest.json').read_text(encoding='utf-8'))
    for entry in manifest:
        path = ROOT / entry['path']
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
            raise SystemExit(f'Hash mismatch: {path}')
    for rq in ['RQ1','RQ2']:
        records = json.loads((ROOT / 'results' / rq / 'original_metrics.json').read_text(encoding='utf-8'))
        for dataset, record in records.items():
            log = (ROOT / record['log']).read_text(encoding='utf-8')
            for key, label in [('pga','Precision'), ('rga','Recall'), ('fga','F1-Score'), ('purity','Purity')]:
                value = float(re.findall(rf'{label}\s*=\s*([\d.]+)', log)[-1])
                assert value == record['metrics'][key], (rq, dataset, key)
    print(f'PASS: {len(manifest)} packaged evidence/source files; archived metric excerpts agree.')
    print('This verifies saved evidence, not a fresh discovery run. Use run_legacy.py for that.')


if __name__ == '__main__':
    main()
