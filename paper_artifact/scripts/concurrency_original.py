from __future__ import annotations

import hashlib
import json
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

import pandas as pd


ROOT = Path("/artifact") if Path("/artifact").exists() else Path(__file__).resolve().parents[3]
OUT = ROOT / "dsh_gapfill" / "experiments" / "concurrency_interleaving_meta_exact"
SOURCE_DIR = ROOT / "APIDiscovery_extracted" / "APIGraphSense" / "Meta"
SOURCE_SCRIPT = SOURCE_DIR / "APIGraphSense.py"
SOURCE_DATA = ROOT / "APIDiscovery_extracted" / "APIGraphSense" / "RQ2" / "Data" / "Standard.xlsx"
WORK = OUT / "work"
RESULTS = OUT / "results"

EXPECTED_SCRIPT_SHA256 = "113A5D929F5E8E6C5802E9320193E4527D425CB2C2B06E3A45E111D527B27237"
APP_SEGMENTS = [
    ("Train-Ticket", 6564),
    ("Dify", 1353),
    ("HumHub", 3956),
    ("Memos", 508),
    ("Overleaf", 162),
    ("Nextcloud", 106),
]
CONCURRENCY_LEVELS = (1, 2, 4, 6)
SCHEDULE_SEEDS = (42, 43, 44, 45, 46)
MODEL_SEED = 42


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def split_apps(frame: pd.DataFrame) -> dict[str, deque[int]]:
    if sum(length for _, length in APP_SEGMENTS) != len(frame):
        raise ValueError("Released trace lengths no longer match Standard.xlsx")
    apps: dict[str, deque[int]] = {}
    start = 0
    for name, length in APP_SEGMENTS:
        apps[name] = deque(range(start, start + length))
        start += length
    return apps


def concurrent_order(frame: pd.DataFrame, concurrency: int, seed: int) -> tuple[list[int], list[str]]:
    queues = split_apps(frame)
    if concurrency == 1:
        order = list(range(len(frame)))
        labels = [name for name, length in APP_SEGMENTS for _ in range(length)]
        return order, labels

    rng = random.Random(seed)
    waiting = deque(name for name, _ in APP_SEGMENTS)
    active: dict[str, float] = {}
    for _ in range(min(concurrency, len(waiting))):
        name = waiting.popleft()
        active[name] = rng.uniform(0.0, 5.0)

    order: list[int] = []
    labels: list[str] = []
    while active:
        name = min(active, key=lambda item: (active[item], item))
        order.append(queues[name].popleft())
        labels.append(name)
        if queues[name]:
            active[name] += rng.expovariate(1.0 / 12.0) + rng.uniform(0.05, 1.0)
        else:
            del active[name]
            if waiting:
                replacement = waiting.popleft()
                now = min(active.values(), default=0.0)
                active[replacement] = now + rng.uniform(0.0, 5.0)
    return order, labels


def scheduled_frame(frame: pd.DataFrame, order: list[int]) -> pd.DataFrame:
    output = frame.iloc[order].reset_index(drop=True).copy()
    truths = frame.iloc[:, 4].dropna().tolist()
    output.iloc[:, 4] = None
    output.iloc[: len(truths), 4] = truths
    return output


def parse_metrics(text: str) -> dict[str, float | None]:
    patterns = {
        "pga": r"Precision\s*=\s*([\d.]+)",
        "rga": r"Recall\s*=\s*([\d.]+)",
        "fga": r"F1-Score\s*=\s*([\d.]+)",
        "purity": r"Purity\s*=\s*([\d.]+)",
    }
    result: dict[str, float | None] = {}
    for name, pattern in patterns.items():
        matches = re.findall(pattern, text)
        result[name] = float(matches[-1]) if matches else None
    return result


