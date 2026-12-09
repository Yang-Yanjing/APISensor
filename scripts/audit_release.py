"""Check publishable files for accidental credentials and oversized Git blobs."""
import re
import subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
files=subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard','-z'],cwd=ROOT).decode().split('\0')
patterns=[r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',r'gh[pousr]_[A-Za-z0-9]{30,}',
          r'github_pat_[A-Za-z0-9_]{40,}',r'sk-[A-Za-z0-9_-]{32,}',
          r'eyJ[A-Za-z0-9_-]{12,}\.eyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}']
issues=[]
for name in sorted(set(files)):
    if not name:continue
    path=ROOT/name
    if not path.is_file():continue
    if path.stat().st_size>95_000_000:issues.append((name,'oversized file'))
    if path.suffix.lower() in ('.py','.json','.csv','.md','.yml','.yaml','.txt','.log','.cff','.toml'):
        text=path.read_text(encoding='utf-8',errors='replace')
        if any(re.search(pattern,text) for pattern in patterns):issues.append((name,'credential-like literal'))
if issues:
    for name,reason in issues:print(reason+': '+name)
    raise SystemExit(1)
print(f'PASS: scanned {len(set(files))-1} publishable files; no matched credential patterns or oversized blobs.')
