"""Normalize EOF whitespace in authored files while preserving frozen evidence."""
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
configs=['.dockerignore','.gitattributes','.github/workflows/tests.yml','.gitignore','CITATION.cff','Dockerfile','examples/traffic.csv','pyproject.toml','requirements-lock.txt']
paths=list(ROOT.glob('*.md'))+list((ROOT/'docs').rglob('*.md'))+list((ROOT/'scripts').glob('*.py'))
paths += [ROOT/name for name in configs]
paths+=list((ROOT/'src/apisensor').glob('*.py'))+list((ROOT/'tests').glob('*.py'))
paths+=list((ROOT/'paper_artifact').glob('RQ*/*.py'))+list((ROOT/'paper_artifact').glob('RQ*/*.md'))
paths+=list((ROOT/'paper_artifact').glob('*.md'))+list((ROOT/'paper_artifact/baselines').glob('*'))
paths+=[p for p in (ROOT/'paper_artifact/scripts').glob('*.py') if p.name not in ('revision_experiments.py','concurrency_original.py')]
for path in paths:
    if path.is_file():
        text=path.read_text(encoding='utf-8')
        path.write_text(text.rstrip()+'\n',encoding='utf-8',newline='\n')
