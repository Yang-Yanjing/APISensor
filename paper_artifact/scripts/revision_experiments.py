from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import json
import math
import os
import random
import re
try:
    import resource
except ImportError:
    resource = None
import shutil
import statistics
import sys
import threading
import time
import warnings
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence
from urllib.parse import parse_qs, unquote, urlparse

import numpy as np
import pandas as pd
import psutil
import torch
import torch.nn.functional as torch_f
from drain3 import TemplateMiner
from drain3.template_miner_config import TemplateMinerConfig
from scipy.optimize import linear_sum_assignment
from sklearn.cluster import KMeans
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import davies_bouldin_score, silhouette_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

warnings.filterwarnings("ignore", category=ConvergenceWarning)


ARTIFACT = Path(os.environ.get("APISENSOR_ARTIFACT", "/artifact/APIGraphSense"))
OUT = Path(os.environ.get("APISENSOR_OUT", "/runs/results"))
OUT.mkdir(parents=True, exist_ok=True)

STATIC_EXTENSIONS = {
    ".js", ".css", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".svg",
    ".woff", ".woff2", ".ttf", ".eot", ".webp", ".xml", ".rss", ".bmp",
    ".tif", ".tiff", ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt",
    ".pptx", ".zip", ".rar", ".7z", ".tar", ".gz", ".mp3", ".mp4",
    ".avi", ".mov", ".wmv", ".flv", ".mkv", ".md", ".html", ".htm",
    ".txt",
}
STATIC_PATH_MARKERS = {
    "/assets/", "/static/", "/images/", "/img/", "/icons/", "/logo/",
    "/_assets/", "/css/", "/js/", "/fonts/", "/media/", "/videos/",
    "/audio/", "/docs/", "/files/", "/public/", "/resources/", "/content/",
    "/themes/", "/skins/", "/templates/", "/avatars/", "/thumbnails/",
    "/banners/", "/favicons/", "/packages/",
}
STATIC_CONTENT_TYPES = {
    "text/css", "text/html", "application/javascript", "application/xml",
    "application/rss+xml", "image/svg+xml", "image/x-icon",
    "image/vnd.microsoft.icon", "application/pdf", "application/msword",
    "application/zip", "application/x-rar-compressed", "application/x-7z-compressed",
    "application/gzip", "application/x-tar",
}
STATIC_CONTENT_PREFIXES = ("image/", "font/", "audio/", "video/")
HTTP_METHODS = {
    "GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "PROPFIND",
    "PROPPATCH", "COPY", "MKCOL", "REPORT",
}


@dataclass(frozen=True)
class TruthSpec:
    method: str
    path: str

    @property
    def label(self) -> str:
        return f"({self.method}){self.path}"


@dataclass
class RequestRecord:
    method: str
    url: str
    origin: str
    path: str
    request: str
    response: str
    truth: TruthSpec | None
    row_index: int


def write_json(name: str, payload: object) -> None:
    (OUT / name).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def clean_path(value: str) -> str:
    value = unquote(value or "")
    value = re.sub(r"/+", "/", value)
    return value.strip("/")


def parse_truth(value: object) -> TruthSpec | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    match = re.match(r"^\(([^)]+)\)(.*)$", str(value).strip())
    if not match:
        return None
    method = match.group(1).strip().upper()
    path = match.group(2).strip()
    if path.startswith(("http://", "https://")):
        path = urlparse(path).path
    path = clean_path(path)
    return TruthSpec(method=method, path=path)


def truth_specificity(spec: TruthSpec) -> tuple[int, int]:
    segments = spec.path.split("/") if spec.path else []
    literals = sum(not (part.startswith("{") and part.endswith("}")) for part in segments)
    return literals, len(segments)


def path_matches(spec_path: str, concrete_path: str) -> bool:
    expected = clean_path(spec_path).split("/") if clean_path(spec_path) else []
    observed = clean_path(concrete_path).split("/") if clean_path(concrete_path) else []
    if len(expected) != len(observed):
        return False
    for expected_part, observed_part in zip(expected, observed):
        if expected_part.startswith("{") and expected_part.endswith("}"):
            if not observed_part:
                return False
        elif expected_part != observed_part:
            return False
    return True


def predicted_matches_truth(predicted: str, truth: str) -> bool:
    predicted_parts = clean_path(predicted).split("/") if clean_path(predicted) else []
    truth_parts = clean_path(truth).split("/") if clean_path(truth) else []
    if len(predicted_parts) != len(truth_parts):
        return False
    for pred_part, truth_part in zip(predicted_parts, truth_parts):
        pred_wild = pred_part.startswith("{") and pred_part.endswith("}")
        truth_wild = truth_part.startswith("{") and truth_part.endswith("}")
        if truth_wild:
            if not pred_wild:
                return False
        elif pred_wild or pred_part != truth_part:
            return False
    return True


def effective_paths(url: str) -> list[str]:
    parsed = urlparse(url)
    paths = [clean_path(parsed.path)]
    query = parse_qs(parsed.query)
    route = query.get("r", [])
    if route:
        paths.append(clean_path(route[-1]))
    return list(dict.fromkeys(paths))


def parse_headers(raw: str) -> tuple[dict[str, str], str]:
    text = "" if raw is None else str(raw)
    if not text or text.lower() == "nan":
        return {}, ""
    try:
        candidate = ast.literal_eval(text)
        if isinstance(candidate, dict):
            return {str(k).lower(): str(v) for k, v in candidate.items()}, ""
    except (ValueError, SyntaxError):
        pass
    text = (
        text.replace("_x000D_\r\n", "\n")
        .replace("_x000D_\n", "\n")
        .replace("_x000D_", "\n")
        .replace("\r\n", "\n")
    )
    head, separator, body = text.partition("\n\n")
    headers: dict[str, str] = {}
    for line in head.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        headers[key.strip().lower()] = value.strip()
    return headers, body if separator else ""


