"""Response-filter variant used by the local revision; distinct from original RQ2."""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--dataset',choices=['Standard','Interfere','Lexify'],required=True)
parser.add_argument('--seed',type=int,default=42)
parser.add_argument('--run-id',default='current')
args=parser.parse_args()
if Path(args.run_id).name!=args.run_id: parser.error('Use a simple --run-id')
work=ROOT/'runs/RQ2-corrected'/f'{args.dataset}_seed{args.seed}_{args.run_id}'
if work.exists(): parser.error('Output exists; choose a new --run-id')
os.environ['APISENSOR_ARTIFACT']=str(ROOT/'data')
os.environ['APISENSOR_OUT']=str(work/'filter')
spec=importlib.util.spec_from_file_location('revision_experiments',ROOT/'scripts/revision_experiments.py')
module=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=module
spec.loader.exec_module(module)
book=ROOT/'data/RQ2/Data'/f'{args.dataset}.xlsx'
records,truths,metadata=module.load_records(book)
indices=sorted({r.row_index for r in records if module.conservative_filter(r)[0]})
frame=pd.read_excel(book)
filtered=frame.loc[indices].copy().reset_index(drop=True)
truth_values=frame.iloc[:,4].dropna().tolist()
filtered.iloc[:,4]=None
filtered.iloc[:len(truth_values),4]=truth_values
work.mkdir(parents=True,exist_ok=True)
for source in (ROOT/'vendor/RQ2').iterdir():
    if source.is_file():shutil.copy2(source,work/source.name)
(work/'Data').mkdir()
filtered.to_excel(work/'Data'/f'{args.dataset}.xlsx',index=False)
path=work/'APIGraphSense.py'
code=path.read_text(encoding='utf-8')
code=re.sub(r'^Proj\s*=\s*"[^"]+"',f'Proj = "{args.dataset}"',code,count=1,flags=re.M)
begin=code.index('        has_content_type = False',code.index('def extract_key_value'))
end=code.index("        path_parts = parsed_url.path.split('/')",begin)
code=code[:begin]+'        # Prepared response-oriented filter; no LOPO classifier.\n'+code[end:]
path.write_text(code,encoding='utf-8')
env=os.environ.copy()
env.update(PYTHONHASHSEED=str(args.seed),PYTHONIOENCODING='utf-8',OMP_NUM_THREADS='4',MKL_NUM_THREADS='4')
launcher=('import random,runpy,numpy as np,torch; '
          f'random.seed({args.seed}); np.random.seed({args.seed}); torch.manual_seed({args.seed}); '
          "runpy.run_path('APIGraphSense.py',run_name='__main__')")
started=time.perf_counter()
with (work/'stdout.log').open('w',encoding='utf-8') as log:
    proc=subprocess.run([sys.executable,'-c',launcher],cwd=work,env=env,stdout=log,stderr=subprocess.STDOUT)
text=(work/'stdout.log').read_text(encoding='utf-8',errors='replace')
metrics={}
for name,label in [('pga','Precision'),('rga','Recall'),('fga','F1-Score'),('purity','Purity')]:
    values=re.findall(rf'{label}\s*=\s*([\d.]+)',text)
    metrics[name]=float(values[-1]) if values else None
report={'profile':'response-oriented revision','dataset':args.dataset,'seed':args.seed,
        'retained_rows':len(filtered),'removed_rows':len(frame)-len(filtered),
        'input_sha256':hashlib.sha256(book.read_bytes()).hexdigest(),'metrics':metrics,
        'elapsed_seconds':time.perf_counter()-started,'exit_code':proc.returncode}
(work/'run.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps(report,indent=2))
raise SystemExit(proc.returncode if metrics.get('fga') is not None else 1)
