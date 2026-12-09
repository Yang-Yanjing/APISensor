from __future__ import annotations

import argparse
import csv
import contextlib
import hashlib
import json
import logging
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__
from .engine import discover, endpoint_rows, openapi_document, parse_headers


def load_csv(path, origin=None):
    import pandas as pd
    frame = pd.read_csv(path, encoding='utf-8-sig', keep_default_na=False, dtype=str)
    frame.columns = [str(c).strip().lower() for c in frame.columns]
    aliases = {'request_method': 'method', 'request_url': 'url', 'headers': 'header', 'head': 'header',
               'request_headers': 'header', 'body': 'data', 'response': 'data', 'request_body': 'data'}
    for old, new in aliases.items():
        if old in frame and new not in frame:
            frame = frame.rename(columns={old: new})
    if len(set(frame.columns)) != len(frame.columns):
        raise ValueError('CSV has duplicate column names')
    missing = {'method', 'url'} - set(frame.columns)
    if missing:
        raise ValueError('Missing required CSV columns: ' + ', '.join(sorted(missing)))
    for name in ('header', 'data'):
        if name not in frame:
            frame[name] = ''
    for i, row in frame.iterrows():
        method = row['method'].strip().upper()
        if not method or not method.isalpha():
            raise ValueError(f'CSV row {i + 2}: invalid HTTP method')
        url = row['url'].strip()
        if not url:
            raise ValueError(f'CSV row {i + 2}: URL is empty')
        if not urlsplit(url).netloc:
            authority = origin or parse_headers(row['header']).get('host')
            if not authority:
                raise ValueError(f'CSV row {i + 2}: relative URL requires --origin or Host header')
            authority = authority if '://' in authority else 'https://' + authority
            url = authority.rstrip('/') + '/' + url.lstrip('/')
        if urlsplit(url).scheme not in ('http', 'https'):
            raise ValueError(f'CSV row {i + 2}: URL must use HTTP or HTTPS')
        frame.at[i, 'method'], frame.at[i, 'url'] = method, url
    return frame[['method', 'url', 'header', 'data']]


def main(argv=None):
    parser = argparse.ArgumentParser(description='Discover API endpoint candidates from HTTP traffic CSV')
    parser.add_argument('--version', action='version', version=__version__)
    sub = parser.add_subparsers(dest='command', required=True)
    run = sub.add_parser('discover', help='CSV -> endpoints.csv, endpoints.json, openapi.json')
    run.add_argument('input', type=Path)
    run.add_argument('-o', '--output', type=Path, default=Path('output/discovery'))
    run.add_argument('--origin', help='Origin for relative URLs, e.g. https://app.example')
    run.add_argument('--seed', type=int, default=42)
    run.add_argument('--verbose', action='store_true', help='Log legacy details; may include captured values')
    args = parser.parse_args(argv)
    # Re-exec once so Python hash randomization is fixed before discovery.
    if os.environ.get('APISENSOR_CLI_SEED') != str(args.seed):
        env = os.environ.copy()
        env.update(PYTHONHASHSEED=str(args.seed), APISENSOR_CLI_SEED=str(args.seed))
        import subprocess
        return subprocess.call([sys.executable, '-m', 'apisensor', *(argv if argv is not None else sys.argv[1:])], env=env)
    try:
        frame = load_csv(args.input, args.origin)
        args.output.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(level=logging.INFO if args.verbose else logging.ERROR)
        started = time.perf_counter()
        with contextlib.redirect_stdout(sys.stderr):
            _, groups = discover(frame, args.seed)
        endpoints = endpoint_rows(groups)
        manifest = {'tool': 'APISensor', 'version': __version__, 'profile': 'released-rq2',
                    'seed': args.seed, 'input_sha256': hashlib.sha256(args.input.read_bytes()).hexdigest(),
                    'input_requests': len(frame), 'endpoint_count': len(endpoints),
                    'missing_request_content_type': sum('content-type' not in parse_headers(v) for v in frame['header']),
                    'retained_observations': sum(r['observations'] for r in endpoints),
                    'elapsed_seconds': round(time.perf_counter() - started, 3),
                    'engine_sha256': hashlib.sha256((Path(__file__).parent / '_vendor/legacy.py').read_bytes()).hexdigest(),
                    'notice': 'Released filter requires request Content-Type. Header and payload values are omitted from endpoint exports.'}
        for name, content in [('endpoints', endpoints), ('openapi', openapi_document(endpoints)), ('manifest', manifest)]:
            (args.output / f'{name}.json').write_text(json.dumps(content, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        with (args.output / 'endpoints.csv').open('w', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=['origin', 'method', 'path', 'observations', 'query_keys', 'body_keys'])
            writer.writeheader()
            writer.writerows({**row, 'query_keys': json.dumps(row['query_keys']), 'body_keys': json.dumps(row['body_keys'])} for row in endpoints)
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, ImportError) as exc:
        print(f'apisensor: {exc}', file=sys.stderr)
        return 2
