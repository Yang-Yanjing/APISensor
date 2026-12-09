"""Run an author-supplied baseline adapter, not an upstream native implementation."""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
mapping={
    'LogCluster':('BL1logCluster','logcluster.py'),
    'LogNgram':('BL2logNgram','logNgram.py'),
    'UniParser':('BL3UniParser','uniparser.py'),
    'LogPPT':('BL4logPPT','logPPT.py'),
    'APICARV':('B3APICARV','apicarv.py'),
    'APIDrain3':('B4Drain3','drain3_api_discovery.py'),
    'WebAPISearch':('B1webapisearch','webapisearch.py'),
    'Doc2Vec':('B2Doc2Vec','doc2vec.py'),
    'Optic':('Bt2Optic','Optic.py'),
    'mitmproxy2swagger':('Bt1Mitproxy2swagger','mitproxy2swagger.py'),
}
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--name',choices=sorted(mapping),required=True)
parser.add_argument('--rq',choices=['RQ1','RQ2'],default='RQ1')
parser.add_argument('--dataset',required=True)
parser.add_argument('--run-id',default='current')
args=parser.parse_args()
if not re.fullmatch(r'[\w.-]+',args.dataset) or not re.fullmatch(r'[\w.-]+',args.run_id):parser.error('Invalid identifier')
folder,name=mapping[args.name]
source=ROOT/'vendor/baselines'/args.rq/folder/name
if not source.is_file():parser.error('This adapter file is absent from the author release for that RQ')
book=ROOT/'data'/args.rq/'Data'/f'{args.dataset}.xlsx'
if not book.exists():parser.error('Import original benchmark workbooks first')
work=ROOT/'runs/baselines'/args.name/f'{args.rq}_{args.dataset}_{args.run_id}'
if work.exists():parser.error('Output exists; use a new --run-id')
(work/'Data').mkdir(parents=True)
shutil.copy2(book,work/'Data'/book.name)
target=work/folder
shutil.copytree(source.parent,target)
path=target/name
code=path.read_text(encoding='utf-8-sig')
code=re.sub(r'PipelineConfig\(project="[^"]+"\)',f'PipelineConfig(project="{args.dataset}")',code)
code=re.sub(r'^Proj\s*=\s*"[^"]+"',f'Proj = "{args.dataset}"',code,count=1,flags=re.M)
path.write_text(code,encoding='utf-8')
env=os.environ.copy()
env.update(PYTHONHASHSEED='42',PYTHONIOENCODING='utf-8',OMP_NUM_THREADS='4',MKL_NUM_THREADS='4')
started=time.perf_counter()
with (work/'stdout.log').open('w',encoding='utf-8') as log:
    proc=subprocess.run([sys.executable,str(path)],cwd=work,env=env,stdout=log,stderr=subprocess.STDOUT)
report={'baseline':args.name,'scope':'author artifact adapter','source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
        'executed_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'input_sha256':hashlib.sha256(book.read_bytes()).hexdigest(),
        'exit_code':proc.returncode,'elapsed_seconds':time.perf_counter()-started}
(work/'run.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps(report,indent=2))
raise SystemExit(proc.returncode)
