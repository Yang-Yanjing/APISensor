"""Collect actual local validation reports and refresh the evidence manifest."""
import hashlib
import json
import shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
PAPER=ROOT/'paper_artifact'
out=PAPER/'results/validation'
out.mkdir(parents=True,exist_ok=True)
for rq in ['RQ1','RQ2']:
    for path in sorted((PAPER/'runs'/rq).glob('*windows-check/run.json')):
        payload=json.loads(path.read_text(encoding='utf-8'))
        (out/f'{rq}_{payload["dataset"]}.json').write_text(json.dumps(payload,indent=2)+'\n',encoding='utf-8')
for src,name in [
    ('runs/RQ2-concurrency/packaging-check/summary.json','concurrency_smoke.json'),
    ('runs/revision/collision/packaging-config-check/collision_analysis.json','collision_smoke.json'),
    ('runs/revision/efficiency/packaging-config-check/efficiency_summary.json','efficiency_smoke.json'),
    ('runs/baselines/LogCluster/RQ1_memos_packaging-check/run.json','logcluster_smoke.json'),
    ('runs/revision/filter/packaging-check/filter_audit.json','filter_audit_smoke.json'),
]:
    p=PAPER/src
    if p.exists():
        payload=json.loads(p.read_text(encoding='utf-8'))
        # Collision case origins are pseudonymized in public packaging reports.
        if name=='collision_smoke.json':
            for row in payload:
                for case in row.get('representative_cases',[]):
                    case['origin']='[pseudonymized origin]'
        (out/name).write_text(json.dumps(payload,indent=2)+'\n',encoding='utf-8')
provenance=json.loads((PAPER/'SOURCE_PROVENANCE.json').read_text(encoding='utf-8'))
for item in provenance:
    if item['path']=='scripts/revision_experiments.py':
        item['edits']=['Optional resource import and Windows environment RSS fallback',
                       'Resolve original Drain3 ini from packaged vendor directory; fail if absent']
(PAPER/'SOURCE_PROVENANCE.json').write_text(json.dumps(provenance,indent=2)+'\n',encoding='utf-8')
import importlib.metadata
environment={item.metadata['Name']:item.version for item in importlib.metadata.distributions()}
(out/'python_packages.json').write_text(json.dumps(environment,indent=2,sort_keys=True)+'\n',encoding='utf-8')
manifest=[]
for folder in ['vendor','results','paper','scripts']:
    for p in sorted((PAPER/folder).rglob('*')):
        if p.is_file() and '__pycache__' not in p.parts:
            manifest.append({'path':str(p.relative_to(PAPER)).replace('\\','/'),
                             'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size})
(PAPER/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
print(f'Collected validation evidence; manifest covers {len(manifest)} files.')
