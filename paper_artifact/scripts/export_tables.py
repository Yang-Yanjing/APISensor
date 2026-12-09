"""Export author-supplied LaTeX result tables, retaining their evidence status."""
import argparse
import csv
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('tex', type=Path)
args = parser.parse_args()
source=args.tex.read_text(encoding='utf-8')
blocks=re.findall(r'\\begin\{table\*?\}.*?\\end\{table\*?\}',source,re.S)
projects=['Train-Ticket','HumHub','Memos','Overleaf','Nextcloud','Dify']
for block in blocks:
    if 'Performance of API Discovery on different projects' not in block:
        continue
    rows=[]
    for line in block.split('\\\\'):
        numbers=re.findall(r'(?<![\w.])\d+\.\d{2}(?!\d)',line)
        if len(numbers)!=18:
            continue
        name=line.split('&',1)[0]
        name=re.sub(r'\\(?:noalign|hline).*?\n','',name,flags=re.S).strip()
        name=name.replace('\\APIGH','APISensor').strip()
        name=name.splitlines()[-1].strip()
        for i,project in enumerate(projects):
            rows.append(dict(method=name,project=project,pga=numbers[i*3],rga=numbers[i*3+1],fga=numbers[i*3+2],status='reported_original_paper'))
    target=ROOT/'results/RQ1/paper_comparison.csv'
    with target.open('w',newline='',encoding='utf-8') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    print(f'Exported {len(rows)} rows to {target}')
    break
for block in blocks:
    if '\\label{tab:ablation}' in block:
        (ROOT/'results/RQ3/original_ablation_table.tex').write_text(block+'\n',encoding='utf-8')
        (ROOT/'results/RQ3/original_ablation_source.json').write_text(json.dumps({
            'source_file':args.tex.name,'source_sha256':hashlib.sha256(args.tex.read_bytes()).hexdigest(),
            'status':'reported_original_paper_only','missing':['original ablation runner','per-run logs','original RQ3 workbook labels'],
            'notice':'RQ3 directory in the author ZIP is empty; this table is preserved, not independently rerun.'},indent=2)+'\n',encoding='utf-8')
