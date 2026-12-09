"""Inspect origin collisions in frozen output; does not rerun or change discovery."""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('docs', type=Path)
args = parser.parse_args()
docs = json.loads(args.docs.read_text(encoding='utf-8'))
ids = defaultdict(list)
all_endpoints = set()
for host_doc in docs:
    for group in host_doc['api_groups']:
        for method in group['methods']:
            endpoint = f"({method}){group['primary_path'].lstrip('/')}"
            ids[group['group_id']].append((host_doc['host'],endpoint))
            all_endpoints.add(endpoint)
overwrites = [entries for entries in ids.values() if len({h for h,_ in entries})>1]
print(json.dumps({'origin_scoped_method_path_count':len(all_endpoints),
                  'ids_reused_across_origins':len(overwrites),
                  'different_endpoints_at_same_id':sum(len({e for _,e in group})>1 for group in overwrites)},indent=2))