def response_metadata(raw: str) -> tuple[str, str]:
    text = "" if raw is None else str(raw)
    text = (
        text.replace("_x000D_\r\n", "\n")
        .replace("_x000D_\n", "\n")
        .replace("_x000D_", "\n")
        .replace("\r\n", "\n")
    )
    first = text.splitlines()[0].strip() if text.splitlines() else ""
    status_match = re.match(r"^HTTP/\S+\s+(\d{3})", first)
    status = status_match.group(1) if status_match else ""
    headers, _ = parse_headers(text)
    content_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
    return status, content_type


def request_content_type(raw: str) -> str:
    headers, _ = parse_headers(raw)
    return headers.get("content-type", "").split(";", 1)[0].strip().lower()


def load_records(path: Path) -> tuple[list[RequestRecord], list[TruthSpec], dict]:
    started = time.perf_counter()
    frame = pd.read_excel(path)
    if len(frame.columns) < 4:
        raise ValueError(f"Expected at least four columns in {path}")
    truths = {
        spec
        for spec in (parse_truth(value) for value in frame.iloc[:, 4].tolist())
        if spec is not None
    } if len(frame.columns) >= 5 else set()
    truths_by_method: dict[str, list[TruthSpec]] = defaultdict(list)
    for truth in truths:
        truths_by_method[truth.method].append(truth)
    for method in truths_by_method:
        truths_by_method[method].sort(key=truth_specificity, reverse=True)

    records: list[RequestRecord] = []
    for index, row in frame.iterrows():
        method = str(row.iloc[0]).strip().upper() if pd.notna(row.iloc[0]) else ""
        url = str(row.iloc[1]).strip() if pd.notna(row.iloc[1]) else ""
        request = str(row.iloc[2]) if pd.notna(row.iloc[2]) else ""
        response = str(row.iloc[3]) if pd.notna(row.iloc[3]) else ""
        if not url:
            continue
        parsed = urlparse(url)
        path_candidates = effective_paths(url)
        matched = None
        for truth in truths_by_method.get(method, []):
            if any(path_matches(truth.path, candidate) for candidate in path_candidates):
                matched = truth
                break
        records.append(
            RequestRecord(
                method=method,
                url=url,
                origin=parsed.netloc.lower(),
                path=path_candidates[-1] if len(path_candidates) > 1 else path_candidates[0],
                request=request,
                response=response,
                truth=matched,
                row_index=int(index),
            )
        )
    try:
        display_path = str(path.relative_to(ARTIFACT))
    except ValueError:
        display_path = str(path)
    metadata = {
        "file": display_path,
        "sha256": file_sha256(path),
        "rows": int(len(frame)),
        "parsed_records": len(records),
        "ground_truth_endpoints": len(truths),
        "matched_valid_requests": sum(record.truth is not None for record in records),
        "load_seconds": time.perf_counter() - started,
    }
    return records, sorted(truths, key=lambda item: item.label), metadata


def has_static_extension(path: str) -> bool:
    lower = path.lower()
    return any(lower.endswith(extension) for extension in STATIC_EXTENSIONS)


def is_static_content_type(content_type: str) -> bool:
    value = content_type.lower().split(";", 1)[0].strip()
    return value in STATIC_CONTENT_TYPES or value.startswith(STATIC_CONTENT_PREFIXES)


def legacy_filter(record: RequestRecord) -> tuple[bool, str]:
    """Return (retained, reason) for the implementation shipped in the artifact."""
    path = "/" + clean_path(record.path)
    lower = path.lower()
    if path == "/":
        return False, "root"
    if "index.php" in record.url.lower():
        return False, "index.php"
    if has_static_extension(path) or "rss.xml" in record.url.lower():
        return False, "static_extension"
    if any(marker in lower for marker in STATIC_PATH_MARKERS) and has_static_extension(path):
        return False, "static_path"
    content_type = request_content_type(record.request)
    if not content_type:
        return False, "missing_request_content_type"
    if is_static_content_type(content_type):
        return False, "request_content_type"
    return True, "retained"


def conservative_filter(record: RequestRecord) -> tuple[bool, str]:
    """Response-oriented revision: a missing request Content-Type is never exclusionary."""
    path = "/" + clean_path(record.path)
    lower = path.lower()
    if path == "/":
        return False, "root"
    if has_static_extension(path) or "rss.xml" in record.url.lower():
        return False, "static_extension"
    if any(marker in lower for marker in STATIC_PATH_MARKERS) and has_static_extension(path):
        return False, "static_path"
    _, response_type = response_metadata(record.response)
    if response_type and is_static_content_type(response_type):
        return False, "response_content_type"
    return True, "retained"


