import logging
import math
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd
from tqdm import tqdm
from urllib.parse import parse_qs, urlparse


# =========================
# ========== Config =======
# =========================

@dataclass(frozen=True)
class PipelineConfig:
    project: str = "Lexify"
    data_dir: str = os.path.join("Data")
    logs_dir: str = "B2Doc2Vec"
    log_prefix: str = "Doc2vec"     # 保持原日志文件名风格
    d2spec_threshold: int = 1       # T=1，和你原来一致

    # 你原来这里是 index>=2442 -> flag False
    train_cutoff_index: int = 2442


# =========================
# ======= Utilities =======
# =========================

HOST_PATTERN = re.compile(r"^https?:/{1,2}[^/]+")


def setup_logger(cfg: PipelineConfig) -> logging.Logger:
    os.makedirs(cfg.logs_dir, exist_ok=True)
    log_file = os.path.join(cfg.logs_dir, f"{cfg.log_prefix}_{cfg.project}.log")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )
    return logging.getLogger(__name__)


def get_column_name(df: pd.DataFrame, possible_names: List[str]) -> Optional[str]:
    """查找列名（不区分大小写）"""
    df_columns_lower = {col.lower(): col for col in df.columns}
    for name in possible_names:
        if name.lower() in df_columns_lower:
            return df_columns_lower[name.lower()]
    return None


def extract_query_params(url: str) -> Dict[str, str]:
    parsed_url = urlparse(url)
    query_params = parse_qs(parsed_url.query)
    return {k: v[-1] for k, v in query_params.items()}


def strip_host_regex(path: str) -> str:
    """
    删除 http(s)://host，并保证：
    - 不以 / 开头
    - 不为空
    """
    if not path:
        return ""
    path = HOST_PATTERN.sub("", path)
    return path.lstrip("/")


# =========================
# ====== Data Loading =====
# =========================

class DataLoader:
    """
    职责：
    1) 读Excel
    2) 识别/标准化列名
    3) 标准化Method列（upper）
    4) 返回 DataFrame + 是否存在 ground_truth
    """

    def __init__(self, cfg: PipelineConfig, log: logging.Logger):
        self.cfg = cfg
        self.log = log

    def load(self) -> Tuple[pd.DataFrame, bool]:
        excel_file = os.path.join(os.path.dirname("./"), self.cfg.data_dir, f"{self.cfg.project}.xlsx")

        if not os.path.exists(excel_file):
            self.log.error(f"文件不存在: {excel_file}")
            raise FileNotFoundError(excel_file)

        self.log.info(f"正在读取Excel文件: {excel_file}")
        df = pd.read_excel(excel_file)
        self.log.info(f"成功读取 {len(df)} 行数据")
        self.log.info(f"列名: {df.columns.tolist()}")

        df, has_gt = self._normalize_schema(df)
        return df, has_gt

    def _normalize_schema(self, df: pd.DataFrame) -> Tuple[pd.DataFrame, bool]:
        method_col = get_column_name(df, ["Method", "method", "METHOD"])
        url_col = get_column_name(df, ["URL", "url", "Url"])
        header_col = get_column_name(df, ["Header", "header", "HEADER", "Headers", "headers"])
        data_col = get_column_name(df, ["Data", "data", "DATA", "Body", "body"])
        gt_col = get_column_name(df, ["ground_truth", "Ground_Truth", "GROUND_TRUTH", "GroundTruth", "groundtruth"])

        if not method_col:
            self.log.info("错误: 找不到 Method 列")
            self.log.info(f"可用的列: {df.columns.tolist()}")
            raise ValueError("Missing Method column")

        if not url_col:
            self.log.info("错误: 找不到 URL 列")
            self.log.info(f"可用的列: {df.columns.tolist()}")
            raise ValueError("Missing URL column")

        self.log.info(f"✓ 检测到列: Method={method_col}, URL={url_col}, Header={header_col}, Data={data_col}")

        has_ground_truth = gt_col is not None
        if has_ground_truth:
            self.log.info(f"✓ 检测到ground_truth列: {gt_col}，将用于评价指标计算")
        else:
            self.log.info("⚠ 未检测到ground_truth列，仅统计发现的API数量")

        rename_dict = {}
        if method_col != "Method":
            rename_dict[method_col] = "Method"
        if url_col != "URL":
            rename_dict[url_col] = "URL"
        if header_col and header_col != "Header":
            rename_dict[header_col] = "Header"
        if data_col and data_col != "Data":
            rename_dict[data_col] = "Data"
        if gt_col and gt_col != "ground_truth":
            rename_dict[gt_col] = "ground_truth"

        if rename_dict:
            df = df.rename(columns=rename_dict)
            self.log.info(f"✓ 列名已标准化: {rename_dict}")

        df["Method"] = df["Method"].astype(str).str.upper()
        unique_methods = df["Method"].unique()
        self.log.info(f"✓ 检测到的HTTP方法: {list(unique_methods)}")
        return df, has_ground_truth


