import subprocess
import sys
from pathlib import Path

raise SystemExit(subprocess.call([sys.executable, str(Path(__file__).resolve().parents[1]/'scripts/run_legacy.py'), '--rq','RQ1',*sys.argv[1:]]))
