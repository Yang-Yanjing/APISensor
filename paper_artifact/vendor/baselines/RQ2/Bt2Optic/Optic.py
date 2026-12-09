import logging
import os
import sys
import json
import re
import subprocess
from collections import Counter, defaultdict
from urllib.parse import urlparse
from datetime import datetime, timedelta

import pandas as pd
import yaml
from tqdm import tqdm


# =========================
# 配置
# =========================
Proj = "Lexify"

LOG_DIR = "Bt2Optic/logs"
LOG_FILE = f"optic_{Proj}.log"

DATA_DIR = "Data"
INPUT_EXCEL = os.path.join(os.getcwd(), DATA_DIR, f"{Proj}.xlsx")

WORKDIR = os.path.join(os.getcwd(), "Bt2Optic")
os.makedirs(WORKDIR, exist_ok=True)

SPEC_YAML_PASS1 = os.path.join(WORKDIR, f"{Proj}.openapi.pass1.yml")
TEMP_HAR = os.path.join(WORKDIR, "temp.har")


# =========================
# 工具函数
# =========================
def get_column_name(df, possible_names):
    cols = {c.lower(): c for c in df.columns}
    for n in possible_names:
        if n.lower() in cols:
            return cols[n.lower()]
    return None


def parse_headers_maybe(cell):
    if cell is None or (isinstance(cell, float) and pd.isna(cell)):
        return []
    s = str(cell).strip()
    if not s or s.lower() == "nan":
        return []
    headers = []
    for line in re.split(r"[\r\n]+", s):
        if ":" in line:
            k, v = line.split(":", 1)
            headers.append((k.strip(), v.strip()))
    return headers


def write_openapi_skeleton(path):
    skel = {
        "openapi": "3.0.3",
        "info": {"title": "pass1-optic", "version": "0.0.0"},
        "paths": {},
    }
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(skel, f, sort_keys=False, allow_unicode=True)


# =========================
# HAR 构造（核心）
# =========================
def build_temp_har_from_df(df, har_path, log):
    """
    df -> Optic-friendly HAR
    """
    entries = []
    base_time = datetime.utcnow()

    for i, r in tqdm(df.iterrows(), total=len(df), desc="Building HAR"):
        url = str(r["URL"]).strip()
        if not url.startswith("http"):
            continue

        method = str(r["Method"]).upper().strip()

        headers = []
        for k, v in parse_headers_maybe(r.get("Header", "")):
            headers.append({"name": k, "value": v})

        body = r.get("Body", "")
        if body is None or (isinstance(body, float) and pd.isna(body)):
            body = ""

        entry = {
            "startedDateTime": (base_time + timedelta(milliseconds=i)).isoformat() + "Z",
            "time": 10,
            "request": {
                "method": method,
                "url": url,
                "httpVersion": "HTTP/1.1",
                "headers": headers,
                "queryString": [],
                "cookies": [],
                "headersSize": -1,
                "bodySize": len(body),
            },
            "response": {
                "status": 200 if method == "GET" else 201,
                "statusText": "OK",
                "httpVersion": "HTTP/1.1",
                "headers": [
                    {"name": "Content-Type", "value": "application/json"}
                ],
                "cookies": [],
                "content": {
                    "size": 2,
                    "mimeType": "application/json",
                    "text": "{}"
                },
                "redirectURL": "",
                "headersSize": -1,
                "bodySize": 2
            },
            "cache": {},
            "timings": {"send": 0, "wait": 5, "receive": 5}
        }

        if body and method in ("POST", "PUT", "PATCH", "DELETE"):
            entry["request"]["postData"] = {
                "mimeType": "application/json",
                "text": str(body)
            }

        entries.append(entry)

    har = {
        "log": {
            "version": "1.2",
            "creator": {"name": "APIGraphSense", "version": "1.0"},
            "entries": entries
        }
    }

    with open(har_path, "w", encoding="utf-8") as f:
        json.dump(har, f, ensure_ascii=False, indent=2)

    log.info(f"✓ HAR generated: {len(entries)} entries -> {har_path}")

def normalize_segments(path_or_template: str):
    segs = []
    for s in str(path_or_template).strip("/").split("/"):
        s = s.strip().lower()
        if not s:
            continue

        if s.startswith("{") and s.endswith("}"):
            segs.append("{param}")
        elif s.isdigit() or re.match(r"^[0-9a-f\-]{8,}$", s):
            segs.append("{param}")
        else:
            segs.append(s)
    return segs