def audit_one(path: Path) -> dict:
    records, truths, metadata = load_records(path)
    result: dict[str, object] = {"dataset": metadata, "truth_count": len(truths)}
    for name, predicate in (("legacy", legacy_filter), ("conservative", conservative_filter)):
        valid = [record for record in records if record.truth is not None]
        non_api = [record for record in records if record.truth is None]
        decisions = [(record, *predicate(record)) for record in records]
        removed_valid = [item for item in decisions if item[0].truth is not None and not item[1]]
        retained_non_api = [item for item in decisions if item[0].truth is None and item[1]]
        special_get_head = [
            record for record in valid
            if record.method in {"GET", "HEAD"} and not request_content_type(record.request)
        ]
        removed_get_head = [record for record in special_get_head if not predicate(record)[0]]
        empty_responses = [record for record in valid if not record.response.strip()]
        removed_empty = [record for record in empty_responses if not predicate(record)[0]]
        result[name] = {
            "valid_requests": len(valid),
            "removed_valid": len(removed_valid),
            "false_negative_rate": len(removed_valid) / len(valid) if valid else None,
            "non_api_requests": len(non_api),
            "retained_non_api": len(retained_non_api),
            "non_api_retention_rate": len(retained_non_api) / len(non_api) if non_api else None,
            "get_head_without_request_content_type": len(special_get_head),
            "removed_get_head_without_request_content_type": len(removed_get_head),
            "valid_empty_responses": len(empty_responses),
            "removed_valid_empty_responses": len(removed_empty),
            "valid_removal_reasons": dict(Counter(item[2] for item in removed_valid)),
        }
    return result


def logistic_features(record: RequestRecord) -> np.ndarray:
    method_mapping = {
        "GET": 0.0,
        "POST": 1.0,
        "PUT": 2.0,
        "DELETE": 3.0,
        "PATCH": 4.0,
        "HEAD": 5.0,
    }
    parsed = urlparse(record.url)
    segments = clean_path(record.path).split("/") if clean_path(record.path) else []
    request_headers, _ = parse_headers(record.request)
    request_type = request_headers.get("content-type", "").split(";", 1)[0].lower()
    values: list[float] = [
        method_mapping.get(record.method, 6.0),
        float(len(segments)),
        float(any(looks_identifier(segment) for segment in segments)),
        float(bool(parsed.query)),
        float(request_type == "application/json" or request_type.endswith("+json")),
    ]
    return np.asarray(values, dtype=np.float64)


def logistic_lopo_audit(loaded: Sequence[tuple[Path, list[RequestRecord]]], threshold: float = 0.01) -> list[dict]:
    results: list[dict] = []
    for held_out_path, held_out_records in loaded:
        training = [
            record
            for path, records in loaded
            if path != held_out_path
            for record in records
            if conservative_filter(record)[0]
        ]
        testing = [record for record in held_out_records if conservative_filter(record)[0]]
        train_x = np.vstack([logistic_features(record) for record in training])
        train_y = np.asarray([record.truth is not None for record in training], dtype=np.int64)
        model = make_pipeline(
            StandardScaler(),
            LogisticRegression(
                class_weight="balanced",
                C=1.0,
                max_iter=2000,
                random_state=42,
                solver="liblinear",
            ),
        )
        model.fit(train_x, train_y)
        probabilities = model.predict_proba(np.vstack([logistic_features(record) for record in testing]))[:, 1]
        retained = probabilities >= threshold
        valid_mask = np.asarray([record.truth is not None for record in testing], dtype=bool)
        non_api_mask = ~valid_mask
        removed_valid = int(np.sum(valid_mask & ~retained))
        retained_non_api = int(np.sum(non_api_mask & retained))
        valid_records = [record for record in testing if record.truth is not None]
        get_head = [
            index for index, record in enumerate(testing)
            if record.truth is not None
            and record.method in {"GET", "HEAD"}
            and not request_content_type(record.request)
        ]
        empty = [
            index for index, record in enumerate(testing)
            if record.truth is not None and not record.response.strip()
        ]
        logistic = model.named_steps["logisticregression"]
        results.append(
            {
                "file": str(held_out_path.relative_to(ARTIFACT)),
                "training_projects": len(loaded) - 1,
                "training_requests": len(training),
                "test_candidates_after_conservative_cascade": len(testing),
                "valid_requests": int(valid_mask.sum()),
                "removed_valid": removed_valid,
                "false_negative_rate": removed_valid / int(valid_mask.sum()) if valid_mask.any() else None,
                "non_api_requests": int(non_api_mask.sum()),
                "retained_non_api": retained_non_api,
                "non_api_retention_rate": retained_non_api / int(non_api_mask.sum()) if non_api_mask.any() else None,
                "get_head_without_request_content_type": len(get_head),
                "removed_get_head_without_request_content_type": int(np.sum(~retained[get_head])) if get_head else 0,
                "valid_empty_responses": len(empty),
                "removed_valid_empty_responses": int(np.sum(~retained[empty])) if empty else 0,
                "threshold": threshold,
                "model": "StandardScaler + class-balanced L2 logistic regression",
                "intercept": logistic.intercept_.tolist(),
                "coefficients": logistic.coef_.tolist(),
            }
        )
    return results


def run_filter_audit() -> list[dict]:
    files = [
        ARTIFACT / "RQ1" / "Data" / name
        for name in ("train-ticket.xlsx", "humhub.xlsx", "memos.xlsx", "overleaf.xlsx", "nextcloud.xlsx", "dify.xlsx")
    ]
    loaded = []
    results = []
    for path in files:
        records, _, _ = load_records(path)
        loaded.append((path, records))
        results.append(audit_one(path))
    logistic_results = logistic_lopo_audit(loaded)
    for result, logistic in zip(results, logistic_results):
        result["logistic_lopo"] = logistic
    aggregate: dict[str, object] = {"dataset": {"file": "aggregate-six-projects"}}
    for variant in ("legacy", "conservative", "logistic_lopo"):
        fields = [
            "valid_requests", "removed_valid", "non_api_requests", "retained_non_api",
            "get_head_without_request_content_type", "removed_get_head_without_request_content_type",
            "valid_empty_responses", "removed_valid_empty_responses",
        ]
        sums = {field: sum(int(result[variant][field]) for result in results) for field in fields}
        sums["false_negative_rate"] = sums["removed_valid"] / sums["valid_requests"] if sums["valid_requests"] else None
        sums["non_api_retention_rate"] = sums["retained_non_api"] / sums["non_api_requests"] if sums["non_api_requests"] else None
        aggregate[variant] = sums
    results.append(aggregate)
    write_json("filter_audit.json", results)
    return results


