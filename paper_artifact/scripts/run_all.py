"""Run the original nine benchmark settings sequentially; preserve each report."""
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--run-id', required=True)
parser.add_argument('--seed', type=int, default=42)
parser.add_argument('--rq', choices=['RQ1','RQ2','all'], default='all')
args = parser.parse_args()
for rq, names in [('RQ1',['train-ticket','humhub','memos','overleaf','nextcloud','dify']),
                  ('RQ2',['Standard','Interfere','Lexify'])]:
    if args.rq not in (rq,'all'):
        continue
    for name in names:
        if (ROOT/'runs'/rq/f'{name}_seed{args.seed}_{args.run_id}'/'run.json').exists():
            print(f'SKIP saved run: {rq}/{name}', flush=True)
            continue
        subprocess.run([sys.executable,str(ROOT/'scripts/run_legacy.py'),'--rq',rq,
                        '--dataset',name,'--seed',str(args.seed),'--run-id',args.run_id],check=True)
