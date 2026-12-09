import logging
import os
import subprocess
import sys
import time

import numpy as np
import pandas as pd
import openpyxl
import json
import re
from collections import defaultdict, Counter
import random

from os.path import dirname
from drain3 import TemplateMiner
from drain3.template_miner_config import TemplateMinerConfig
from urllib.parse import urlparse, parse_qs
import xml.etree.ElementTree as ET
from collections import defaultdict
from sklearn.ensemble import IsolationForest
from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score, fowlkes_mallows_score
from sklearn.preprocessing import LabelEncoder

from typing import Dict, List, Tuple, Any, Optional
from urllib.parse import urlparse

def strip_host_regex(path: str) -> str:
    """
    与你原逻辑保持一致：这里什么都不做
    （如果你原项目里有实现，就用你原来的）
    """
    return path



Proj = "Lexify"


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
        self.log.info("开始评估Drain3聚类结果...")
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
                self.log.info(f"\n  未被识别的端点:")
                for endpoint in sorted(missing):
                    self.log.info(f"    - {endpoint}")

            if false_positive:
                self.log.info(f"\n  误识别的端点:")
                for endpoint in sorted(false_positive):
                    cid = [cid for cid, ep in discovered_endpoints.items() if ep == endpoint][0]
                    self.log.info(f"    - {endpoint} (样本数: {cluster_details[cid]['sample_count']})")

            if identified:
                self.log.info(f"\n  正确识别的端点:")
                for endpoint in sorted(identified):
                    cid = [cid for cid, ep in discovered_endpoints.items() if ep == endpoint][0]
                    self.log.info(f"    - {endpoint} (样本数: {cluster_details[cid]['sample_count']})")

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
            self.log.info(f"  NMI           = {nmi:.4f}")
        self.log.info("=" * 60)

    def _collect_ground_truth_endpoints(self, df, has_gt: bool) -> set:
        gt_set = set()
        if not has_gt or df is None or "ground_truth" not in df.columns:
            return gt_set

        for gt in df["ground_truth"].dropna():
            gt = str(gt).strip()
            if not gt.startswith("("):
                continue

            parts = gt.split(")", 1)
            if len(parts) != 2:
                continue

            method = (parts[0] + ")").upper()
            path = parts[1]

            if path.startswith("http"):
                path = urlparse(path).path

            gt_set.add(method + path.lstrip("/"))

        return gt_set

    def _build_discovered_endpoints(self, discovered_apis):
        discovered = {}
        details = {}

        for _, data in discovered_apis.items():
            for _, apis in data["api_groups"].items():
                if not apis:
                    continue

                by_final = defaultdict(list)
                for api in apis:
                    by_final[api["final_id"]].append(api)

                for fid, group in by_final.items():
                    m = Counter(a["method"] for a in group).most_common(1)[0][0]
                    p = Counter(a["path"] for a in group).most_common(1)[0][0]
                    p = urlparse(p).path.lstrip("/") if p.startswith("http") else p.lstrip("/")

                    discovered[fid] = f"({m}){strip_host_regex(p)}"
                    details[fid] = {
                        "method": m,
                        "path": p,
                        "sample_count": len(group),
                    }

        return discovered, details

    def _build_sample_labels(self, discovered_apis):
        y_true, y_pred = [], []

        for _, data in discovered_apis.items():
            for gid, apis in data["api_groups"].items():
                for api in apis:
                    p = api.get("original_path", api["path"])
                    if p.startswith("http"):
                        p = urlparse(p).path
                    y_true.append(f"({api['method']}){p.lstrip('/')}")
                    y_pred.append(api["final_id"])

        return y_true, y_pred

    def _purity_score(self, y_true, y_pred):
        contingency = defaultdict(list)
        for t, p in zip(y_true, y_pred):
            contingency[p].append(t)

        correct = 0
        for labels in contingency.values():
            correct += Counter(labels).most_common(1)[0][1]

        return correct / len(y_true) if len(y_true) > 0 else 0.0