def prepare_core_inputs(threshold: float = 0.01) -> list[dict]:
    project_files = [
        ("train-ticket", ARTIFACT / "RQ1" / "Data" / "train-ticket.xlsx"),
        ("humhub", ARTIFACT / "RQ1" / "Data" / "humhub.xlsx"),
        ("memos", ARTIFACT / "RQ1" / "Data" / "memos.xlsx"),
        ("overleaf", ARTIFACT / "RQ1" / "Data" / "overleaf.xlsx"),
        ("nextcloud", ARTIFACT / "RQ1" / "Data" / "nextcloud.xlsx"),
        ("dify", ARTIFACT / "RQ1" / "Data" / "dify.xlsx"),
    ]
    loaded = []
    for project, path in project_files:
        records, _, _ = load_records(path)
        loaded.append((project, path, records))
    output_dir = OUT / "core_inputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    manifests: list[dict] = []
    for project, held_out_path, held_out_records in loaded:
        training = [
            record
            for other_project, _, records in loaded
            if other_project != project
            for record in records
            if conservative_filter(record)[0]
        ]
        candidates = [record for record in held_out_records if conservative_filter(record)[0]]
        train_x = np.vstack([logistic_features(record) for record in training])
        train_y = np.asarray([record.truth is not None for record in training], dtype=np.int64)
        model = make_pipeline(
            StandardScaler(),
            LogisticRegression(
                class_weight="balanced",
                C=1.0,
                max_iter=2000,
                random_state=42,
                solver="liblinear",
            ),
        )
        model.fit(train_x, train_y)
        probabilities = model.predict_proba(np.vstack([logistic_features(record) for record in candidates]))[:, 1]
        retained_records = [record for record, probability in zip(candidates, probabilities) if probability >= threshold]
        retained_indices = sorted({record.row_index for record in retained_records})
        original = pd.read_excel(held_out_path)
        filtered = original.loc[retained_indices].copy().reset_index(drop=True)
        ground_truth_values = original.iloc[:, 4].dropna().tolist()
        filtered.iloc[:, 4] = np.nan
        if len(filtered) < len(ground_truth_values):
            raise ValueError(f"Filtered {project} data cannot hold the endpoint list")
        filtered.iloc[: len(ground_truth_values), 4] = ground_truth_values
        output_path = output_dir / f"{project}.xlsx"
        filtered.to_excel(output_path, index=False)
        manifests.append(
            {
                "project": project,
                "source": str(held_out_path.relative_to(ARTIFACT)),
                "source_sha256": file_sha256(held_out_path),
                "source_rows": len(original),
                "cascade_candidates": len(candidates),
                "retained_rows": len(filtered),
                "retained_valid": sum(record.truth is not None for record in retained_records),
                "retained_non_api": sum(record.truth is None for record in retained_records),
                "threshold": threshold,
                "output": str(output_path),
                "output_sha256": file_sha256(output_path),
            }
        )

    code_dir = OUT / "core_code"
    code_dir.mkdir(parents=True, exist_ok=True)
    source_path = ARTIFACT / "RQ1" / "APIGraphSense.py"
    source = source_path.read_text(encoding="utf-8")
    start = source.index("        has_content_type = False", source.index("def extract_key_value"))
    end = source.index("        path_parts = parsed_url.path.split('/')", start)
    source = (
        source[:start]
        + "        # The request was prefiltered by the conservative cascade and LOPO logistic check.\n"
        + source[end:]
    )
    source = source.replace(
        "import torch\n",
        "import torch\n"
        "import random\n"
        "_experiment_seed = int(os.environ.get('APISENSOR_SEED', '42'))\n"
        "random.seed(_experiment_seed)\n"
        "np.random.seed(_experiment_seed)\n"
        "torch.manual_seed(_experiment_seed)\n",
        1,
    )
    (code_dir / "APIGraphSense.py").write_text(source, encoding="utf-8")
    for name in ("daegc.py", "caculate.py"):
        shutil.copy2(ARTIFACT / "RQ1" / name, code_dir / name)
    shutil.copy2(ARTIFACT / "RQ1" / "B4Drain3" / "api-discovery.ini", code_dir / "api-discovery.ini")
    write_json("core_input_manifest.json", manifests)
    return manifests


def wildcard_template_stats(records: Sequence[RequestRecord]) -> tuple[dict[tuple, set[str]], dict[tuple, int]]:
    values: dict[tuple, set[str]] = defaultdict(set)
    counts: dict[tuple, int] = defaultdict(int)
    for record in records:
        segments = clean_path(record.path).split("/") if clean_path(record.path) else []
        base = (record.origin, record.method, len(segments))
        counts[base] += 1
        for position, value in enumerate(segments):
            values[base + (position,)].add(value)
    return values, counts


def looks_identifier(value: str) -> bool:
    return bool(
        re.fullmatch(r"\d+", value)
        or re.fullmatch(r"[0-9a-fA-F]{24}", value)
        or re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,}", value)
        or (len(value) >= 16 and value.isalnum() and any(char.isdigit() for char in value))
    )