def need_run_optic(spec_path):
    if not os.path.exists(spec_path) or os.path.getsize(spec_path) == 0:
        return True
    try:
        with open(spec_path, encoding="utf-8") as f:
            doc = yaml.safe_load(f)
        return not bool(doc.get("paths"))
    except Exception:
        return True


# =========================
# Optic PASS1（HAR-only）
# =========================
def run_optic_pass1_from_har(df, log):
    if not need_run_optic(SPEC_YAML_PASS1):
        log.info(f"✓ Found existing OpenAPI spec, skip Optic: {SPEC_YAML_PASS1}")
        return

    log.info("No existing OpenAPI spec found, running Optic PASS1...")

    build_temp_har_from_df(df, TEMP_HAR, log)
    write_openapi_skeleton(SPEC_YAML_PASS1)

    cmd = (
        f"cd {WORKDIR} && "
        f"yes y | npx @useoptic/optic capture "
        f"{os.path.basename(SPEC_YAML_PASS1)} "
        f"--har {os.path.basename(TEMP_HAR)} "
        f"--update interactive"
    )

    log.info("Running Optic PASS1 (HAR-only)...")
    subprocess.run(
        cmd, shell=True, check=True,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    log.info(f"✓ PASS1 OpenAPI generated: {SPEC_YAML_PASS1}")


# =========================
# PASS1 endpoint 解析
# =========================

HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE"}

def split_path(path: str):
    path = re.sub(r"/+", "/", str(path).strip()).strip("/")
    if not path:
        return []
    return [seg.lower() for seg in path.split("/") if seg]

def looks_dynamic(seg: str) -> bool:
    if not seg:
        return True
    if seg.startswith("{") and seg.endswith("}"):
        return True
    if seg.isdigit():
        return True
    if re.match(r"^[0-9a-f\-]{8,}$", seg):
        return True
    if len(seg) >= 16 and re.match(r"^[a-z0-9\-_]+$", seg):
        return True
    return False

STATIC_EXTENSIONS = (
    ".js", ".css", ".png", ".jpg", ".jpeg", ".svg",
    ".ico", ".map", ".woff", ".woff2", ".ttf"
)

FRONTEND_PREFIXES = (
    "_next",
    "static",
    "assets",
    "mintlify-assets",
    "favicon.ico"
)

DOC_PREFIXES = (
    "zh-hans",
    "zh-cn",
    "en",
    "docs",
    "api-reference",
)

def is_obviously_not_api_path(path: str) -> bool:
    """
    只过滤“明显不可能是 API”的路径
    """
    path = path.lstrip("/").lower()
    segs = split_path(path)

    if not segs:
        return False

    # 1️⃣ 静态资源后缀
    if path.endswith(STATIC_EXTENSIONS):
        return True

    # 2️⃣ 前端/文档前缀
    if segs[0] in FRONTEND_PREFIXES:
        return True

    if segs[0] in DOC_PREFIXES:
        return True

    return False



def stable_prefix_key(path: str, max_depth=4):
    """
    用 path 的“稳定前缀”作为桶 key：
    - 从左到右
    - 遇到 dynamic segment 就停止
    """
    segs = split_path(path)
    prefix = []

    for s in segs:
        if looks_dynamic(s):
            break
        prefix.append(s)
        if len(prefix) >= max_depth:
            break

    return tuple(prefix)

def infer_ft_template(paths):
    """
    真正的 FT-template：
    - 每个位置独立
    - dominant token 稳定 → 保留
    - 否则 → {param}
    """
    seg_lists = [split_path(p) for p in paths]
    max_len = max((len(segs) for segs in seg_lists), default=0)

    template = []

    for i in range(max_len):
        column = [segs[i] for segs in seg_lists if i < len(segs)]
        if not column:
            continue

        counter = Counter(column)
        dominant, freq = counter.most_common(1)[0]
        dynamic_cnt = sum(1 for v in column if looks_dynamic(v))

        # 关键判断（你要的“聪明”就在这）
        if looks_dynamic(dominant) or dynamic_cnt >= freq:
            template.append("{param}")
        else:
            template.append(dominant)

    return "/".join(template)

def load_pass1_endpoints():
    """
    从 Optic OpenAPI paths 中提取 endpoint 模板：
    - 过滤非 API 路径
    - 过滤非 HTTP method
    - 按稳定前缀分桶
    - 每桶做 FT-template
    """
    with open(SPEC_YAML_PASS1, encoding="utf-8") as f:
        doc = yaml.safe_load(f)

    paths_obj = doc.get("paths") or {}
    buckets = defaultdict(list)

    for raw_path, methods in paths_obj.items():
        if not isinstance(methods, dict):
            continue

        path = str(raw_path).lstrip("/")
        if is_obviously_not_api_path(path):
            continue

        for m in methods.keys():
            method = str(m).upper()
            if method not in HTTP_METHODS:
                continue

            key = (method, stable_prefix_key(path))
            buckets[key].append(path)

    endpoints = set()
    for (method, _), plist in buckets.items():
        templ = infer_ft_template(plist)
        endpoints.add((method, templ))

    return endpoints



def endpoint_match_last_segment_fuzzy(gt_m, gt_p, pr_m, pr_p):
    """
    Method 相同，
    path 按 / 分割后：
    - 长度必须一致
    - 前 n-1 个 segment 必须一致
    - 最后一个 segment 可以不同
    """
    if gt_m != pr_m:
        return False

    gt_segs = normalize_segments(gt_p)
    pr_segs = normalize_segments(pr_p)

    if len(gt_segs) != len(pr_segs):
        return False

    # 只有一个 segment 的情况（如 "/"）
    if len(gt_segs) == 1:
        return True

    # 前 n-1 个必须完全一致
    for a, b in zip(gt_segs[:-1], pr_segs[:-1]):
        if a != b:
            return False

    # 最后一个 segment：允许不同
    return True


# =========================
# Endpoint-level 评估
# =========================
def normalize_for_eval(path: str):
    """
    评估用 normalize：
    - 小写
    - 所有动态段统一为 {param}
    """
    segs = []
    for s in str(path).strip("/").split("/"):
        s = s.strip().lower()
        if not s:
            continue
        if looks_dynamic(s):
            segs.append("{param}")
        else:
            segs.append(s)
    return segs

def endpoint_similarity(gt_path: str, pr_path: str) -> float:
    """
    计算两个 endpoint 的结构相似度 ∈ [0,1]
    """
    gt = normalize_for_eval(gt_path)
    pr = normalize_for_eval(pr_path)

    if not gt or not pr:
        return 0.0

    match = 0
    for a, b in zip(gt, pr):
        if a == b:
            match += 1
        else:
            break  # 前缀一旦断，就不再算

    return match / max(len(gt), len(pr))

def endpoint_similarity(gt_path: str, pr_path: str) -> float:
    """
    计算两个 endpoint 的结构相似度 ∈ [0,1]
    """
    gt = normalize_for_eval(gt_path)
    pr = normalize_for_eval(pr_path)

    if not gt or not pr:
        return 0.0

    match = 0
    for a, b in zip(gt, pr):
        if a == b:
            match += 1
        else:
            break  # 前缀一旦断，就不再算

    return match / max(len(gt), len(pr))

def endpoint_match_loose(
    gt_m, gt_p,
    pr_m, pr_p,
    min_similarity=0.5
):
    """
    宽松 endpoint 匹配：
    - method 必须一致
    - 前缀结构相似即可
    """
    if gt_m != pr_m:
        return False

    sim = endpoint_similarity(gt_p, pr_p)
    return sim >= min_similarity

def evaluate_endpoint_level(df, log, min_similarity=0.39):
    from collections import Counter, defaultdict
    from urllib.parse import urlparse
    from sklearn.metrics import (
        adjusted_rand_score,
        normalized_mutual_info_score,
        fowlkes_mallows_score,
    )
    from sklearn.preprocessing import LabelEncoder

    # ==================================================
    # 1️⃣ Ground Truth endpoints
    # ==================================================
    gt_eps = set()
    for g in df["ground_truth"].dropna():
        g = str(g)
        if g.startswith("("):
            m, p = g.split(")", 1)
            gt_eps.add((m.strip("(").upper(), p.lstrip("/")))

    # ==================================================
    # 2️⃣ Predicted endpoints (PASS1)
    # ==================================================
    pred_eps = load_pass1_endpoints()

    log.info(f"预测的 endpoints: {pred_eps}")
    log.info(f"GT endpoints    : {gt_eps}")

    # ==================================================
    # 3️⃣ Endpoint-level (LOOSE)
    # ==================================================
    hit_gt, hit_pred = set(), set()

    for gm, gp in gt_eps:
        for pm, pp in pred_eps:
            if endpoint_match_loose(gm, gp, pm, pp, min_similarity):
                hit_gt.add((gm, gp))
                hit_pred.add((pm, pp))
                break

    precision = len(hit_pred) / len(pred_eps) if pred_eps else 0.0
    recall = len(hit_gt) / len(gt_eps) if gt_eps else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall
        else 0.0
    )

    log.info("\n=== Endpoint-level Evaluation (LOOSE) ===")
    log.info(f"GT endpoints        : {len(gt_eps)}")
    log.info(f"Pred endpoints      : {len(pred_eps)}")
    log.info(f"Matched GT          : {len(hit_gt)}")
    log.info(f"Matched Pred        : {len(hit_pred)}")
    log.info(f"Min similarity      : {min_similarity}")
    log.info(f"Precision           : {precision:.4f}")
    log.info(f"Recall              : {recall:.4f}")
    log.info(f"F1                  : {f1:.4f}")

    # ==================================================
    # 4️⃣ Sample-level：用 LOOSE endpoint 给每条样本打预测标签
    # ==================================================
    sample_y_true = []
    sample_y_pred = []

    for _, r in df.iterrows():
        gt = r.get("ground_truth")
        if pd.isna(gt):
            continue

        method = r.get("Method")
        url = r.get("URL")
        if not isinstance(url, str):
            continue

        path = urlparse(url).path.lstrip("/")

        assigned = "UNMATCHED"
        for pm, pp in pred_eps:
            if endpoint_match_loose(method, path, pm, pp, min_similarity):
                assigned = f"({pm}){pp}"
                break

        sample_y_true.append(str(gt))
        sample_y_pred.append(assigned)

    if not sample_y_true:
        log.info("\n⚠️ 无有效样本用于样本级评估")
        return

    # ==================================================
    # 5️⃣ Sample-level 指标（Purity / ARI / NMI / FMI）
    # ==================================================
    le_true = LabelEncoder()
    le_pred = LabelEncoder()

    y_true_encoded = le_true.fit_transform(sample_y_true)
    y_pred_encoded = le_pred.fit_transform(sample_y_pred)

    # Assignment Accuracy：预测端点 == ground_truth 的样本比例（本场景下“识别对/错”看这个）
    assignment_correct = sum(1 for t, p in zip(sample_y_true, sample_y_pred) if t == p)
    assignment_accuracy = assignment_correct / len(sample_y_true)

    # Purity（聚类纯度：每簇内多数类占比之和 / n）
    contingency = defaultdict(list)
    for t, p in zip(y_true_encoded, y_pred_encoded):
        contingency[p].append(t)
    correct = sum(Counter(v).most_common(1)[0][1] for v in contingency.values())
    purity = correct / len(y_true_encoded)

    ari = adjusted_rand_score(y_true_encoded, y_pred_encoded)
    nmi = normalized_mutual_info_score(y_true_encoded, y_pred_encoded)
    fmi = fowlkes_mallows_score(y_true_encoded, y_pred_encoded)

    log.info("\n=== Sample-level Clustering Evaluation (LOOSE assignment) ===")
    log.info(f"Assignment Accuracy : {assignment_accuracy:.4f}  (assigned endpoint == ground_truth)")
    log.info(f"Purity        : {purity:.4f}")
    log.info(f"NMI           : {nmi:.4f}")




# =========================
# main
# =========================
def main():
    os.makedirs(LOG_DIR, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(message)s",
        handlers=[
            logging.FileHandler(os.path.join(LOG_DIR, LOG_FILE), encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    log = logging.getLogger("runner")

    df = pd.read_excel(INPUT_EXCEL)
    df.rename(
        columns={
            get_column_name(df, ["method"]): "Method",
            get_column_name(df, ["url"]): "URL",
            get_column_name(df, ["ground_truth"]): "ground_truth",
        },
        inplace=True,
    )
    df["Method"] = df["Method"].astype(str).str.upper()

    run_optic_pass1_from_har(df, log)
    evaluate_endpoint_level(df, log)

    log.info("\nDone.")


if __name__ == "__main__":
    main()
