"""Portable launcher for the preserved revision harness; outputs stay under runs/."""
import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('experiment', choices=['filter', 'frequency', 'frequency-rq2', 'collision', 'efficiency'])
    parser.add_argument('--seeds', nargs='+', type=int, default=[42,43,44])
    parser.add_argument('--settings', nargs='+', default=['Standard','Interfere','Lexify'])
    parser.add_argument('--fractions', nargs='+', type=float, default=[0.1,0.25,0.5,0.75,1.0])
    parser.add_argument('--run-id', default='current')
    args = parser.parse_args()
    if Path(args.run_id).name != args.run_id:
        parser.error('Use a simple --run-id')
    output = ROOT / 'runs' / 'revision' / args.experiment / args.run_id
    if output.exists():
        parser.error('Output exists; choose a new --run-id')
    # Harness imports DAEGC from RQ1; point at frozen vendor via PYTHONPATH.
    env = os.environ.copy()
    env.update(APISENSOR_ARTIFACT=str(ROOT/'data'), APISENSOR_OUT=str(output),
               PYTHONHASHSEED='42', PYTHONIOENCODING='utf-8', OMP_NUM_THREADS='4', MKL_NUM_THREADS='4',
               PYTHONPATH=str(ROOT/'vendor'/'RQ1') + os.pathsep + env.get('PYTHONPATH',''))
    script = ROOT / 'scripts' / 'revision_experiments.py'
    cmd = [sys.executable, str(script), args.experiment, '--seeds', *map(str,args.seeds),
           '--settings', *args.settings, '--fractions', *map(str,args.fractions)]
    raise SystemExit(subprocess.call(cmd, env=env))


if __name__ == '__main__':
    main()