# =========================
# ===== URL Normalize =====
# =========================

class UrlNormalizer:
    """
    职责：
    1) 过滤非API路径（静态资源/文档等）
    2) 自动学习 ID 模式
    3) 将路径中的 ID 替换为 {id_type}
    4) 输出 url_dict: normalized_url -> list(traffic_tuple)
    """

    STATIC_EXTENSIONS = [
        ".md", ".html", ".htm", ".pdf", ".txt", ".doc", ".docx",
        ".css", ".js", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".ico",
        ".woff", ".woff2", ".ttf", ".eot", ".map", ".xml", ".json",
        ".zip", ".tar", ".gz", ".rar", ".7z",
    ]

    DOC_PATTERNS = [
        "/api-reference/", "/docs/", "/documentation/", "/help/",
        "/swagger/", "/api-docs/", "/reference/", "/guide/",
        "/zh-cn/", "/zh-hans/", "/en-us/", "/zh/", "/en/", "/photos/", "/js/",
    ]

    NON_ID_PARTS = {
        "v1", "v2", "v3", "v4", "v5", "api",
        "users", "admin", "auth", "login", "logout", "register",
        "products", "orders", "items", "resources", "docs", "swagger",
        "status", "health", "ping", "info", "metrics", "stats",
        "get", "list", "create", "update", "delete", "edit", "view", "add", "remove",
    }

    def __init__(self, cfg: PipelineConfig, log: logging.Logger):
        self.cfg = cfg
        self.log = log

    def extract_key_value(self, df: pd.DataFrame) -> Dict[str, List[Tuple[Any, ...]]]:
        all_url_paths = self._collect_paths(df)
        known_ids, learned_patterns = self.analyze_id_patterns(all_url_paths)
        if known_ids:
            print(f"✓ 自动学习到{len(known_ids)}种ID模式")

        url_dict: Dict[str, List[Tuple[Any, ...]]] = defaultdict(list)
        has_ground_truth = "ground_truth" in df.columns

        index = 0
        for _, row in df.iterrows():
            method = row.get("Method", "")
            url = row.get("URL", "")
            header = row.get("Header", "")
            data = row.get("Data", "")
            ground_truth = row.get("ground_truth", None) if has_ground_truth else None

            if not url or not isinstance(url, str):
                continue

            try:
                parsed_url = urlparse(url)
            except Exception:
                continue

            if self._should_filter(parsed_url.path):
                continue

            if self._has_dense_url_encoding(parsed_url.path):
                continue

            url_parameter = extract_query_params(url)

            normalized_path = self._normalize_path(parsed_url.path, learned_patterns)
            normalized_url = parsed_url._replace(path=normalized_path, query="").geturl()

            flag = not (index >= self.cfg.train_cutoff_index)
            original_url = url

            url_dict[normalized_url].append(
                (method, url_parameter, header, data, index, flag, ground_truth, original_url)
            )
            index += 1

        return url_dict

    def _collect_paths(self, df: pd.DataFrame) -> List[str]:
        paths = []
        for _, row in df.iterrows():
            url = row.get("URL", row.get("url", ""))
            if url and isinstance(url, str):
                try:
                    paths.append(urlparse(url).path)
                except Exception:
                    continue
        return paths

    def _should_filter(self, path: str) -> bool:
        path_lower = (path or "").lower()
        if any(path_lower.endswith(ext) for ext in self.STATIC_EXTENSIONS):
            return True
        if any(pattern in path_lower for pattern in self.DOC_PATTERNS):
            return True
        return False

    def _has_dense_url_encoding(self, path: str) -> bool:
        if "%" not in path:
            return False

        encoded_chars = path.count("%")
        total_chars = len(path)
        if total_chars > 0 and (encoded_chars / total_chars) > 0.15:
            return True

        chinese_encoded_pattern = r"(%E[0-9A-Fa-f]%[0-9A-Fa-f]{2}%[0-9A-Fa-f]{2})+"
        if re.search(chinese_encoded_pattern, path):
            chinese_chars = len(re.findall(r"%E[0-9A-Fa-f]%[0-9A-Fa-f]{2}%[0-9A-Fa-f]{2}", path))
            if chinese_chars >= 3:
                return True

        return False

    def _normalize_path(self, path: str, learned_patterns: Dict[str, str]) -> str:
        path_parts = path.split("/")
        normalized_parts: List[str] = []
        non_empty_parts = [p for p in path_parts if p]

        for i, part in enumerate(path_parts):
            if not part:
                normalized_parts.append(part)
                continue

            previous_part = path_parts[i - 1] if i > 0 else None
            current_idx = non_empty_parts.index(part) if part in non_empty_parts else -1
            previous_parts = non_empty_parts[:current_idx] if current_idx > 0 else []

            is_id, id_type = self.is_id_pattern(
                part=part,
                previous_part=previous_part,
                previous_parts=previous_parts,
                learned_patterns=learned_patterns,
            )
            if is_id:
                normalized_parts.append(f"{{{id_type}}}")
            else:
                normalized_parts.append(part)

        normalized_path = "/".join(normalized_parts)
        if not normalized_path.startswith("/"):
            normalized_path = "/" + normalized_path
        if normalized_path != "/" and normalized_path.endswith("/"):
            normalized_path = normalized_path[:-1]
        return normalized_path

    def is_id_pattern(
        self,
        part: str,
        previous_part: Optional[str] = None,
        previous_parts: Optional[List[str]] = None,
        learned_patterns: Optional[Dict[str, str]] = None,
    ) -> Tuple[bool, Optional[str]]:
        """判断URL路径部分是否符合ID模式（复刻你原逻辑）"""
        if part.lower() in self.NON_ID_PARTS:
            return False, None

        if re.match(r"^(api-)?v\d+$", part, re.IGNORECASE):
            return False, None

        # /user/name/xxx -> username
        if previous_parts and len(previous_parts) >= 2:
            if previous_parts[-2:] == ["user", "name"]:
                return True, "username"

        if learned_patterns:
            for pattern, id_type in learned_patterns.items():
                if re.match(pattern, part):
                    return True, id_type

        # MongoDB ObjectId
        if re.match(r"^[0-9a-f]{24}$", part, re.IGNORECASE):
            return True, "object_id"

        # UUID
        if re.match(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", part):
            return True, "uuid"

        # short uuid
        if re.match(r"^[a-zA-Z0-9]{16}$", part) and any(c.isalpha() for c in part) and any(c.isdigit() for c in part):
            return True, "short_uuid"

        # long hex id
        if re.match(r"^[0-9a-f]{20,32}$", part, re.IGNORECASE):
            return True, "hex_id"

        # numeric id
        if part.isdigit():
            id_contexts = {
                "user": "user_id", "customer": "customer_id", "order": "order_id",
                "product": "product_id", "item": "item_id", "resource": "resource_id",
                "memo": "memo_id", "project": "project_id", "doc": "doc_id",
                "teacher": "teacher_id", "student": "student_id", "class": "class_id",
                "course": "course_id", "id": "general_id", "build": "build_id",
            }
            if previous_part and previous_part.lower() in id_contexts:
                return True, id_contexts[previous_part.lower()]
            return True, "numeric_id"

        return False, None

    def analyze_id_patterns(self, url_paths: List[str]) -> Tuple[Dict[str, Any], Dict[str, str]]:
        """分析URL路径集合以自动发现ID模式（复刻你原逻辑）"""
        all_parts = []
        for url_path in url_paths:
            parts = [p for p in url_path.split("/") if p]
            all_parts.extend(parts)

        potential_patterns: Dict[str, str] = {}
        known_ids: Dict[str, Any] = {}

        id_patterns = [
            (r"^\d+$", "numeric_id"),
            (r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", "uuid"),
            (r"^[a-zA-Z]+\d+$", "prefixed_id"),
            (r"^[a-zA-Z]+[\-_\.]\d+$", "separated_id"),
            (r"^[A-Za-z0-9]{6,}$", "alphanumeric_id"),
        ]

        prefix_counter: Dict[str, Dict[str, Any]] = {}

        for part in all_parts:
            if part.lower() in self.NON_ID_PARTS:
                continue
            if re.match(r"^(api-)?v\d+$", part, re.IGNORECASE):
                continue

            for pattern, type_name in id_patterns:
                if re.match(pattern, part):
                    if type_name == "prefixed_id":
                        prefix_match = re.match(r"^([a-zA-Z]+)", part)
                        if prefix_match:
                            prefix = prefix_match.group(1).lower()
                            if prefix not in ["v", "api"]:
                                if prefix not in prefix_counter:
                                    prefix_counter[prefix] = {"count": 0, "examples": []}
                                prefix_counter[prefix]["count"] += 1
                                if len(prefix_counter[prefix]["examples"]) < 5:
                                    prefix_counter[prefix]["examples"].append(part)

        for prefix, data in prefix_counter.items():
            if data["count"] >= 3:
                pattern = f"^{prefix}\\d+$"
                id_type = f"{prefix}_id"
                potential_patterns[pattern] = id_type
                known_ids[id_type] = {"pattern": pattern, "examples": data["examples"]}

        return known_ids, potential_patterns


# =========================
# ======= D2Spec Core =====
# =========================

def d2spec_dist_single(p1: List[str], p2: List[str]) -> float:
    if len(p1) != len(p2):
        return float("inf")

    sim = 0.0
    for a, b in zip(p1, p2):
        if a == b and not (a.startswith("{") or b.startswith("{")):
            sim += 1
        elif a.startswith("{") or b.startswith("{"):
            sim += 0.8
    return len(p1) - sim


def d2spec_cluster_distance(c1: List[List[str]], c2: List[List[str]]) -> float:
    return min(d2spec_dist_single(p1, p2) for p1 in c1 for p2 in c2)


@lru_cache(maxsize=None)
def d2spec_dist_single_cached(p1: Tuple[str, ...], p2: Tuple[str, ...]) -> float:
    sim = 0.0
    for a, b in zip(p1, p2):
        if a == b and not (a.startswith("{") or b.startswith("{")):
            sim += 1
        elif a.startswith("{") or b.startswith("{"):
            sim += 0.8
    return len(p1) - sim


def d2spec_cluster_distance_fast(c1: List[List[str]], c2: List[List[str]], T: float) -> float:
    best = float("inf")
    for p1 in c1:
        p1t = tuple(p1)
        for p2 in c2:
            d = d2spec_dist_single_cached(p1t, tuple(p2))
            if d < best:
                best = d
                if best < T:
                    return best
    return best


def d2spec_hierarchical_clustering(paths: List[List[str]], T: float = 1) -> List[List[List[str]]]:
    # 先对 path 去重（log → doc 规模）
    paths = list({tuple(p): p for p in paths}.values())
    clusters: List[List[List[str]]] = [[p] for p in paths]

    round_id = 0
    progress = True

    with tqdm(total=len(paths), desc="D2Spec HAC rounds", leave=False) as round_bar:
        while len(clusters) > 1 and progress:
            progress = False
            min_dist = float("inf")
            pair = None

            n = len(clusters)
            for i in tqdm(range(n), desc=f"Distance scan (round {round_id})", leave=False):
                ci = clusters[i]
                for j in range(i + 1, n):
                    cj = clusters[j]

                    if len(ci) == 1 and len(cj) == 1:
                        d = d2spec_dist_single_cached(tuple(ci[0]), tuple(cj[0]))
                    else:
                        d = d2spec_cluster_distance_fast(ci, cj, T)

                    if d < min_dist:
                        min_dist = d
                        pair = (i, j)

            if pair and min_dist < T:
                i, j = pair
                merged = clusters[i] + clusters[j]
                clusters = [c for k, c in enumerate(clusters) if k not in (i, j)]
                clusters.append(merged)

                progress = True
                round_id += 1
                round_bar.update(1)
                round_bar.set_postfix(clusters=len(clusters), last_min_dist=f"{min_dist:.2f}")

    return clusters


class D2SpecClusterer:
    """
    职责：
    1) 输入 url_dict（normalized_url -> traffic tuples）
    2) 按 method 聚合路径
    3) 每个 method 跑 D2Spec HAC
    4) 输出 res_dict: cluster_id -> samples(list of tuples)
       结构保持你原来的 d2spec_cluster 输出格式
    """

    def __init__(self, cfg: PipelineConfig, log: logging.Logger):
        self.cfg = cfg
        self.log = log

    def cluster(self, url_dict: Dict[str, List[Tuple[Any, ...]]]) -> Dict[int, List[Tuple[Any, ...]]]:
        result: Dict[int, List[Tuple[Any, ...]]] = {}
        cluster_id = 0

        method_to_items: Dict[str, List[Tuple[List[str], Tuple[Any, ...]]]] = defaultdict(list)

        for norm_url, traffic_list in url_dict.items():
            path = norm_url.split("?", 1)[0]
            segments = [s for s in path.split("/") if s]
            if not segments:
                continue
            for traffic in traffic_list:
                method = traffic[0]
                method_to_items[method].append((segments, traffic))

        for method, items in method_to_items.items():
            paths = [x[0] for x in items]
            clusters = d2spec_hierarchical_clustering(paths, T=self.cfg.d2spec_threshold)

            self.log.info(f"D2Spec: {method} → {len(clusters)} clusters")

            for cluster in clusters:
                # 防御：按路径长度分桶（与你原逻辑一致）
                length_buckets: Dict[int, List[List[str]]] = defaultdict(list)
                for p in cluster:
                    length_buckets[len(p)].append(p)

                template_path = "/"
                for same_len_cluster in length_buckets.values():
                    if not same_len_cluster:
                        continue

                    seg_len = len(same_len_cluster[0])
                    template: List[str] = []
                    for i in range(seg_len):
                        col = {p[i] for p in same_len_cluster}
                        if len(col) == 1:
                            template.append(next(iter(col)))
                        else:
                            template.append("{param}")
                    template_path = "/" + "/".join(template)

                result[cluster_id] = []
                for segs, traffic in items:
                    if segs in cluster:
                        (
                            method_,
                            url_parameter,
                            header,
                            data,
                            index,
                            flag,
                            ground_truth,
                            original_url,
                        ) = traffic

                        result[cluster_id].append(
                            (
                                index,
                                flag,
                                method_,
                                template_path,
                                url_parameter,
                                header,
                                data,
                                ground_truth,
                                original_url,
                            )
                        )

                self.log.info(
                    f"D2Spec Cluster {cluster_id}: "
                    f"{method} {template_path} "
                    f"({len(result[cluster_id])} samples)"
                )

                cluster_id += 1

        return result


# =========================
# ======= Evaluation ======
# =========================

def convert_clusters_to_discovered_apis(
    res_dict: Dict[int, List[Tuple[Any, ...]]],
    method_name: str,
) -> Dict[int, List[Dict[str, Any]]]:
    """
    将聚类结果转换为与原评估逻辑兼容的 discovered_api_groups
    """
    discovered_api_groups: Dict[int, List[Dict[str, Any]]] = defaultdict(list)

    for cluster_id, traffic_list in res_dict.items():
        for traffic in traffic_list:
            # 支持新旧格式（保持你原来的兼容判断）
            if len(traffic) == 10:
                index, flag, method, url, url_parameter, header, data, ground_truth, original_url, daegc_label = traffic
            elif len(traffic) == 9:
                if isinstance(traffic[8], str) and ("/" in traffic[8] or traffic[8].startswith("http")):
                    index, flag, method, url, url_parameter, header, data, ground_truth, original_url = traffic
                    daegc_label = 0
                else:
                    index, flag, method, url, url_parameter, header, data, ground_truth, daegc_label = traffic
                    original_url = url
            else:
                index, flag, method, url, url_parameter, header, data, ground_truth = traffic
                daegc_label = 0
                original_url = url

            method = method.upper() if isinstance(method, str) else method
            method_offset = hash(method) % 10000
            final_id = int(cluster_id) * 100000 + method_offset * 10 + int(daegc_label)

            api_obj = {
                "index": index,
                "method": method,
                "path": url,
                "original_path": original_url,
                "parameters": url_parameter,
                "header": header,
                "data": data,
                "flag": flag,
                "ground_truth": ground_truth,
                "final_id": final_id,
                "method_offset": method_offset,
                "similarity_score": 0.8,
                "confidence": "medium",
            }
            discovered_api_groups[final_id].append(api_obj)

    return discovered_api_groups


class ClusteringEvaluator:
    """
    职责：
    1) 将 all_results 整合成 discovered_apis
    2) 从 df 抽 ground truth endpoints
    3) 生成 discovered endpoints
    4) 计算集合指标 + 样本聚类指标
    """

    def __init__(self, log: logging.Logger):
        self.log = log

    def evaluate(
        self,
        all_results: Dict[str, Dict[int, List[Tuple[Any, ...]]]],
        original_df: Optional[pd.DataFrame],
        has_ground_truth: bool = False,
    ) -> None:
        from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score, fowlkes_mallows_score
        from sklearn.preprocessing import LabelEncoder

        self.log.info("\n" + "=" * 60)
        self.log.info("开始评估Doc2vec聚类结果...")   # 保留原输出文本
        self.log.info("=" * 60)

        discovered_apis: Dict[str, Dict[str, Any]] = {}

        for method_name, res_dict in all_results.items():
            if not res_dict:
                continue

            api_groups = convert_clusters_to_discovered_apis(res_dict, method_name)

            if method_name not in discovered_apis:
                discovered_apis[method_name] = {
                    "api_groups": {},
                    "cluster_info": {},
                    "group_metrics": {},
                }
            discovered_apis[method_name]["api_groups"] = api_groups

        gt_endpoints_set = self._collect_ground_truth_endpoints(original_df, has_ground_truth)
        discovered_endpoints, cluster_details = self._build_discovered_endpoints(discovered_apis)

        discovered_endpoints_set = set(discovered_endpoints.values())

        # 样本级标签（更真实：用原始URL）
        sample_y_true, sample_y_pred = self._build_sample_labels(discovered_apis)

        precision = recall = f1 = 0.0

        if has_ground_truth:
            identified = gt_endpoints_set & discovered_endpoints_set
            missing = gt_endpoints_set - discovered_endpoints_set
            false_positive = discovered_endpoints_set - gt_endpoints_set

            recall = len(identified) / len(gt_endpoints_set) if gt_endpoints_set else 0.0
            precision = len(identified) / len(discovered_endpoints_set) if discovered_endpoints_set else 0.0
            f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

            self.log.info(f"\n详细分析:")
            self.log.info(f"  Ground Truth端点总数: {len(gt_endpoints_set)}")
            self.log.info(f"  发现的端点总数: {len(discovered_endpoints_set)}")
            self.log.info(f"  正确识别的端点: {len(identified)}")
            self.log.info(f"  未识别的端点: {len(missing)}")
            self.log.info(f"  误识别的端点: {len(false_positive)}")

            if missing:
                self.log.info(f"\n  未被识别的端点 (共{len(missing)}个):")
                for endpoint in sorted(missing):
                    self.log.info(f"    - {endpoint}")

            if false_positive:
                self.log.info(f"\n  误识别的端点 (共{len(false_positive)}个):")
                for endpoint in sorted(false_positive):
                    cluster_id = [cid for cid, ep in discovered_endpoints.items() if ep == endpoint][0]
                    details = cluster_details[cluster_id]
                    self.log.info(f"    - {endpoint} (样本数: {details['sample_count']})")

            if identified:
                self.log.info(f"\n  正确识别的端点 (共{len(identified)}个):")
                for endpoint in sorted(identified):
                    cluster_id = [cid for cid, ep in discovered_endpoints.items() if ep == endpoint][0]
                    details = cluster_details[cluster_id]
                    self.log.info(f"    - {endpoint} (样本数: {details['sample_count']})")

        if sample_y_true and sample_y_pred:
            le_true = LabelEncoder()
            le_pred = LabelEncoder()
            y_true_encoded = le_true.fit_transform(sample_y_true)
            y_pred_encoded = le_pred.fit_transform(sample_y_pred)

            purity = self._purity_score(y_true_encoded, y_pred_encoded)
            ari = adjusted_rand_score(y_true_encoded, y_pred_encoded)
            nmi = normalized_mutual_info_score(y_true_encoded, y_pred_encoded)
            fmi = fowlkes_mallows_score(y_true_encoded, y_pred_encoded)

            self.log.info("\n集合级别评价指标:")
            self.log.info(f"  Precision     = {precision:.4f}")
            self.log.info(f"  Recall        = {recall:.4f}")
            self.log.info(f"  F1-Score      = {f1:.4f}")

            self.log.info(f"\n样本级别聚类质量指标:")
            self.log.info(f"  Purity        = {purity:.4f}")
            # self.log.info(f"  ARI           = {ari:.4f}")
            self.log.info(f"  NMI           = {nmi:.4f}")
            # self.log.info(f"  FMI           = {fmi:.4f}")

        self.log.info("=" * 60)

    def _collect_ground_truth_endpoints(self, df: Optional[pd.DataFrame], has_gt: bool) -> set:
        gt_endpoints_set = set()
        if not has_gt or df is None or "ground_truth" not in df.columns:
            return gt_endpoints_set

        for gt in df["ground_truth"].dropna():
            gt_str = str(gt).strip()
            if not gt_str or gt_str.lower() == "nan":
                continue
            if not gt_str.startswith("("):
                continue

            parts = gt_str.split(")", 1)
            if len(parts) != 2:
                continue

            method_part = (parts[0] + ")").upper()
            path_part = parts[1]

            if path_part.startswith("http://") or path_part.startswith("https://"):
                parsed = urlparse(path_part)
                path_part = parsed.path

            path_part = path_part.lstrip("/")
            gt_endpoints_set.add(method_part + path_part)

        return gt_endpoints_set

    def _build_discovered_endpoints(
        self,
        discovered_apis: Dict[str, Dict[str, Any]],
    ) -> Tuple[Dict[int, str], Dict[int, Dict[str, Any]]]:
        discovered_endpoints: Dict[int, str] = {}
        cluster_details: Dict[int, Dict[str, Any]] = {}

        for host, discovery_result in discovered_apis.items():
            api_groups = discovery_result["api_groups"]
            for group_id, apis in api_groups.items():
                if not apis:
                    continue

                final_id_groups: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
                for api in apis:
                    final_id = api.get("final_id", group_id)
                    final_id_groups[final_id].append(api)

                for final_id, cluster_apis in final_id_groups.items():
                    methods = [api["method"] for api in cluster_apis]
                    paths = [api["path"] for api in cluster_apis]
                    most_common_method = Counter(methods).most_common(1)[0][0]
                    most_common_path = Counter(paths).most_common(1)[0][0]

                    if isinstance(most_common_path, str) and (most_common_path.startswith("http://") or most_common_path.startswith("https://")):
                        parsed = urlparse(most_common_path)
                        path = parsed.path.lstrip("/")
                    else:
                        path = str(most_common_path).lstrip("/")

                    clean_path = strip_host_regex(path)
                    endpoint_str = f"({most_common_method}){clean_path}"

                    discovered_endpoints[final_id] = endpoint_str
                    cluster_details[final_id] = {
                        "method": most_common_method,
                        "path": clean_path,
                        "sample_count": len(cluster_apis),
                    }

        return discovered_endpoints, cluster_details

    def _build_sample_labels(self, discovered_apis: Dict[str, Dict[str, Any]]) -> Tuple[List[str], List[int]]:
        sample_y_true: List[str] = []
        sample_y_pred: List[int] = []

        for host, discovery_result in discovered_apis.items():
            api_groups = discovery_result["api_groups"]
            for group_id, apis in api_groups.items():
                for api in apis:
                    original_path = api.get("original_path", api["path"])
                    if isinstance(original_path, str) and (original_path.startswith("http://") or original_path.startswith("https://")):
                        parsed = urlparse(original_path)
                        path = parsed.path.lstrip("/")
                    else:
                        path = str(original_path).lstrip("/")

                    true_label = f"({api['method']}){path}"
                    sample_y_true.append(true_label)

                    pred_label = api.get("final_id", group_id)
                    sample_y_pred.append(pred_label)

        return sample_y_true, sample_y_pred

    def _purity_score(self, y_true_encoded, y_pred_encoded) -> float:
        contingency: Dict[int, List[int]] = {}
        for t, p in zip(y_true_encoded, y_pred_encoded):
            contingency.setdefault(p, []).append(t)

        total_correct = 0
        for _, true_labels in contingency.items():
            most_common = Counter(true_labels).most_common(1)[0][1]
            total_correct += most_common

        return total_correct / len(y_true_encoded) if len(y_true_encoded) else 0.0


# =========================
# ======= Orchestration ===
# =========================

class Pipeline:
    """
    顶层编排：保持你原 main 的输出流程与结构，
    但把读取、聚类、评估彻底分离。
    """

    def __init__(self, cfg: PipelineConfig):
        self.cfg = cfg
        self.log = setup_logger(cfg)

        self.loader = DataLoader(cfg, self.log)
        self.normalizer = UrlNormalizer(cfg, self.log)
        self.clusterer = D2SpecClusterer(cfg, self.log)
        self.evaluator = ClusteringEvaluator(self.log)

    def run(self) -> None:
        # 1) 读取数据（独立）
        df, has_ground_truth = self.loader.load()

        # 2) 按Method分组（保持原行为）
        unique_methods = [m for m in df["Method"].unique() if pd.notna(m)]
        method_groups: Dict[str, pd.DataFrame] = {}
        method_counts: Dict[str, int] = {}

        for method in unique_methods:
            method_df = df[df["Method"] == method]
            method_groups[method] = method_df
            method_counts[method] = len(method_df)

        self.log.info(f"✓ 数据分组统计:")
        for method, count in sorted(method_counts.items()):
            self.log.info(f"  {method}: {count} 条")

        # 3) 提取URL并聚类（独立）
        self.log.info("\n---------------开始提取URL并聚类---------------")

        url_dicts: Dict[str, Dict[str, List[Tuple[Any, ...]]]] = {}
        for method, method_df in method_groups.items():
            url_dicts[method] = self.normalizer.extract_key_value(method_df)

        all_results: Dict[str, Dict[int, List[Tuple[Any, ...]]]] = {}
        for method, url_dict in url_dicts.items():
            if url_dict:
                self.log.info(f"\n{method}数据: ")
                all_results[method] = self.clusterer.cluster(url_dict)
            else:
                self.log.info(f"\n{method}数据: 无有效URL数据")
                all_results[method] = {}

        # 4) 总览（保持原输出位置）
        self.log.info("\n---------------不同Method流量总览---------------")
        for method, count in sorted(method_counts.items()):
            self.log.info(f"{method}数据条数: {count}")
        self.log.info(f"总数据条数: {df.shape[0]}")

        # 5) 评估（独立）
        self.evaluator.evaluate(all_results, df, has_ground_truth)


# =========================
# ========= main ==========
# =========================

def main():
    cfg = PipelineConfig(project="Lexify")
    Pipeline(cfg).run()


if __name__ == "__main__":
    main()
