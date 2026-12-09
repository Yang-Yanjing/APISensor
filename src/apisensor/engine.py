"""IO adapter around the released RQ2 discovery implementation.

The frozen source is kept intact. Only the import-time Windows stream wrapper
and file logger are disabled in memory. Discovery is called without labels.
"""
from __future__ import annotations

import ast
import hashlib
import json
import logging
import random
import re
import sys
import types
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit


def load_engine(source: Path | None = None):
    source = source or Path(__file__).parent / "_vendor" / "legacy.py"
    sys.path.insert(0, str(source.parent))
    code = source.read_text(encoding="utf-8-sig")
    code = code.replace("if sys.platform.startswith('win'):", "if False:  # adapter owns streams", 1)
    # Keep imports and algorithm bodies unchanged; the CLI owns log destinations.
    begin = code.find('LOG_DIR = "logs"')
    end = code.find('logger = logging.getLogger(__name__)', begin)
    if begin >= 0 and end > begin:
        code = code[:begin] + code[end:]
    module = types.ModuleType("_apisensor_legacy")
    module.__file__ = str(source.resolve())
    exec(compile(code, str(source), "exec"), module.__dict__)
    return module


def parse_headers(value):
    if isinstance(value, dict):
        return {str(k).lower(): str(v) for k, v in value.items()}
    text = str(value or "")
    for parse in (json.loads, ast.literal_eval):
        try:
            obj = parse(text)
            if isinstance(obj, dict):
                return {str(k).lower(): str(v) for k, v in obj.items()}
        except (ValueError, SyntaxError, TypeError):
            pass
    result = {}
    for line in text.replace('_x000D_', '\n').splitlines():
        if ':' in line and not line.startswith(('GET ', 'POST ', 'HTTP/')):
            k, v = line.split(':', 1)
            result[k.strip().lower()] = v.strip()
    return result


def discover(frame, seed=42, source=None):
    import numpy as np
    import torch
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.set_num_threads(min(4, torch.get_num_threads()))
    module = load_engine(source)
    # Exactly four positional inputs. No labels are supplied to discovery.
    groups, _ = module.improved_api_discovery(frame[['method', 'url', 'header', 'data']])
    return module, groups


def endpoint_rows(groups):
    rows = {}
    for origin, result in groups.items():
        for _, samples in result['api_groups'].items():
            if not samples:
                continue
            method = Counter(s['method'] for s in samples).most_common(1)[0][0]
            path = Counter(s['path'] for s in samples).most_common(1)[0][0]
            if '://' in path:
                path = urlsplit(path).path
            path = '/' + path.lstrip('/')
            key = (origin, method.upper(), path)
            row = rows.setdefault(key, dict(origin=origin, method=method.upper(), path=path,
                                           observations=0, query_keys=set(), body_keys=set()))
            row['observations'] += len(samples)
            for sample in samples:
                row['query_keys'].update(sample.get('parameters', {}))
                data = sample.get('data')
                if isinstance(data, dict):
                    row['body_keys'].update(str(k) for k in data)
                elif isinstance(data, str):
                    try:
                        body = json.loads(data)
                        if isinstance(body, dict):
                            row['body_keys'].update(body)
                    except ValueError:
                        pass
    for row in rows.values():
        row['query_keys'] = sorted(row['query_keys'])
        row['body_keys'] = sorted(row['body_keys'])
    return sorted(rows.values(), key=lambda r: (r['origin'], r['path'], r['method']))


def openapi_document(rows):
    doc = {'openapi': '3.0.3', 'info': {'title': 'APISensor observed endpoints', 'version': '0.1.0'},
           'paths': {}, 'x-apisensor': {'inferred_from_observations': True,
                                      'parameter_constraints_validated': False}}
    valid_methods = {'get', 'put', 'post', 'delete', 'options', 'head', 'patch', 'trace'}
    for row in rows:
        path_item = doc['paths'].setdefault(row['path'], {})
        method = row['method'].lower()
        if method not in valid_methods:
            path_item.setdefault('x-apisensor-methods', []).append(row)
            continue
        operation = path_item.setdefault(method, {
            'summary': 'Observed endpoint candidate',
            'responses': {'default': {'description': 'Observed response; schema not inferred'}},
            'parameters': [{'name': name, 'in': 'path', 'required': True, 'schema': {'type': 'string'}}
                           for name in dict.fromkeys(re.findall(r'\{([^}]+)\}', row['path']))],
            'x-apisensor-origins': [], 'x-apisensor-observations': 0,
        })
        operation['x-apisensor-origins'].append(row['origin'])
        operation['x-apisensor-observations'] += row['observations']
        operation['x-apisensor-query-keys'] = sorted(set(operation.get('x-apisensor-query-keys', [])) | set(row['query_keys']))
    return doc
