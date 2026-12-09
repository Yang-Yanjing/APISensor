"""Run frozen paper code on an original workbook in an isolated output directory."""
from __future__ import annotations
import argparse
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rq', choices=['RQ1', 'RQ2', 'Meta'], required=True)
    parser.add_argument('--dataset', required=True)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--run-id', default='current')
    args = parser.parse_args()
    if not re.fullmatch(r'[\w.-]+', args.dataset) or not re.fullmatch(r'[\w.-]+', args.run_id):
        parser.error('Use a simple dataset and run identifier')
    dataset_rq = 'RQ1' if args.rq == 'RQ1' else 'RQ2'
    book = ROOT / 'data' / dataset_rq / 'Data' / f'{args.dataset}.xlsx'
    if not book.is_file():
        parser.error('Missing original workbook. Run paper_artifact/scripts/prepare_data.py first.')
    work = ROOT / 'runs' / args.rq / f'{args.dataset}_seed{args.seed}_{args.run_id}'
    if work.exists():
        parser.error(f'Output exists: {work}. Use another --run-id to preserve earlier results.')
    work.mkdir(parents=True)
    for p in (ROOT / 'vendor' / args.rq).iterdir():
        if p.is_file():
            shutil.copy2(p, work / p.name)
    target = work / ('data/single/difyfinal.xlsx' if args.rq == 'Meta' else f'Data/{args.dataset}.xlsx')
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(book, target)
    source = work / 'APIGraphSense.py'
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    edits = []
    if args.rq != 'Meta':
        code = source.read_text(encoding='utf-8-sig')
        code, count = re.subn(r'^Proj\s*=\s*"[^"]+"', f'Proj = "{args.dataset}"', code, count=1, flags=re.M)
        if count != 1:
            raise ValueError('Expected exactly one Proj input selector')
        source.write_text(code, encoding='utf-8')
        edits = ['Proj input selector; UTF-8 newline serialization']
    env = os.environ.copy()
    env.update(PYTHONHASHSEED=str(args.seed), PYTHONIOENCODING='utf-8', OMP_NUM_THREADS='4', MKL_NUM_THREADS='4')
    launcher = ('import random, runpy, numpy as np, torch; '
                f'random.seed({args.seed}); np.random.seed({args.seed}); torch.manual_seed({args.seed}); '
                "runpy.run_path('APIGraphSense.py', run_name='__main__')")
    started = time.perf_counter()
    with (work / 'stdout.log').open('w', encoding='utf-8') as log:
        proc = subprocess.run([sys.executable, '-c', launcher], cwd=work, env=env, stdout=log, stderr=subprocess.STDOUT)
    log = (work / 'stdout.log').read_text(encoding='utf-8', errors='replace')
    metrics = {}
    for name, pattern in [('pga', 'Precision'), ('rga', 'Recall'), ('fga', 'F1-Score'), ('purity', 'Purity')]:
        values = re.findall(rf'{pattern}\s*=\s*([\d.]+)', log)
        metrics[name] = float(values[-1]) if values else None
    report = dict(rq=args.rq, dataset=args.dataset, seed=args.seed, exit_code=proc.returncode,
                  source_sha256=original_hash, executed_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                  input_sha256=hashlib.sha256(book.read_bytes()).hexdigest(), adapter_edits=edits,
                  elapsed_seconds=time.perf_counter()-started, python=sys.version, platform=sys.platform,
                  packages={k: importlib.metadata.version(k) for k in ['torch','torch-geometric','numpy','pandas','scikit-learn','drain3']},
                  metrics=metrics)
    archive_path = ROOT / 'results' / dataset_rq / 'original_metrics.json'
    if archive_path.exists():
        expected = json.loads(archive_path.read_text(encoding='utf-8'))
        if args.dataset in expected:
            report['archived_target'] = expected[args.dataset]['metrics']
            report['matches_archive_rounded_4dp'] = all(
                metrics[k] is not None and abs(metrics[k] - v) <= 0.000051 for k,v in report['archived_target'].items())
    (work / 'run.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))
    if proc.returncode or metrics.get('fga') is None:
        raise SystemExit(f'Run failed; inspect {work / "stdout.log"}')


if __name__ == '__main__':
    main()