def frequency_template(
    record: RequestRecord,
    values: dict[tuple, set[str]],
    counts: dict[tuple, int],
    cardinality_cutoff: int,
    cardinality_ratio: float,
) -> str:
    segments = clean_path(record.path).split("/") if clean_path(record.path) else []
    base = (record.origin, record.method, len(segments))
    rendered: list[str] = []
    for position, value in enumerate(segments):
        distinct = len(values[base + (position,)])
        ratio = distinct / max(1, counts[base])
        if looks_identifier(value) or (distinct >= cardinality_cutoff and ratio >= cardinality_ratio):
            rendered.append("{id}")
        else:
            rendered.append(value)
    return "/".join(rendered)


def maximum_endpoint_matching(
    predictions: set[tuple[str, str, str]],
    truth_keys: set[tuple[str, str, str]],
) -> tuple[int, list[tuple[tuple[str, str, str], tuple[str, str, str]]]]:
    adjacency: dict[tuple[str, str, str], list[tuple[str, str, str]]] = defaultdict(list)
    for prediction in predictions:
        for truth in truth_keys:
            if prediction[0] != truth[0] or prediction[1] != truth[1]:
                continue
            if predicted_matches_truth(prediction[2], truth[2]):
                adjacency[prediction].append(truth)
    matched_truth: dict[tuple[str, str, str], tuple[str, str, str]] = {}

    def augment(prediction: tuple[str, str, str], visited: set) -> bool:
        for truth in adjacency[prediction]:
            if truth in visited:
                continue
            visited.add(truth)
            if truth not in matched_truth or augment(matched_truth[truth], visited):
                matched_truth[truth] = prediction
                return True
        return False

    for prediction in sorted(predictions):
        augment(prediction, set())
    pairs = [(prediction, truth) for truth, prediction in matched_truth.items()]
    return len(pairs), pairs


def evaluate_frequency_baseline(
    path: Path,
    min_frequency: int = 2,
    cardinality_cutoff: int = 4,
    cardinality_ratio: float = 0.5,
) -> dict:
    records, truths, metadata = load_records(path)
    values, counts = wildcard_template_stats(records)
    template_counts: Counter[tuple[str, str, str]] = Counter()
    record_templates: list[tuple[str, str, str]] = []
    for record in records:
        template = frequency_template(record, values, counts, cardinality_cutoff, cardinality_ratio)
        key = (record.origin, record.method, template)
        record_templates.append(key)
        template_counts[key] += 1
    predictions = {key for key, count in template_counts.items() if count >= min_frequency}

    observed_truth_keys: set[tuple[str, str, str]] = set()
    truth_origins: dict[TruthSpec, Counter[str]] = defaultdict(Counter)
    for record in records:
        if record.truth is not None:
            truth_origins[record.truth][record.origin] += 1
    valid_origins = Counter(record.origin for record in records if record.truth is not None)
    dominant_origin = valid_origins.most_common(1)[0][0] if valid_origins else ""
    for truth in truths:
        origins = truth_origins.get(truth)
        origin = origins.most_common(1)[0][0] if origins else dominant_origin
        observed_truth_keys.add((origin, truth.method, truth.path))

    true_positive, pairs = maximum_endpoint_matching(predictions, observed_truth_keys)
    precision = true_positive / len(predictions) if predictions else 0.0
    recall = true_positive / len(observed_truth_keys) if observed_truth_keys else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    cluster_truths: dict[tuple[str, str, str], Counter[str]] = defaultdict(Counter)
    for record, prediction in zip(records, record_templates):
        if prediction in predictions and record.truth is not None:
            cluster_truths[prediction][record.truth.label] += 1
    purity_numerator = sum(counter.most_common(1)[0][1] for counter in cluster_truths.values() if counter)
    purity_denominator = sum(sum(counter.values()) for counter in cluster_truths.values())
    purity = purity_numerator / purity_denominator if purity_denominator else 0.0
    return {
        "dataset": metadata,
        "settings": {
            "min_frequency": min_frequency,
            "cardinality_cutoff": cardinality_cutoff,
            "cardinality_ratio": cardinality_ratio,
        },
        "predictions": len(predictions),
        "ground_truth": len(observed_truth_keys),
        "true_positive": true_positive,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "purity": purity,
        "purity_requests": purity_denominator,
        "matched_pairs": [
            {"prediction": list(prediction), "truth": list(truth)}
            for prediction, truth in pairs
        ],
    }


def run_frequency_baseline() -> list[dict]:
    files = [
        ARTIFACT / "RQ1" / "Data" / name
        for name in ("train-ticket.xlsx", "humhub.xlsx", "memos.xlsx", "overleaf.xlsx", "nextcloud.xlsx", "dify.xlsx")
    ]
    results = [evaluate_frequency_baseline(path) for path in files]
    write_json("freq_template_rq1.json", results)
    return results


def run_frequency_baseline_rq2(settings: Sequence[str]) -> list[dict]:
    mapping = {
        "Standard": ARTIFACT / "RQ2" / "Data" / "Standard.xlsx",
        "Interfere": ARTIFACT / "RQ2" / "Data" / "Interfere.xlsx",
        "Lexify": ARTIFACT / "RQ2" / "Data" / "Lexify.xlsx",
    }
    results = [evaluate_frequency_baseline(mapping[setting]) for setting in settings]
    write_json("freq_template_rq2.json", results)
    return results


def canonicalize_identifiers(path: str) -> str:
    rendered = []
    for part in clean_path(path).split("/") if clean_path(path) else []:
        if re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,}", part):
            rendered.append("{uuid}")
        elif re.fullmatch(r"[0-9a-fA-F]{24}", part):
            rendered.append("{object_id}")
        elif re.fullmatch(r"\d+", part):
            rendered.append("{numeric_id}")
        else:
            rendered.append(part)
    return "/".join(rendered)