def init_drain3():
    logger = logging.getLogger(__name__)
    logging.basicConfig(stream=sys.stdout, level=logging.INFO, format='%(message)s')

    config = TemplateMinerConfig()
    config.load(f"{dirname(__file__)}/api-discovery.ini")
    config.profiling_enabled = True
    template_miner = TemplateMiner(config=config)
    return template_miner


def extract_query_params(url):
    # 解析 URL，提取查询字符串部分
    parsed_url = urlparse(url)
    query_string = parsed_url.query

    # 解析查询字符串，得到参数字典
    query_params = parse_qs(query_string)

    # parse_qs 返回的字典中，每个键的值都是列表。这里我们转换为单个值，假设每个键只有一个值。
    # 如果一个键实际上有多个值，这里只会保留最后一个值。
    query_params_single_value = {k: v[-1] for k, v in query_params.items()}

    return query_params_single_value


def is_id_pattern(part, previous_part=None, previous_parts=None, learned_patterns=None):
    """判断URL路径部分是否符合ID模式（从api-discovery-clean.py复用）"""
    non_id_parts = {
        'v1', 'v2', 'v3', 'v4', 'v5', 'api',
        'users', 'admin', 'auth', 'login', 'logout', 'register',
        'products', 'orders', 'items', 'resources', 'docs', 'swagger',
        'status', 'health', 'ping', 'info', 'metrics', 'stats',
        'get', 'list', 'create', 'update', 'delete', 'edit', 'view', 'add', 'remove'
    }
    
    if part.lower() in non_id_parts:
        return False, None
    
    if re.match(r'^(api-)?v\d+$', part, re.IGNORECASE):
        return False, None
    
    # 特殊检查：用户名路径（/user/name/xxx）
    if previous_parts and len(previous_parts) >= 2:
        if previous_parts[-2:] == ['user', 'name']:
            # /user/name/ 后面的任何部分都是username
            return True, "username"
    
    if learned_patterns:
        for pattern, id_type in learned_patterns.items():
            if re.match(pattern, part):
                return True, id_type
    
    # MongoDB ObjectId格式（24位十六进制）
    if re.match(r'^[0-9a-f]{24}$', part, re.IGNORECASE):
        return True, 'object_id'
    
    # UUID格式
    if re.match(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', part):
        return True, 'uuid'
    
    # 简短UUID格式
    if re.match(r'^[a-zA-Z0-9]{16}$', part) and any(c.isalpha() for c in part) and any(c.isdigit() for c in part):
        return True, 'short_uuid'
    
    # 长十六进制ID
    if re.match(r'^[0-9a-f]{20,32}$', part, re.IGNORECASE):
        return True, 'hex_id'
    
    # 纯数字ID
    if part.isdigit():
        id_contexts = {
            'user': 'user_id', 'customer': 'customer_id', 'order': 'order_id',
            'product': 'product_id', 'item': 'item_id', 'resource': 'resource_id',
            'memo': 'memo_id', 'project': 'project_id', 'doc': 'doc_id',
            'teacher': 'teacher_id', 'student': 'student_id', 'class': 'class_id',
            'course': 'course_id', 'id': 'general_id', 'build': 'build_id'
        }
        if previous_part and previous_part.lower() in id_contexts:
            return True, id_contexts[previous_part.lower()]
        return True, 'numeric_id'
    
    return False, None


def analyze_id_patterns(url_paths):
    """分析URL路径集合以自动发现ID模式（从api-discovery-clean.py复用）"""
    all_path_parts = []
    for url_path in url_paths:
        parts = [p for p in url_path.split('/') if p]
        all_path_parts.extend(parts)
    
    potential_patterns = {}
    known_ids = {}
    
    non_id_parts = {
        'v1', 'v2', 'v3', 'v4', 'v5', 'api',
        'users', 'admin', 'auth', 'login', 'logout', 'register',
        'products', 'orders', 'items', 'resources', 'docs', 'swagger',
        'status', 'health', 'ping', 'info', 'metrics', 'stats',
        'get', 'list', 'create', 'update', 'delete', 'edit', 'view', 'add', 'remove'
    }
    
    id_patterns = [
        (r'^\d+$', 'numeric_id'),
        (r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', 'uuid'),
        (r'^[a-zA-Z]+\d+$', 'prefixed_id'),
        (r'^[a-zA-Z]+[\-_\.]\d+$', 'separated_id'),
        (r'^[A-Za-z0-9]{6,}$', 'alphanumeric_id')
    ]
    
    prefix_counter = {}
    for part in all_path_parts:
        if part.lower() in non_id_parts:
            continue
        if re.match(r'^(api-)?v\d+$', part, re.IGNORECASE):
            continue
        
        for pattern, type_name in id_patterns:
            if re.match(pattern, part):
                if type_name == 'prefixed_id':
                    prefix_match = re.match(r'^([a-zA-Z]+)', part)
                    if prefix_match:
                        prefix = prefix_match.group(1).lower()
                        if prefix not in ['v', 'api']:
                            if prefix not in prefix_counter:
                                prefix_counter[prefix] = {"count": 0, "examples": []}
                            prefix_counter[prefix]["count"] += 1
                            if len(prefix_counter[prefix]["examples"]) < 5:
                                prefix_counter[prefix]["examples"].append(part)
    
    for prefix, data in prefix_counter.items():
        if data["count"] >= 3:
            pattern = f'^{prefix}\\d+$'
            id_type = f"{prefix}_id"
            potential_patterns[pattern] = id_type
            known_ids[id_type] = {"pattern": pattern, "examples": data["examples"]}
    
    return known_ids, potential_patterns


def extract_key_value(df, log):
    """提取API关键信息，并规范化URL（将ID替换为占位符）"""
    # 首先收集所有URL路径进行分析
    all_url_paths = []
    for _, row in df.iterrows():
        url = row.get('URL', row.get('url', ''))
        if url and isinstance(url, str):
            try:
                parsed_url = urlparse(url)
                all_url_paths.append(parsed_url.path)
            except:
                continue
    
    # 分析URL路径，自动学习ID模式
    known_ids, learned_patterns = analyze_id_patterns(all_url_paths)
    if known_ids:
        log.info(f"✓ 自动学习到{len(known_ids)}种ID模式")
    
    url_dict = defaultdict(list)
    
    # 检查是否有ground_truth列
    has_ground_truth = 'ground_truth' in df.columns
    
    index = 0
    for _, row in df.iterrows():
        # 使用列名访问数据（兼容不同的列顺序）
        method = row.get('Method', row.get('method', ''))
        url = row.get('URL', row.get('url', ''))
        header = row.get('Header', row.get('header', ''))
        data = row.get('Data', row.get('data', ''))
        ground_truth = row.get('ground_truth', None) if has_ground_truth else None

        if not url or not isinstance(url, str):
            continue

        # 解析URL
        try:
            parsed_url = urlparse(url)
        except:
            continue
        
        # 过滤文档页面和其他非API路径
        path_lower = parsed_url.path.lower()
        
        # 过滤文档和静态文件扩展名
        static_extensions = [
            '.md', '.html', '.htm', '.pdf', '.txt', '.doc', '.docx',
            '.css', '.js', '.jpg', '.jpeg', '.png', '.gif', '.svg', '.ico',
            '.woff', '.woff2', '.ttf', '.eot', '.map', '.xml', '.json',
            '.zip', '.tar', '.gz', '.rar', '.7z'
        ]
        if any(path_lower.endswith(ext) for ext in static_extensions):
            continue
        
        # 过滤文档和帮助页面路径
        doc_patterns = [
            '/api-reference/', '/docs/', '/documentation/', '/help/', 
            '/swagger/', '/api-docs/', '/reference/', '/guide/',
            '/zh-cn/', '/zh-hans/', '/en-us/', '/zh/', '/en/', '/photos/', '/js/'
        ]
        if any(pattern in path_lower for pattern in doc_patterns):
            continue
        
        # 过滤包含大量URL编码的路径（通常是文档页面）
        if '%' in parsed_url.path:
            # 方法1：检查整体URL编码密度
            encoded_chars = parsed_url.path.count('%')
            total_chars = len(parsed_url.path)
            if total_chars > 0 and (encoded_chars / total_chars) > 0.15:
                continue
            
            # 方法2：检查是否包含连续的中文URL编码（%E开头的模式）
            # 中文UTF-8编码通常是 %E开头的三字节序列
            import re
            chinese_encoded_pattern = r'(%E[0-9A-Fa-f]%[0-9A-Fa-f]{2}%[0-9A-Fa-f]{2})+'
            if re.search(chinese_encoded_pattern, parsed_url.path):
                # 检查是否有3个及以上连续的中文编码字符（很可能是文档标题）
                chinese_chars = len(re.findall(r'%E[0-9A-Fa-f]%[0-9A-Fa-f]{2}%[0-9A-Fa-f]{2}', parsed_url.path))
                if chinese_chars >= 3:
                    continue
        
        # 提取查询参数
        url_parameter = extract_query_params(url)
        
        # 规范化URL：替换所有ID为占位符
        path_parts = parsed_url.path.split('/')
        normalized_path_parts = []
        non_empty_parts = [p for p in path_parts if p]
        
        for i, part in enumerate(path_parts):
            if not part:
                normalized_path_parts.append(part)
                continue
            
            previous_part = path_parts[i-1] if i > 0 else None
            current_idx = non_empty_parts.index(part) if part in non_empty_parts else -1
            previous_parts = non_empty_parts[:current_idx] if current_idx > 0 else []
            
            # 检查是否是ID模式
            is_id, id_type = is_id_pattern(part, previous_part, previous_parts, learned_patterns)
            
            if is_id:
                normalized_path_parts.append(f"{{{id_type}}}")
            else:
                normalized_path_parts.append(part)
        
        # 重建规范化路径
        normalized_path = '/'.join(normalized_path_parts)
        if not normalized_path.startswith('/'):
            normalized_path = '/' + normalized_path
        if normalized_path != '/' and normalized_path.endswith('/'):
            normalized_path = normalized_path[:-1]
        
        # 构建规范化URL（只保留路径，不保留host和query）
        normalized_url = parsed_url._replace(path=normalized_path, query='').geturl()

        flag = True
        if index >= 2442:
            flag = False
        
        # 保存原始URL（用于更准确的聚类质量评估）
        original_url = url
        url_dict[normalized_url].append((method, url_parameter, header, data, index, flag, ground_truth, original_url))
        index += 1
    
    return url_dict


def cluster(url_dict, log):
    template_miner = init_drain3()
    cluster_info = {}
    res = {}  # 初始化res为字典
    for url, traffic_list in url_dict.items():
        for traffic in traffic_list:
            result = template_miner.add_log_message(url)
            cluster_id = result["cluster_id"]
            template_mined = result["template_mined"]

            # 将 cluster_id、template_mined 和 url 存入字典中
            if cluster_id not in cluster_info:
                cluster_info[cluster_id] = (template_mined, [])
            cluster_info[cluster_id][1].append(url)

            # 存储每个cluster_id对应的流量数据
            if cluster_id not in res:
                res[cluster_id] = []  # 使用cluster_id作为键

            # 解构traffic（包含原始URL）
            method, url_parameter, header, data, index, flag, ground_truth, original_url = traffic
            res[cluster_id].append((index, flag, method, url, url_parameter, header, data, ground_truth, original_url))

    # 打印聚类摘要（不打印每条详细记录，避免输出过多）
    log.info(f"\n聚类摘要:")
    log.info(f"  总聚类数: {len(cluster_info)}")
    log.info(f"  总流量数: {sum(len(traffic_list) for traffic_list in res.values())}")
    
    # 只打印每个聚类的统计信息
    sorted_clusters = sorted(template_miner.drain.clusters, key=lambda it: it.size, reverse=True)
    log.info(f"\n各聚类详情:")
    for cluster_id, (template_mined, urls) in sorted(cluster_info.items()):
        traffic_count = len(res[cluster_id])
        unique_urls = len(set(urls))
        log.info(f"  聚类{cluster_id}: 模板={template_mined}, 流量数={traffic_count}, 唯一URL数={unique_urls}")
    
    log.info("----------------------------------------------")
    
    return res  # ✅ 返回聚类结果


def convert_clusters_to_discovered_apis(res_dict, method_name):
    """
    将Drain3聚类结果转换为与api-discovery-clean.py兼容的格式
    
    参数:
    - res_dict: Drain3聚类结果 {cluster_id: [(index, flag, method, url, url_parameter, header, data, ground_truth, daegc_label), ...]}
    - method_name: HTTP方法名称
    
    返回:
    - discovered_apis: 兼容格式的API发现结果
    """
    discovered_api_groups = defaultdict(list)
    
    for cluster_id, traffic_list in res_dict.items():
        for traffic in traffic_list:
            # 解构traffic数据（支持新旧格式）
            if len(traffic) == 10:
                index, flag, method, url, url_parameter, header, data, ground_truth, original_url, daegc_label = traffic
            elif len(traffic) == 9:
                # 兼容旧格式：可能是 (index, flag, method, url, url_parameter, header, data, ground_truth, original_url)
                # 或 (index, flag, method, url, url_parameter, header, data, ground_truth, daegc_label)
                # 尝试判断最后一个是URL还是label
                if isinstance(traffic[8], str) and ('/' in traffic[8] or traffic[8].startswith('http')):
                    index, flag, method, url, url_parameter, header, data, ground_truth, original_url = traffic
                    daegc_label = 0
                else:
                    index, flag, method, url, url_parameter, header, data, ground_truth, daegc_label = traffic
                    original_url = url  # 如果没有原始URL，使用规范化URL
            else:
                index, flag, method, url, url_parameter, header, data, ground_truth = traffic
                daegc_label = 0
                original_url = url  # 如果没有原始URL，使用规范化URL
            
            # 确保method是大写（以防万一）
            method = method.upper() if isinstance(method, str) else method
            
            # 构建final_id（与api-discovery-clean.py保持一致）
            # 使用方法hash确保不同方法有不同的final_id
            method_offset = hash(method) % 10000
            final_id = int(cluster_id) * 100000 + method_offset * 10 + int(daegc_label)
            
            # 构建API对象
            api_obj = {
                "index": index,
                "method": method,
                "path": url,  # 规范化后的路径
                "original_path": original_url,  # 原始路径（用于评估）
                "parameters": url_parameter,
                "header": header,
                "data": data,
                "flag": flag,
                "ground_truth": ground_truth,
                "final_id": final_id,
                "drain_cluster": cluster_id,
                "daegc_cluster": daegc_label,
                "method_offset": method_offset,  # 添加method_offset字段
                "similarity_score": 0.8,
                "confidence": "medium"
            }
            
            discovered_api_groups[final_id].append(api_obj)
    
    return discovered_api_groups





def get_column_name(df, possible_names):
    """
    查找列名（不区分大小写）
    
    参数:
    - df: DataFrame
    - possible_names: 可能的列名列表
    
    返回:
    - 实际的列名，如果找不到则返回 None
    """
    df_columns_lower = {col.lower(): col for col in df.columns}
    for name in possible_names:
        if name.lower() in df_columns_lower:
            return df_columns_lower[name.lower()]
    return None

def main():
    # 读取数据
    import os 
    current_dir = os.path.dirname("./")
    excel_file = os.path.join(current_dir,"Data", f"{Proj}.xlsx")

    LOG_DIR = "B4Drain3"
    LOG_FILE = f"Drain3_{Proj}.log"

    os.makedirs(LOG_DIR, exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
        handlers=[
            logging.FileHandler(os.path.join(LOG_DIR, LOG_FILE), encoding="utf-8"),
            logging.StreamHandler()  # 同时输出到控制台（可删）
        ]
    )

    log = logging.getLogger(__name__)
    
    if not os.path.exists(excel_file):
        log.error(f"文件不存在: {excel_file}")
        return
    
    log.info(f"正在读取Excel文件: {excel_file}")
    df = pd.read_excel(excel_file)
    log.info(f"成功读取 {len(df)} 行数据")
    log.info(f"列名: {df.columns.tolist()}")
    
    # 智能检测列名（兼容大小写）
    method_col = get_column_name(df, ['Method', 'method', 'METHOD'])
    url_col = get_column_name(df, ['URL', 'url', 'Url'])
    header_col = get_column_name(df, ['Header', 'header', 'HEADER', 'Headers', 'headers'])
    data_col = get_column_name(df, ['Data', 'data', 'DATA', 'Body', 'body'])
    gt_col = get_column_name(df, ['ground_truth', 'Ground_Truth', 'GROUND_TRUTH', 'GroundTruth', 'groundtruth'])
    
    # 验证必需的列
    if not method_col:
        log.info("错误: 找不到 Method 列")
        log.info(f"可用的列: {df.columns.tolist()}")
        return
    if not url_col:
        log.info("错误: 找不到 URL 列")
        log.info(f"可用的列: {df.columns.tolist()}")
        return
    
    log.info(f"✓ 检测到列: Method={method_col}, URL={url_col}, Header={header_col}, Data={data_col}")
    
    # 检查是否有ground_truth列
    has_ground_truth = gt_col is not None
    if has_ground_truth:
        log.info(f"✓ 检测到ground_truth列: {gt_col}，将用于评价指标计算")
    else:
        log.info("⚠ 未检测到ground_truth列，仅统计发现的API数量")
    
    # 标准化列名（重命名为固定的列名，便于后续处理）
    rename_dict = {}
    if method_col and method_col != 'Method':
        rename_dict[method_col] = 'Method'
    if url_col and url_col != 'URL':
        rename_dict[url_col] = 'URL'
    if header_col and header_col != 'Header':
        rename_dict[header_col] = 'Header'
    if data_col and data_col != 'Data':
        rename_dict[data_col] = 'Data'
    if gt_col and gt_col != 'ground_truth':
        rename_dict[gt_col] = 'ground_truth'
    
    if rename_dict:
        df = df.rename(columns=rename_dict)
        log.info(f"✓ 列名已标准化: {rename_dict}")
    
    # 标准化Method列的值为大写（兼容小写输入）
    df['Method'] = df['Method'].str.upper()
    
    # 打印Method列的唯一值以便调试
    unique_methods = df['Method'].unique()
    log.info(f"✓ 检测到的HTTP方法: {list(unique_methods)}")
    
    # 动态按HTTP方法分组（支持所有HTTP方法，包括WebDAV方法）
    method_groups = {}
    method_counts = {}
    for method in unique_methods:
        if pd.notna(method):  # 过滤NaN值
            method_df = df[df['Method'] == method]
            method_groups[method] = method_df
            method_counts[method] = len(method_df)
    
    # 打印数据分组统计
    log.info(f"✓ 数据分组统计:")
    for method, count in sorted(method_counts.items()):
        log.info(f"  {method}: {count} 条")
    
    # 提取每个方法的URL字典
    log.info("\n---------------开始提取URL并聚类---------------")
    url_dicts = {}
    for method, method_df in method_groups.items():
        url_dicts[method] = extract_key_value(method_df, log)
    
    # 对每个方法进行聚类
    all_results = {}
    for method, url_dict in url_dicts.items():
        if len(url_dict) > 0:  # 只处理有数据的方法
            log.info(f"\n{method}数据: ")
            all_results[method] = cluster(url_dict, log)
        else:
            log.info(f"\n{method}数据: 无有效URL数据")
            all_results[method] = {}
    
    # 打印流量总览
    log.info("\n---------------不同Method流量总览---------------")
    for method, count in sorted(method_counts.items()):
        log.info(f"{method}数据条数: {count}")
    log.info(f"总数据条数: {df.shape[0]}")
    
    evaluator = ClusteringEvaluator(log)
    evaluator.evaluate(
        all_results=all_results,
        original_df=df,
        has_ground_truth=has_ground_truth
    )



   


if __name__ == "__main__":
    main()
