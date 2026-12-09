import logging
import os
import sys
import json
import re
import subprocess
from datetime import datetime, timezone
from collections import Counter, defaultdict
from urllib.parse import urlparse, parse_qs

import pandas as pd
import yaml


# =========================
# 配置
# =========================
Proj = "overleaf"

LOG_DIR = "Bt1Mitproxy2swagger"
LOG_FILE = f"mitmproxy2swagger_{Proj}.log"

DATA_DIR = "Data"
INPUT_EXCEL = os.path.join(os.getcwd(), DATA_DIR, f"{Proj}.xlsx")

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "openapi_out")
os.makedirs(OUT_DIR, exist_ok=True)

HAR_FILE = os.path.join(OUT_DIR, f"{Proj}.har")
SPEC_YAML_PASS1 = os.path.join(OUT_DIR, f"{Proj}.openapi.pass1.yml")


# =========================
# 工具函数
# =========================
def get_column_name(df, possible_names):
    cols = {c.lower(): c for c in df.columns}
    for n in possible_names:
        if n.lower() in cols:
            return cols[n.lower()]
    return None


def extract_query_params(url):
    return {k: v[-1] for k, v in parse_qs(urlparse(url).query).items()}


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
            headers.append({"name": k.strip(), "value": v.strip()})
    return headers


def is_id(seg):
    return seg.isdigit() or re.match(r"^[0-9a-fA-F\-]{8,}$", seg)


# =========================
# HAR 构造
# =========================
def build_har_from_excel(df, log):
    entries = []
    now = datetime.now(timezone.utc).isoformat()

    for _, r in df.iterrows():
        url = str(r["URL"])
        if not url.startswith("http"):
            continue

        entry = {
            "startedDateTime": now,
            "time": 0,
            "request": {
                "method": r["Method"],
                "url": url,
                "httpVersion": "HTTP/1.1",
                "headers": parse_headers_maybe(r.get("Header", "")),
                "queryString": [{"name": k, "value": v} for k, v in extract_query_params(url).items()],
                "cookies": [],
                "headersSize": -1,
                "bodySize": 0,
            },
            "response": {
                "status": 200,
                "statusText": "OK",
                "httpVersion": "HTTP/1.1",
                "headers": [],
                "cookies": [],
                "content": {"size": 0, "mimeType": "application/json", "text": ""},
                "redirectURL": "",
                "headersSize": -1,
                "bodySize": 0,
            },
            "cache": {},
            "timings": {"send": 0, "wait": 0, "receive": 0},
        }
        entries.append(entry)

    har = {"log": {"version": "1.2", "creator": {"name": "excel2har"}, "entries": entries}}
    with open(HAR_FILE, "w", encoding="utf-8") as f:
        json.dump(har, f, indent=2)

    log.info(f"✓ HAR 生成完成: {len(entries)} entries")


# =========================
# mitmproxy2swagger
# =========================
def run_mitmproxy2swagger(prefix, log):
    subprocess.run(
        ["mitmproxy2swagger", "-i", HAR_FILE, "-o", SPEC_YAML_PASS1, "-p", prefix],
        check=True,
    )
    log.info("✓ PASS1 OpenAPI 生成完成")


def unignore_templates():
    lines = open(SPEC_YAML_PASS1, encoding="utf-8").readlines()
    out = []
    for l in lines:
        out.append(l.replace("ignore:", "", 1) if "ignore:" in l else l)
    open(SPEC_YAML_PASS1, "w", encoding="utf-8").writelines(out)


# =========================
# PASS1 endpoint 解析
# =========================
def load_pass1_endpoints():
    """
    PASS1 endpoint 解析策略：
    1. paths 非空：使用其中的 method
    2. paths 为空：从 x-path-templates 取，method fallback 为 GET
    """
    with open(SPEC_YAML_PASS1, encoding="utf-8") as f:
        doc = yaml.safe_load(f)

    endpoints = set()

    paths = doc.get("paths", {}) or {}
    if isinstance(paths, dict) and len(paths) > 0:
        for p, methods in paths.items():
            if isinstance(methods, dict):
                for m in methods.keys():
                    endpoints.add((m.upper(), p.lstrip("/")))
            else:
                # 极端异常情况
                endpoints.add(("GET", p.lstrip("/")))
        return endpoints

    # fallback: x-path-templates（method 不知道 → GET）
    templates = doc.get("x-path-templates", [])
    for t in templates:
        if isinstance(t, str):
            endpoints.add(("GET", t.lstrip("/")))

    return endpoints



# =========================
# 严格但合理的 endpoint 匹配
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

def evaluate_endpoint_level(df, log, min_similarity=0.3):
    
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

    precision = len(hit_gt) / len(pred_eps) if pred_eps else 0.0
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

    # Purity
    contingency = defaultdict(list)
    for t, p in zip(y_true_encoded, y_pred_encoded):
        contingency[p].append(t)
    correct = sum(Counter(v).most_common(1)[0][1] for v in contingency.values())
    purity = correct / len(y_true_encoded)

    ari = adjusted_rand_score(y_true_encoded, y_pred_encoded)
    nmi = normalized_mutual_info_score(y_true_encoded, y_pred_encoded)
    fmi = fowlkes_mallows_score(y_true_encoded, y_pred_encoded)

    log.info("\n=== Sample-level Clustering Evaluation (LOOSE assignment) ===")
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
    df.rename(columns={
        get_column_name(df, ["method"]): "Method",
        get_column_name(df, ["url"]): "URL",
        get_column_name(df, ["ground_truth"]): "ground_truth",
    }, inplace=True)

    df["Method"] = df["Method"].astype(str).str.upper()

    build_har_from_excel(df, log)

    urls = df["URL"].dropna().tolist()
    host = Counter([urlparse(u).netloc for u in urls if u.startswith("http")]).most_common(1)[0][0]
    prefix = "http://" + host

    output_file = f"./Bt1Mitproxy2swagger/openapi_out/{Proj}.openapi.pass1.yml"

    if not os.path.exists(output_file):
        run_mitmproxy2swagger(prefix, log)
    else:
        print(f"{output_file} 已存在，跳过 run_mitmproxy2swagger")
    unignore_templates()

    evaluate_endpoint_level(df, log)

    log.info("\nDone.")


if __name__ == "__main__":
    main()