def make_template_miner() -> TemplateMiner:
    config = TemplateMinerConfig()
    config_path = ARTIFACT / "RQ1" / "B4Drain3" / "api-discovery.ini"
    if not config_path.exists():
        config_path = Path(__file__).resolve().parents[1] / "vendor" / "baselines" / "RQ1" / "B4Drain3" / "api-discovery.ini"
    if not config_path.exists():
        raise FileNotFoundError("Original Drain3 configuration is required for revision experiments")
    config.load(str(config_path))
    config.profiling_enabled = False
    return TemplateMiner(config=config)


def stage1_assign(records: Sequence[RequestRecord]) -> tuple[list[tuple[str, int]], dict[tuple[str, int], str]]:
    miners: dict[str, TemplateMiner] = {}
    labels: list[tuple[str, int]] = []
    templates: dict[tuple[str, int], str] = {}
    for record in records:
        if record.origin not in miners:
            miners[record.origin] = make_template_miner()
        miner = miners[record.origin]
        message = f"{record.method}:/{canonicalize_identifiers(record.path)}"
        result = miner.add_log_message(message)
        key = (record.origin, int(result["cluster_id"]))
        labels.append(key)
        templates[key] = str(result.get("template_mined", message))
    return labels, templates


def request_body_shape(record: RequestRecord) -> tuple[str, ...]:
    _, body = parse_headers(record.request)
    body = body.strip()
    if not body:
        return ()
    try:
        parsed = json.loads(body)
        if isinstance(parsed, dict):
            return tuple(sorted(str(key) for key in parsed))
    except json.JSONDecodeError:
        pass
    parsed_query = parse_qs(body)
    return tuple(sorted(parsed_query))


def rule_signature(record: RequestRecord) -> tuple:
    parsed = urlparse(record.url)
    query_keys = tuple(sorted(parse_qs(parsed.query)))
    status, response_type = response_metadata(record.response)
    return record.method, query_keys, request_body_shape(record), status, response_type


def feature_vector(record: RequestRecord) -> np.ndarray:
    method_mapping = {"GET": 0, "POST": 1, "PUT": 2, "DELETE": 3, "PATCH": 4}
    segments = clean_path(record.path).split("/") if clean_path(record.path) else []
    parsed = urlparse(record.url)
    query = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
    features: list[float] = [float(method_mapping.get(record.method, 5)), float(len(segments)), float(len(record.path))]
    for keyword in ("api", "v1", "v2", "user", "data", "resource", "auth"):
        features.append(float(keyword in segments))
    features.append(float(len(query)))
    features.append(float(np.mean([len(str(value)) for value in query.values()])) if query else 0.0)
    for parameter in ("id", "user", "page", "limit", "sort", "filter", "query"):
        features.append(float(parameter in query))
    headers, body = parse_headers(record.request)
    content_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
    content_mapping = {
        "application/json": 0,
        "application/x-www-form-urlencoded": 1,
        "multipart/form-data": 2,
        "text/xml": 3,
    }
    features.append(float(content_mapping.get(content_type, 4)))
    features.append(float(any(key in headers for key in ("authorization", "x-api-key"))))
    payload = body or record.response
    features.extend([float(len(payload)), 0.0, 0.0])
    return np.asarray(features, dtype=np.float32)