def run_one(frame: pd.DataFrame, concurrency: int, schedule_seed: int) -> dict:
    if sha256(WORK / "APIGraphSense.py") != EXPECTED_SCRIPT_SHA256:
        raise RuntimeError("Working APIGraphSense.py differs from the requested Meta script")

    order, labels = concurrent_order(frame, concurrency, schedule_seed)
    input_path = WORK / "data" / "single" / "difyfinal.xlsx"
    scheduled_frame(frame, order).to_excel(input_path, index=False)

    launcher = (
        "import random, runpy, numpy as np, torch; "
        f"random.seed({MODEL_SEED}); np.random.seed({MODEL_SEED}); torch.manual_seed({MODEL_SEED}); "
        "runpy.run_path('APIGraphSense.py', run_name='__main__')"
    )
    env = os.environ.copy()
    env["PYTHONHASHSEED"] = str(MODEL_SEED)
    started = time.perf_counter()
    process = subprocess.run(
        [sys.executable, "-c", launcher],
        cwd=WORK,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    elapsed = time.perf_counter() - started
    stem = f"c{concurrency}_schedule{schedule_seed}"
    log_path = RESULTS / f"{stem}.log"
    log_path.write_text(process.stdout, encoding="utf-8")
    metrics = parse_metrics(process.stdout)
    transitions = sum(a != b for a, b in zip(labels, labels[1:]))
    payload = {
        "concurrency": concurrency,
        "schedule_seed": schedule_seed,
        "model_seed": MODEL_SEED,
        "requests": len(order),
        "algorithm_path": "APIDiscovery_extracted/APIGraphSense/Meta/APIGraphSense.py",
        "algorithm_sha256": sha256(WORK / "APIGraphSense.py"),
        "input_path_seen_by_algorithm": "data/single/difyfinal.xlsx",
        "order_sha256": hashlib.sha256(",".join(map(str, order)).encode()).hexdigest(),
        "cross_application_adjacent_transitions": transitions,
        "interleaving_ratio": transitions / max(1, len(labels) - 1),
        "elapsed_seconds": elapsed,
        "exit_code": process.returncode,
        "metrics": metrics,
        "log": str(log_path.relative_to(ROOT)).replace("\\", "/"),
    }
    (RESULTS / f"{stem}.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if process.returncode != 0 or any(value is None for value in metrics.values()):
        raise RuntimeError(f"{stem} failed or produced no metrics; inspect {log_path}")
    return payload


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    source_hash = sha256(SOURCE_SCRIPT)
    if source_hash != EXPECTED_SCRIPT_SHA256:
        raise RuntimeError(f"Unexpected source hash: {source_hash}")
    if WORK.exists():
        shutil.rmtree(WORK)
    shutil.copytree(SOURCE_DIR, WORK)
    if sha256(WORK / "APIGraphSense.py") != source_hash:
        raise RuntimeError("Copied algorithm is not byte-identical")

    frame = pd.read_excel(SOURCE_DATA)
    runs = []
    for concurrency in CONCURRENCY_LEVELS:
        for schedule_seed in SCHEDULE_SEEDS:
            result = run_one(frame, concurrency, schedule_seed)
            runs.append(result)
            print(json.dumps(result), flush=True)

    grouped = []
    for concurrency in CONCURRENCY_LEVELS:
        selected = [row for row in runs if row["concurrency"] == concurrency]
        group = {"concurrency": concurrency, "runs": len(selected)}
        for metric in ("pga", "rga", "fga", "purity"):
            values = [row["metrics"][metric] for row in selected]
            group[f"{metric}_mean"] = statistics.mean(values)
            group[f"{metric}_sample_variance"] = statistics.variance(values)
            group[f"{metric}_sample_stddev"] = statistics.stdev(values)
            group[f"{metric}_min"] = min(values)
            group[f"{metric}_max"] = max(values)
        grouped.append(group)

    summary = {
        "algorithm_path": "APIDiscovery_extracted/APIGraphSense/Meta/APIGraphSense.py",
        "algorithm_sha256": source_hash,
        "source_data": "APIDiscovery_extracted/APIGraphSense/RQ2/Data/Standard.xlsx",
        "requests": len(frame),
        "model_seed": MODEL_SEED,
        "groups": grouped,
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
