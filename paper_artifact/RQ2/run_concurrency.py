"""Recreate the original 4 x 5 exact-Meta schedule experiment."""
import argparse
import hashlib
import importlib.util
import json
import shutil
import statistics
import sys
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--levels',nargs='+',type=int,choices=[1,2,4,6],default=[1,2,4,6])
parser.add_argument('--schedules',nargs='+',type=int,default=[42,43,44,45,46])
parser.add_argument('--run-id',default='current')
args=parser.parse_args()
if Path(args.run_id).name!=args.run_id: parser.error('Use a simple --run-id')
out=ROOT/'runs/RQ2-concurrency'/args.run_id
if out.exists(): parser.error('Output exists; choose a new --run-id')
spec=importlib.util.spec_from_file_location('frozen_concurrency',ROOT/'scripts/concurrency_original.py')
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.ROOT=ROOT
module.OUT=out
module.WORK=out/'work'
module.RESULTS=out/'results'
module.SOURCE_DIR=ROOT/'vendor/Meta'
module.SOURCE_SCRIPT=module.SOURCE_DIR/'APIGraphSense.py'
module.SOURCE_DATA=ROOT/'data/RQ2/Data/Standard.xlsx'
out.mkdir(parents=True)
module.RESULTS.mkdir()
shutil.copytree(module.SOURCE_DIR,module.WORK)
(module.WORK/'data/single').mkdir(parents=True)
frame=pd.read_excel(module.SOURCE_DATA)
rows=[]
for level in args.levels:
    for seed in args.schedules:
        row=module.run_one(frame,level,seed)
        rows.append(row)
        print(json.dumps(row),flush=True)
groups=[]
for level in args.levels:
    values=[r for r in rows if r['concurrency']==level]
    result={'concurrency':level,'runs':len(values)}
    for metric in ['pga','rga','fga','purity']:
        vals=[v['metrics'][metric] for v in values]
        result[metric+'_mean']=statistics.mean(vals)
        result[metric+'_sample_variance']=statistics.variance(vals) if len(vals)>1 else None
    groups.append(result)
(out/'summary.json').write_text(json.dumps({'algorithm_sha256':module.sha256(module.SOURCE_SCRIPT),
    'input_sha256':hashlib.sha256(module.SOURCE_DATA.read_bytes()).hexdigest(),'groups':groups},indent=2)+'\n',encoding='utf-8')