def choose_cluster_count(vectors: np.ndarray, seed: int) -> int:
    maximum = max(2, min(8, len(vectors) // 2))
    scores: list[float] = []
    for count in range(2, maximum + 1):
        if count >= len(vectors):
            scores.append(float("-inf"))
            continue
        try:
            labels = KMeans(n_clusters=count, random_state=seed, n_init=10).fit_predict(vectors)
            if len(set(labels)) < 2:
                scores.append(float("-inf"))
                continue
            score = silhouette_score(vectors, labels) - 0.5 * davies_bouldin_score(vectors, labels)
            scores.append(float(score))
        except ValueError:
            scores.append(float("-inf"))
    if scores and max(scores) != float("-inf"):
        return int(np.argmax(scores) + 2)
    return min(2, len(vectors))


def clustering_fga(true_labels: Sequence[str], predicted_labels: Sequence[object]) -> float:
    true_values = sorted(set(true_labels))
    predicted_values = sorted(set(predicted_labels), key=str)
    if not true_values or not predicted_values:
        return 0.0
    true_index = {value: index for index, value in enumerate(true_values)}
    predicted_index = {value: index for index, value in enumerate(predicted_values)}
    matrix = np.zeros((len(predicted_values), len(true_values)), dtype=np.int64)
    for truth, prediction in zip(true_labels, predicted_labels):
        matrix[predicted_index[prediction], true_index[truth]] += 1
    rows, columns = linear_sum_assignment(-matrix)
    matched = int(matrix[rows, columns].sum())
    return matched / len(true_labels)


def import_daegc():
    source = ARTIFACT / "RQ1"
    if str(source) not in sys.path:
        sys.path.insert(0, str(source))
    from daegc import DAEGC
    return DAEGC


def daegc_labels(vectors: np.ndarray, count: int, seed: int) -> np.ndarray:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    vector_tensor = torch.tensor(vectors, dtype=torch.float32)
    normalized = torch_f.normalize(vector_tensor, p=2, dim=1)
    adjacency = (torch.mm(normalized, normalized.t()) > 0.7).float()
    adjacency.fill_diagonal_(1.0)
    model_class = import_daegc()
    model = model_class(
        n_input=vectors.shape[1],
        n_hidden=min(64, vectors.shape[1] * 2),
        n_embed=vectors.shape[1],
        n_clusters=count,
    )
    model.fit(features=vector_tensor, adj_matrix=adjacency, n_epochs=200)
    labels, _ = model.predict_with_confidence(features=vector_tensor, adj_matrix=adjacency)
    return labels.cpu().numpy()


def collision_analysis_one(path: Path, seeds: Sequence[int]) -> dict:
    records, _, metadata = load_records(path)
    retained = [record for record in records if conservative_filter(record)[0]]
    valid = [record for record in retained if record.truth is not None]
    stage_labels, templates = stage1_assign(valid)
    grouped_indices: dict[tuple[str, int], list[int]] = defaultdict(list)
    for index, label in enumerate(stage_labels):
        grouped_indices[label].append(index)
    collision_groups = {
        group: indices
        for group, indices in grouped_indices.items()
        if len({valid[index].truth.label for index in indices if valid[index].truth}) > 1
    }
    selected_indices = [index for indices in collision_groups.values() for index in indices]
    true_labels = [valid[index].truth.label for index in selected_indices]
    drain_predictions: list[object] = []
    rule_predictions: list[object] = []
    kmeans_predictions: list[object] = []
    daegc_predictions_by_seed: dict[int, list[object]] = {seed: [] for seed in seeds}
    representative_cases: list[dict] = []

    for group, indices in collision_groups.items():
        group_records = [valid[index] for index in indices]
        vectors = np.vstack([feature_vector(record) for record in group_records])
        count = choose_cluster_count(vectors, seeds[0])
        drain_predictions.extend([group] * len(indices))
        rule_predictions.extend([(group, rule_signature(record)) for record in group_records])
        k_labels = KMeans(n_clusters=count, random_state=seeds[0], n_init=10).fit_predict(vectors)
        kmeans_predictions.extend([(group, int(label)) for label in k_labels])
        for seed in seeds:
            labels = daegc_labels(vectors, count, seed)
            daegc_predictions_by_seed[seed].extend((group, int(label)) for label in labels)
        if len(representative_cases) < 10:
            representative_cases.append({
                "origin": group[0],
                "template": templates.get(group, ""),
                "requests": len(indices),
                "truth_endpoints": sorted({record.truth.label for record in group_records if record.truth}),
                "separating_signatures": [list(map(str, rule_signature(record))) for record in group_records[:5]],
            })

    drain_fga = clustering_fga(true_labels, drain_predictions)
    rule_fga = clustering_fga(true_labels, rule_predictions)
    kmeans_fga = clustering_fga(true_labels, kmeans_predictions)
    daegc_scores = {
        seed: clustering_fga(true_labels, predictions)
        for seed, predictions in daegc_predictions_by_seed.items()
    }
    return {
        "dataset": metadata,
        "retained_requests": len(retained),
        "valid_retained_requests": len(valid),
        "stage1_groups": len(grouped_indices),
        "collision_groups": len(collision_groups),
        "affected_endpoints": len(set(true_labels)),
        "affected_requests": len(selected_indices),
        "metric": "request-level one-to-one cluster FGA within collision-bearing Stage-1 groups",
        "drain3_fga": drain_fga,
        "rule_splitter_fga": rule_fga,
        "kmeans_fga": kmeans_fga,
        "daegc_fga_by_seed": daegc_scores,
        "daegc_fga_mean": statistics.fmean(daegc_scores.values()) if daegc_scores else 0.0,
        "daegc_fga_stdev": statistics.stdev(daegc_scores.values()) if len(daegc_scores) > 1 else 0.0,
        "representative_cases": representative_cases,
    }


def run_collision_analysis(settings: Sequence[str], seeds: Sequence[int]) -> list[dict]:
    mapping = {
        "Standard": ARTIFACT / "RQ2" / "Data" / "Standard.xlsx",
        "Interfere": ARTIFACT / "RQ2" / "Data" / "Interfere.xlsx",
        "Lexify": ARTIFACT / "RQ2" / "Data" / "Lexify.xlsx",
    }
    results = [collision_analysis_one(mapping[setting], seeds) for setting in settings]
    write_json("collision_analysis.json", results)
    return results


class MemorySampler:
    def __init__(self) -> None:
        self.process = psutil.Process()
        self.peak = self.process.memory_info().rss
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._sample, daemon=True)

    def _sample(self) -> None:
        while not self.stop.wait(0.005):
            self.peak = max(self.peak, self.process.memory_info().rss)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.stop.set()
        self.thread.join()
        self.peak = max(self.peak, self.process.memory_info().rss)


def measured(callable_: Callable[[], object]) -> tuple[object, float, float]:
    with MemorySampler() as memory:
        started = time.perf_counter()
        value = callable_()
        elapsed = time.perf_counter() - started
    return value, elapsed, memory.peak / (1024 ** 3)


def refinement_predictions(
    records: Sequence[RequestRecord],
    stage_labels: Sequence[tuple[str, int]],
    method: str,
    seed: int,
) -> list[object]:
    grouped: dict[tuple[str, int], list[int]] = defaultdict(list)
    for index, label in enumerate(stage_labels):
        grouped[label].append(index)
    predictions: list[object] = [None] * len(records)
    for group, indices in grouped.items():
        group_records = [records[index] for index in indices]
        if method == "rule":
            labels = [rule_signature(record) for record in group_records]
        elif len(indices) < 3:
            labels = [0] * len(indices)
        else:
            vectors = np.vstack([feature_vector(record) for record in group_records])
            count = choose_cluster_count(vectors, seed)
            if method == "kmeans":
                labels = KMeans(n_clusters=count, random_state=seed, n_init=10).fit_predict(vectors)
            elif method == "daegc":
                labels = daegc_labels(vectors, count, seed)
            else:
                raise ValueError(method)
        for index, label in zip(indices, labels):
            predictions[index] = (group, str(label))
    return predictions


def efficiency_once(path: Path, fraction: float, seed: int) -> dict:
    frame = pd.read_excel(path)
    sample_size = max(1, int(len(frame) * fraction))
    sample_path = OUT / f"_efficiency_sample_{fraction:.2f}_{seed}.xlsx"
    frame.iloc[:sample_size].to_excel(sample_path, index=False)
    try:
        (loaded, filter_seconds, filter_ram) = measured(lambda: load_records(sample_path))
        records, _, metadata = loaded
        retained = [record for record in records if conservative_filter(record)[0]]
        (stage_result, drain_seconds, drain_ram) = measured(lambda: stage1_assign(retained))
        stage_labels, _ = stage_result
        (_, rule_seconds, rule_ram) = measured(
            lambda: refinement_predictions(retained, stage_labels, "rule", seed)
        )
        (_, kmeans_seconds, kmeans_ram) = measured(
            lambda: refinement_predictions(retained, stage_labels, "kmeans", seed)
        )
        (_, daegc_seconds, daegc_ram) = measured(
            lambda: refinement_predictions(retained, stage_labels, "daegc", seed)
        )
        return {
            "fraction": fraction,
            "seed": seed,
            "input_requests": sample_size,
            "retained_requests": len(retained),
            "filter_normalize_seconds": filter_seconds,
            "filter_normalize_peak_gb": filter_ram,
            "drain3_seconds": drain_seconds,
            "drain3_peak_gb": drain_ram,
            "rule_seconds": rule_seconds,
            "rule_peak_gb": rule_ram,
            "kmeans_seconds": kmeans_seconds,
            "kmeans_peak_gb": kmeans_ram,
            "daegc_seconds": daegc_seconds,
            "daegc_peak_gb": daegc_ram,
            "full_seconds": filter_seconds + drain_seconds + daegc_seconds,
            "full_throughput": sample_size / (filter_seconds + drain_seconds + daegc_seconds),
            "full_peak_gb": max(filter_ram, drain_ram, daegc_ram),
            "dataset": metadata,
        }
    finally:
        sample_path.unlink(missing_ok=True)


def run_efficiency(fractions: Sequence[float], seeds: Sequence[int]) -> list[dict]:
    path = ARTIFACT / "RQ2" / "Data" / "Standard.xlsx"
    results = [efficiency_once(path, fraction, seed) for fraction in fractions for seed in seeds]
    write_json("efficiency_raw.json", results)
    summary = []
    for fraction in fractions:
        rows = [result for result in results if result["fraction"] == fraction]
        item = {"fraction": fraction, "runs": len(rows)}
        numeric_fields = [
            "input_requests", "retained_requests", "filter_normalize_seconds",
            "filter_normalize_peak_gb", "drain3_seconds", "drain3_peak_gb",
            "rule_seconds", "rule_peak_gb", "kmeans_seconds", "kmeans_peak_gb",
            "daegc_seconds", "daegc_peak_gb", "full_seconds", "full_throughput",
            "full_peak_gb",
        ]
        for field in numeric_fields:
            values = [float(row[field]) for row in rows]
            item[field + "_median"] = statistics.median(values)
            item[field + "_min"] = min(values)
            item[field + "_max"] = max(values)
        summary.append(item)
    if len(summary) >= 2:
        xs = np.log([item["input_requests_median"] for item in summary])
        ys = np.log([item["full_seconds_median"] for item in summary])
        exponent = float(np.polyfit(xs, ys, 1)[0])
    else:
        exponent = None
    payload = {"summary": summary, "empirical_scaling_exponent": exponent}
    write_json("efficiency_summary.json", payload)
    return results


def environment_manifest() -> dict:
    import drain3
    import openpyxl
    import sklearn
    import torch_geometric

    return {
        "python": sys.version,
        "platform": sys.platform,
        "cpu_count": os.cpu_count(),
        "ram_bytes": psutil.virtual_memory().total,
        "torch": torch.__version__,
        "torch_cuda_available": torch.cuda.is_available(),
        "torch_geometric": torch_geometric.__version__,
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "scikit_learn": sklearn.__version__,
        "openpyxl": openpyxl.__version__,
        "drain3": getattr(drain3, "__version__", "0.9.11"),
        "max_rss_gb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 ** 2) if resource else psutil.Process().memory_info().rss / (1024 ** 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "experiment",
        choices=("filter", "prepare-core", "frequency", "frequency-rq2", "collision", "efficiency", "environment", "all"),
    )
    parser.add_argument("--settings", nargs="+", default=["Standard", "Interfere", "Lexify"])
    parser.add_argument("--seeds", nargs="+", type=int, default=[42, 43, 44])
    parser.add_argument("--fractions", nargs="+", type=float, default=[0.1, 0.25, 0.5, 0.75, 1.0])
    args = parser.parse_args()

    write_json("environment.json", environment_manifest())
    if args.experiment in {"filter", "all"}:
        run_filter_audit()
    if args.experiment in {"prepare-core", "all"}:
        prepare_core_inputs()
    if args.experiment in {"frequency", "all"}:
        run_frequency_baseline()
    if args.experiment in {"frequency-rq2", "all"}:
        run_frequency_baseline_rq2(args.settings)
    if args.experiment in {"collision", "all"}:
        run_collision_analysis(args.settings, args.seeds)
    if args.experiment in {"efficiency", "all"}:
        run_efficiency(args.fractions, args.seeds)


if __name__ == "__main__":
    main()
