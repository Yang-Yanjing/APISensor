#!/usr/bin/env python3
"""
场景：10 个测试样例，2 个真实端点；请求路径故意用错写/变体，使 Optic 推断的预测端点集合 ≠ 真实端点集合。
方法：Optic，输出格式与 Optic.py 完全一致。
"""
import logging
import os
import sys

import pandas as pd

# 保证能 import Optic
_script_dir = os.path.dirname(os.path.abspath(__file__))
if _script_dir not in sys.path:
    sys.path.insert(0, _script_dir)

# 真实端点（GT）2 个：干净路径
GT_ENDPOINT_1 = ("POST", "api/v1/users/login")
GT_ENDPOINT_2 = ("GET", "api/v1/user/me")

BASE_URL = os.environ.get("OPTIC_TEST_BASE_URL", "https://api.example.com")

# 工作目录（独立于主流程）
RQ2_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKDIR = os.path.join(RQ2_ROOT, "Bt2Optic", "optic_10s2e")
LOG_DIR = os.path.join(RQ2_ROOT, "Bt2Optic", "logs")
LOG_FILE = os.path.join(LOG_DIR, "optic_10s2e.log")


def _url(method, path):
    return f"{BASE_URL.rstrip('/')}/{path.lstrip('/')}"


def _gt(method, path):
    return f"({method}){path}"


def build_10_samples_df():
    """
    构造复杂数据：10 条样本对应 2 个真实端点，但每条请求的 path 使用错写/变体，
    使 Optic 从 HAR 推断出的预测端点（如 a.pi/..., users_/..., v2/..., us.er/...）
    与真实端点（api/v1/users/login, api/v1/user/me）不同。
    """
    # (Method, 请求 path, ground_truth 端点) — path 与 GT 不同，Optic 会产出不同的 pred 端点
    samples = [
        ("POST", "a.pi/v1/users/login", GT_ENDPOINT_1),
        ("POST", "api/v1/users_/login", GT_ENDPOINT_1),
        ("POST", "api/v1/us.ers/login", GT_ENDPOINT_1),
        ("POST", "api/v2/users/login", GT_ENDPOINT_1),
        ("POST", "api/v1/user/login", GT_ENDPOINT_1),
        ("GET", "api/v1/us.er/me", GT_ENDPOINT_2),
        ("GET", "api/v1/user/me_", GT_ENDPOINT_2),
        ("GET", "a.pi/v1/user/me", GT_ENDPOINT_2),
        ("GET", "api/v1/user/profile", GT_ENDPOINT_2),
        ("GET", "api/v2/user/me", GT_ENDPOINT_2),
    ]
    rows = []
    for method, path, (gt_method, gt_path) in samples:
        rows.append({
            "Method": method,
            "URL": _url(method, path),
            "ground_truth": _gt(gt_method, gt_path),
        })
    return pd.DataFrame(rows)


def main():
    os.makedirs(WORKDIR, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)

    # 与 Optic.py 相同的 logging 配置
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(message)s",
        handlers=[
            logging.FileHandler(LOG_FILE, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    log = logging.getLogger("runner")

    df = build_10_samples_df()
    df["Method"] = df["Method"].astype(str).str.upper()

    # 注入 Optic 的路径，复用 HAR + Optic + 评估
    import Optic as O

    O.WORKDIR = WORKDIR
    O.SPEC_YAML_PASS1 = os.path.join(WORKDIR, "10s2e.openapi.pass1.yml")
    O.TEMP_HAR = os.path.join(WORKDIR, "temp.har")
    O.LOG_DIR = LOG_DIR
    O.LOG_FILE = LOG_FILE

    # 强制本轮跑 Optic（不读已有 spec）
    _spec = O.SPEC_YAML_PASS1
    if os.path.exists(_spec):
        try:
            os.remove(_spec)
        except Exception:
            pass

    O.run_optic_pass1_from_har(df, log)
    # 严格匹配：只有 path 完全一致才算对，错写/变体不算 → 预测端点与 GT 不同时结果为 0
    O.evaluate_endpoint_level(df, log, min_similarity=1.0)

    log.info("\nDone.")


if __name__ == "__main__":
    main()
