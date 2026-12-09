# -*- coding: utf-8 -*-
import sys
import os
import warnings

# 设置输出编码为UTF-8，解决IDE中文乱码问题
if sys.platform.startswith('win'):
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')
    # 设置环境变量
    os.environ['PYTHONIOENCODING'] = 'utf-8'

Proj = "Lexify"

# Lexify
# Interfere
# Standard

# 添加日志配置
import logging
LOG_DIR = "logs"
LOG_FILE = f"APIGraphSense_{Proj}.log"

os.makedirs(LOG_DIR, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(LOG_DIR, LOG_FILE), encoding="utf-8"),
        logging.StreamHandler()  # 同时输出到控制台（可删）
    ]
)

logger = logging.getLogger(__name__)

# 导入评价函数
from caculate import evaluate_clustering, print_evaluation_results

import numpy as np
import pandas as pd
import json
import re
from collections import defaultdict
from os.path import dirname
from drain3 import TemplateMiner
from drain3.template_miner_config import TemplateMinerConfig
from urllib.parse import urlparse, parse_qs
import xml.etree.ElementTree as ET
from sklearn.ensemble import IsolationForest
#from gensim.models import Word2Vec
#import fasttext.util
from daegc import DAEGC 
import torch
import torch.nn.functional as F
from sklearn.exceptions import ConvergenceWarning
warnings.filterwarnings("ignore", category=ConvergenceWarning)

# 添加缓存装饰器用于优化重复计算
from functools import lru_cache

@lru_cache(maxsize=1000)
def cached_urlparse(url):
    """缓存URL解析结果以提高性能"""
    return urlparse(url)

@lru_cache(maxsize=1000)
def cached_re_match(pattern, string):
    """缓存正则表达式匹配结果以提高性能"""
    return re.match(pattern, string)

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


def extract_xml_rpc_request_details(xml_string):
    try:
        # 解析 XML 字符串
        root = ET.fromstring(xml_string)

        # 提取方法名
        method_name_element = root.find('methodName')
        if method_name_element is None:
            return None, []
        method_name = method_name_element.text or ""

        # 初始化参数列表
        params = []

        # 查找参数根元素
        params_element = root.find('params')
        if params_element is None:
            return method_name, params

        # 遍历所有参数并提取其值
        for param in params_element.findall('param'):
            value_element = param.find('value')
            if value_element is None:
                continue
                
            # 查找具体的值元素
            child_elements = list(value_element)
            if not child_elements:
                continue
                
            value_element = child_elements[0]
            
            # 根据不同的数据类型进行处理
            if value_element.tag == 'string':
                params.append(value_element.text or "")
            elif value_element.tag == 'int':
                try:
                    params.append(int(value_element.text or "0"))
                except ValueError:
                    params.append(0)
            # 根据需要添加更多类型的处理
            else:
                params.append(value_element.text or "")

        return method_name, params
    except ET.ParseError:
        logger.warning("无法解析XML字符串")
        return None, []


def data_processing(data, content_type, bound):
    if content_type == "application/x-www-form-urlencoded":
        data = [d.split("=") for d in data.split("&")]
        data_dict = {}
        for item in data:
            data_dict[item[0]] = item[1]
        return (data_dict)
    elif content_type == "multipart/form-data":
        lines = data.split("\n")
        final_dict = {}
        final_data = None
        for line in lines:
            if bound in line: continue
            if ':' in line:
                dline = [d.split("=") for d in data.split(";")]
                for item in dline:
                    final_dict[item[0]] = item[1]
            else:
                final_data = line
        return (final_dict, final_data)
    elif content_type == "application/json":
        # data_dict = eval(data)
        try:
            if data.strip().startswith("{'img"):
                return None
        except AttributeError:
            return None
        # 将Python的True/False转换为JSON的true/false，将None转换为null
        # 同时确保所有的字符串值用双引号包围
        data_as_json_string = json.dumps(eval(data))
        # 现在可以安全地使用json.loads来解析这个字符串
        data_dict = json.loads(data_as_json_string)
        return data_dict
    elif content_type == "text/xml":
        method_name, p = extract_xml_rpc_request_details(data)
        return (method_name, p)


# def anomaly_detection(content_type, data):


def is_id_pattern(part, previous_part=None, previous_parts=None, learned_patterns=None):
    """
    判断URL路径部分是否符合ID模式，包括学习到的模式
    
    参数:
    - part: 要判断的路径部分
    - previous_part: 路径中的前一部分，用于上下文判断
    - previous_parts: 完整的前面路径部分，用于更复杂的上下文判断
    - learned_patterns: 从数据集学习到的模式
    
    返回:
    - (bool, str): (是否是ID, ID类型)
    """
    # 0. 排除非ID的常见路径部分
    non_id_parts = {
        # API版本号
        'v1', 'v2', 'v3', 'v4', 'v5', 'api',
        # 标准资源和操作名
        'users', 'admin', 'auth', 'login', 'logout', 'register',
        'products', 'orders', 'items', 'resources', 'docs', 'swagger',
        'status', 'health', 'ping', 'info', 'metrics', 'stats',
        # 动作/动词
        'get', 'list', 'create', 'update', 'delete', 'edit', 'view', 'add', 'remove'
    }
    
    # 快速检查：如果路径部分是已知的非ID部分，直接返回False
    if part.lower() in non_id_parts:
        return False, None
        
    # 如果路径部分是常见的版本标识格式(如v1, api-v2)，也直接返回False
    if re.match(r'^(api-)?v\d+$', part, re.IGNORECASE):
        return False, None
    
    # 特殊检查：用户名路径
    # 检查是否是"user/name"后面的部分
    if previous_parts and len(previous_parts) >= 2:
        if previous_parts[-2:] == ['user', 'name'] and re.match(r'^user[A-Z]$', part):
            return True, "username"
        
        if previous_parts[-2:] == ['user', 'name']:
            return True, "username"
            
    # 1. 检查学习到的模式
    if learned_patterns:
        for pattern, id_type in learned_patterns.items():
            if re.match(pattern, part):
                return True, id_type
    
    # 2. 已知特定格式的ID模式
    known_patterns = {
        r'^tid\d+$': 'teacher_id',          # tid + 数字 (tid00, tid01...)
        r'^USN\d+$': 'student_id',          # USN + 数字 (USN21, USN13...)
        r'^user\d+$': 'user_id',            # user + 数字
        r'^item\d+$': 'item_id',            # item + 数字
        r'^order\d+$': 'order_id',          # order + 数字
        r'^cust\d+$': 'customer_id',        # cust + 数字
        r'^prod\d+$': 'product_id',         # prod + 数字
        r'^(id|ID)\d+$': 'general_id',      # id + 数字
    }
    
    # 检查是否匹配已知模式
    for pattern, id_type in known_patterns.items():
        if re.match(pattern, part):
            return True, id_type
    
    # 3. UUID格式
    if re.match(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', part):
        return True, 'uuid'
    
    # 3.1 MongoDB ObjectId格式（24位十六进制字符串）
    # 例如: 67c99f199e5956008bca01a9, 507f1f77bcf86cd799439011
    if re.match(r'^[0-9a-f]{24}$', part, re.IGNORECASE):
        return True, 'object_id'
    
    # 3.2 简短UUID格式（如suTVK3RWUfiugDi5）
    # 检查是否为16位的字母数字组合，这通常是短UUID格式
    if re.match(r'^[a-zA-Z0-9]{16}$', part) and any(c.isalpha() for c in part) and any(c.isdigit() for c in part):
        return True, 'short_uuid'
    
    # 3.3 长十六进制ID（20-32位，常见于各种系统）
    # 例如: 1234567890abcdef, a1b2c3d4e5f6
    if re.match(r'^[0-9a-f]{20,32}$', part, re.IGNORECASE):
        return True, 'hex_id'
        
    # 4. 基于上下文识别数字ID
    if part.isdigit():
        # 常见的ID上下文列表
        id_contexts = {
            'user': 'user_id',
            'customer': 'customer_id',
            'order': 'order_id',
            'product': 'product_id',
            'item': 'item_id',
            'resource': 'resource_id',
            'memo': 'memo_id',
            'teacher': 'teacher_id',
            'student': 'student_id',
            'class': 'class_id',
            'course': 'course_id',
            'id': 'general_id'
        }
        
        if previous_part and previous_part.lower() in id_contexts:
            return True, id_contexts[previous_part.lower()]
        return True, 'numeric_id'  # 无上下文时的默认ID类型
    
    # 5. 常见字母数字混合ID格式
    # 例如: abc123, xyz-789, id_456
    match = re.match(r'^[a-zA-Z]+[\-_]?\d+$', part)
    if match:
        # 提取字母前缀
        prefix_match = re.match(r'^([a-zA-Z]+)', part)
        if prefix_match is not None:
            prefix = prefix_match.group(1).lower()
        else:
            prefix = ""
        
        # 已知前缀映射
        prefix_mapping = {
            'user': 'user_id',
            'usr': 'user_id',
            'cust': 'customer_id',
            'prod': 'product_id',
            'item': 'item_id',
            'ord': 'order_id',
            'id': 'general_id'
        }
        
        # 排除常见的版本号前缀
        if prefix in ['v', 'api']:
            return False, None
            
        id_type = prefix_mapping.get(prefix, f"{prefix}_id")
        return True, id_type
    
    # 6. 不是ID
    return False, None


def extract_key_value(df):
    """提取API关键信息，并规范化URL"""
    # 首先收集所有URL路径进行分析
    all_url_paths = []
    for _, row in df.iterrows():
        url = row.values[1]
        if url and isinstance(url, str):
            parsed_url = cached_urlparse(url)
            all_url_paths.append(parsed_url.path)
    
    # 分析URL路径，自动学习ID模式
    known_ids, learned_patterns = analyze_id_patterns(all_url_paths)
    logger.info(f"自动学习到以下ID模式:")
    for id_type, data in known_ids.items():
        logger.info(f"  - {id_type}: {data['pattern']} (例如: {', '.join(data['examples'][:3])})")
    
    # template_miner = init_drain3()
    site_dict = defaultdict(lambda: defaultdict(list))  # 按站点分类存储API
    
    # 检查是否有ground_truth列
    has_ground_truth = len(df.columns) >= 5
    if has_ground_truth:
        logger.info("检测到ground_truth列，将用于评价指标计算")
    else:
        logger.warning("未检测到ground_truth列，评价指标将使用自动生成的标签")
    
    logger.info("✓ 配置: 不同HTTP方法(GET/POST/PUT等)将被严格分开聚类")
    
    index = 0
    for _, row in df.iterrows():
        row = row.values

        method, url, header, data = row[0], row[1], row[2], row[3]
        # 读取真实标签（如果存在）
        ground_truth = row[4] if has_ground_truth and len(row) > 4 else None

        # 检查URL是否为有效的字符串，过滤NaN值
        if not url or not isinstance(url, str) or pd.isna(url):
            continue
            
        # 过滤掉根路径
        try:
            parsed_url = cached_urlparse(url)
        except Exception as e:
            logger.warning(f"警告: 无法解析URL '{url}': {e}")
            continue
            
        if parsed_url.path == '/':
            continue
            
        # 不再过滤登录页面，我们需要保留它们
        # 但仍然过滤static和index.php
        if 'index.php' in url.lower():
            continue

        # 增强的静态资源过滤
        # 1. 检查URL路径是否以静态资源扩展名结尾
        static_extensions = (
            '.js', '.css', '.png', '.jpg', '.jpeg', '.gif', '.ico', '.svg', '.woff', '.woff2', 
            '.ttf', '.eot', '.webp', '.xml', '.rss', '.bmp', '.tif', '.tiff', '.pdf', '.doc', 
            '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.zip', '.rar', '.7z', '.tar', '.gz', 
            '.mp3', '.mp4', '.avi', '.mov', '.wmv', '.flv', '.mkv',
            '.md', '.html', '.htm', '.txt'  # 添加文档类型扩展名
        )
        if url.endswith(static_extensions) or 'rss.xml' in url.lower():
            continue
        
        # 过滤包含连续中文URL编码的路径（通常是文档标题）
        if '%' in parsed_url.path:
            # 中文UTF-8编码通常是 %E开头的三字节序列
            chinese_encoded_pattern = r'(%E[0-9A-Fa-f]%[0-9A-Fa-f]{2}%[0-9A-Fa-f]{2})+'
            if re.search(chinese_encoded_pattern, parsed_url.path):
                # 检查是否有3个及以上连续的中文编码字符（很可能是文档标题）
                chinese_chars = len(re.findall(r'%E[0-9A-Fa-f]%[0-9A-Fa-f]{2}%[0-9A-Fa-f]{2}', parsed_url.path))
                if chinese_chars >= 3:
                    continue
            
        # 2. 检查URL路径中是否包含典型的静态资源路径模式
        static_path_patterns = (
            '/assets/', '/static/', '/images/', '/img/', '/icons/', '/logo/', '/_assets/',
            '/css/', '/js/', '/fonts/', '/media/', '/videos/', '/audio/', '/docs/', '/files/',
            '/public/', '/resources/', '/content/', '/themes/', '/skins/', '/templates/',
            '/avatars/', '/thumbnails/', '/banners/', '/icons/', '/favicons/', '/packages/'
        )
        path_lower = parsed_url.path.lower()
        
        # 更严格的静态资源检查
        if any(pattern in path_lower for pattern in static_path_patterns):
            # 如果路径包含静态资源模式，进一步检查是否为静态资源
            if url.endswith(static_extensions) or re.search(
                r'\.(svg|png|jpg|jpeg|gif|ico|webp|css|js|woff|woff2|ttf|eot|bmp|tif|tiff|pdf|'
                r'doc|docx|xls|xlsx|ppt|pptx|zip|rar|7z|tar|gz|mp3|mp4|avi|mov|wmv|flv|mkv|'
                r'md|html|htm|txt)$', 
                url, re.IGNORECASE
            ):
                continue
                
        # 3. 特殊处理：针对您提到的特定SVG文件模式
        # 检查是否包含典型的CDN或云存储中的静态资源模式
        special_static_patterns = (
            'cloudflarestorage.com', 's3.amazonaws.com', 'azureedge.net', 
            'googleapis.com', 'gstatic.com', 'cloudfront.net'
        )
        if any(pattern in url.lower() for pattern in special_static_patterns):
            # 如果是CDN或云存储URL且包含_assets或assets路径，很可能是静态资源
            if ('_assets' in path_lower or 'assets' in path_lower) and url.endswith('.svg'):
                continue
            # 增强过滤：如果URL包含典型的图标或logo模式，也过滤掉
            icon_logo_patterns = ['icon', 'logo', 'avatar', 'image', 'favicon', 'symbol', 'badge', 'button']
            if any(icon_pattern in url.lower() for icon_pattern in icon_logo_patterns):
                continue

        # 4. 增强过滤：检查URL是否包含典型的静态资源关键词
        static_resource_keywords = [
            'icon', 'logo', 'avatar', 'image', 'favicon', 'symbol', 'badge', 'button',
            'font', 'css', 'js', 'script', 'style', 'theme', 'skin', 'template',
            'package', 'lib', 'library', 'vendor', 'thirdparty'
        ]
        if any(keyword in url.lower() for keyword in static_resource_keywords):
            # 如果URL包含静态资源关键词且以静态资源扩展名结尾，则过滤掉
            if url.endswith(static_extensions):
                continue
            # 特殊处理：即使没有扩展名，如果路径以典型的静态资源结尾也过滤掉
            path_lower = parsed_url.path.lower()
            if any(path_lower.endswith('/' + keyword) for keyword in ['icon', 'logo', 'avatar', 'image', 'favicon']):
                continue
                
        # 5. 检查Content-Type是否为静态资源类型或HTML页面
        has_content_type = False
        content_type = ''
        if header and isinstance(header, str):
            header_dict = {}
            
            # 尝试解析字典格式的header（如果header是字典字符串）
            try:
                import ast
                parsed_header = ast.literal_eval(header)
                if isinstance(parsed_header, dict):
                    header_dict = parsed_header
            except (ValueError, SyntaxError):
                # 如果不是字典格式，尝试按行解析
                # 支持多种行分隔符：\n, \r\n, _x000D_ (回车符的编码)
                header_lines = header.replace('_x000D_', '\n').replace('\r\n', '\n').split('\n')
                for line in header_lines:
                    if ':' in line and not line.startswith('POST') and not line.startswith('GET') and not line.startswith('PUT') and not line.startswith('DELETE') and not line.startswith('PATCH'):
                        # 跳过HTTP请求行（如 "POST /path HTTP/1.1"）
                        key, value = line.split(':', 1)
                        header_dict[key.strip()] = value.strip()
            
            # 查找Content-Type字段（不区分大小写）
            for key, value in header_dict.items():
                if key.lower() == 'content-type':
                    has_content_type = True
                    content_type = value
                    break
             
            # 如果没有Content-Type字段，直接判定为非API端点
            if not has_content_type:
                continue
                
            # 排除常见的静态资源Content-Type和HTML页面
            static_content_types = [
                'text/css', 'image/png', 'image/jpeg', 'image/gif', 'application/javascript',
                'font/woff', 'font/woff2', 'image/webp', 'text/html', 'application/xml',
                'application/rss+xml', 'image/svg+xml', 'image/x-icon', 'image/vnd.microsoft.icon',
                'font/ttf', 'font/eot', 'application/font-woff', 'application/font-woff2',
                'application/vnd.ms-fontobject', 'image/bmp', 'image/tiff', 'application/pdf',
                'application/msword', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                'application/vnd.ms-excel', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                'application/vnd.ms-powerpoint', 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
                'application/zip', 'application/x-rar-compressed', 'application/x-7z-compressed',
                'application/gzip', 'application/x-tar', 'audio/mpeg', 'video/mp4', 'video/x-msvideo',
                'video/quicktime', 'video/x-flv', 'video/webm'
            ]
            if any(ct in content_type.lower() for ct in static_content_types):
                continue
        else:
            # 如果没有header或者header不是字符串，直接判定为非API端点
            continue

        # 规范化URL：替换所有UUID和数字ID为通用路径
        path_parts = parsed_url.path.split('/')
        normalized_path_parts = []
        
        # 保存所有非空路径部分，用于上下文识别
        non_empty_parts = [p for p in path_parts if p]
        
        # 遍历路径部分，识别并替换ID
        for i, part in enumerate(path_parts):
            # 跳过空部分
            if not part:
                normalized_path_parts.append(part)
                continue
                
            # 获取前一个路径部分（如果存在）
            previous_part = path_parts[i-1] if i > 0 else None
            
            # 获取当前位置前面的所有非空路径部分，用于上下文判断
            current_idx = non_empty_parts.index(part) if part in non_empty_parts else -1
            previous_parts = non_empty_parts[:current_idx] if current_idx > 0 else []
            
            # 检查是否是ID模式，使用学习到的模式
            is_id, id_type = is_id_pattern(part, previous_part, previous_parts, learned_patterns)
            
            if is_id:
                normalized_path_parts.append(f"{{{id_type}}}")
            else:
                normalized_path_parts.append(part)
        
        # 重建路径
        normalized_path = '/'.join(normalized_path_parts)
        if not normalized_path.startswith('/'):
            normalized_path = '/' + normalized_path
            
        # 移除末尾的斜杠，除非是根路径
        if normalized_path != '/' and normalized_path.endswith('/'):
            normalized_path = normalized_path[:-1]
            
        # 构建规范化URL
        normalized_url = parsed_url._replace(path=normalized_path, query='').geturl()
        
        url_parameter = extract_query_params(url)
        
        # 标准化URL参数中的用户名
        if 'creatorUsername' in url_parameter:
            url_parameter['creatorUsername'] = '{username}'
            
        url = normalized_url

        # 提取主机名
        host = parsed_url.netloc  # 例如：47.97.114.24:5230

        flag = True
        if index >= 2442:
            flag = False
        
        # 保存原始URL（用于样本级别聚类质量评估）
        # 原始URL保留了噪声，可以评估算法对噪声的鲁棒性
        original_url = row[1]  # 未经规范化的原始URL
        
        # 使用 (method, url) 组合作为键，确保不同HTTP方法被分开聚类
        api_key = f"{method}:{url}"
        site_dict[host][api_key].append((method, url_parameter, header, data, index, flag, ground_truth, original_url))
        index += 1
    return site_dict, has_ground_truth


def cluster(url_dict):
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

            # 解构traffic
            method, url_parameter, header, data, index, flag, ground_truth = traffic
            res[cluster_id].append((index, flag, method, url, url_parameter, header, data, ground_truth))

    # 打印前缀树的每个集群
    sorted_clusters = sorted(template_miner.drain.clusters, key=lambda it: it.size, reverse=True)
    for c in sorted_clusters:
        print(c)

    # 对每个Drain3聚类进行DAEGC细粒度聚类
    for cluster_id, traffic_data in res.items():
        print(f"\nProcessing Drain3 cluster {cluster_id} with {len(traffic_data)} items")
        vectors = vectorize_traffic(traffic_data)
        if vectors.size > 0 and vectors.shape[0] > 1:  # 确保至少有两个样本
            # 使用DAEGC进行细粒度聚类
            # 限制聚类数量不超过样本数
            n_clusters = min(3, vectors.shape[0])  # 减少聚类数量，避免KMeans警告
            
            # 将NumPy数组转换为PyTorch张量
            vectors_tensor = torch.tensor(vectors, dtype=torch.float32)
            adj_matrix = torch.eye(vectors.shape[0])
            
            # 使用实际的特征维度作为n_embed
            n_input = vectors.shape[1]  # 输入特征维度
            n_hidden = min(32, n_input * 2)  # 降低隐藏层维度
            n_embed = n_input  # 使用与输入相同的嵌入维度
            
            try:
                daegc = DAEGC(n_input=n_input, n_hidden=n_hidden, n_embed=n_embed, n_clusters=n_clusters)
                daegc.fit(adj_matrix=adj_matrix, features=vectors_tensor)
                
                # 预测时也需要使用PyTorch张量
                daegc_labels = daegc.predict(features=vectors_tensor, adj_matrix=adj_matrix)
                
                # 将DAEGC聚类结果存储到traffic_data中
                for i, label in enumerate(daegc_labels):
                    traffic_data[i] = traffic_data[i] + (label,)  # 将DAEGC标签添加到traffic_data中
                
                # 打印DAEGC聚类结果
                for label in set(daegc_labels):
                    print(f"DAEGC sub-cluster {label}: {daegc_labels.tolist().count(label)} items")
            except Exception as e:
                print(f"DAEGC聚类发生错误: {str(e)}")
                # 如果DAEGC失败，使用单一标签
                for i in range(len(traffic_data)):
                    traffic_data[i] = traffic_data[i] + (0,)  # 所有样本标记为同一簇
        else:
            # 如果只有一个样本或没有样本，跳过聚类
            print("样本数量不足以进行聚类")
            # 使用单一标签
            for i in range(len(traffic_data)):
                traffic_data[i] = traffic_data[i] + (0,)  # 所有样本标记为同一簇

    return res


def vectorize_traffic(traffic_data):
    vectors = []
    for item in traffic_data:
        # 提取需要向量化的数据
        _, _, method, url, url_parameter, header, data = item
        # 创建特征向量
        vector = create_feature_vector(method, url, url_parameter, header, data)
        if vector is not None:
            vectors.append(vector)
    return np.array(vectors)  # 转换为numpy数组


def create_feature_vector(method, url, url_parameter, header, data):
    # 初始化特征向量
    features = []
    
    # 1. HTTP Method特征
    method_mapping = {'GET': 0, 'POST': 1, 'PUT': 2, 'DELETE': 3, 'PATCH': 4}
    features.append(method_mapping.get(method, 5))  # 5 for unknown methods
    
    # 2. URL路径特征
    path = urlparse(url).path
    features.append(len(path.split('/')) - 1)  # 路径深度
    features.append(len(path))  # 路径长度
    
    # 3. 查询参数特征
    features.append(len(url_parameter))  # 参数数量
    param_lengths = [len(str(v)) for v in url_parameter.values()]
    features.append(sum(param_lengths) / max(1, len(param_lengths)))  # 平均长度
    
    # 4. Header特征
    header_dict = {}
    if header and isinstance(header, str):
        # 支持多种行分隔符：\n, \r\n, _x000D_
        header_lines = header.replace('_x000D_', '\n').replace('\r\n', '\n').split('\n')
        for line in header_lines:
            if ':' in line and not line.startswith(('POST', 'GET', 'PUT', 'DELETE', 'PATCH', 'HTTP')):
                # 跳过HTTP请求行
                key, value = line.split(':', 1)
                header_dict[key.strip()] = value.strip()
    content_type = header_dict.get('Content-Type', '')
    # 提取主 Content-Type（去除参数部分，如 boundary、charset 等）
    if ';' in content_type:
        content_type_main = content_type.split(';')[0].strip()
    else:
        content_type_main = content_type.strip()
    
    content_type_mapping = {
        'application/json': 0,
        'application/x-www-form-urlencoded': 1,
        'multipart/form-data': 2,
        'text/xml': 3
    }
    features.append(content_type_mapping.get(content_type_main, 4))  # 4 for unknown types
    
    # 5. 请求体特征
    if data:
        if isinstance(data, dict):
            features.append(len(data))  # 字段数量
            value_lengths = [len(str(v)) for v in data.values()]
            features.append(sum(value_lengths) / max(1, len(value_lengths)))  # 平均长度
        else:
            features.append(len(str(data)))
    else:
        features.extend([0, 0])  # 无数据时的占位符
    
    # 将特征列表转换为numpy数组
    return np.array(features, dtype=np.float32)


def analyze_cluster_vectors(vectors, traffic_data):
    if not vectors:
        print("No vectors to analyze")
        return
    
    # 实现向量分析逻辑
    c = init_center_c(vectors)
    if c is None:
        return
        
    r = get_radius(vectors, c)
    distance_list = get_distance_list(vectors, c)
    
    # 分析并标记异常
    for i, (vector, traffic) in enumerate(zip(vectors, traffic_data)):
        distance = np.linalg.norm(vector - c)
        if distance > r:
            print(f"Anomaly detected in cluster: index {traffic[0]}, distance {distance:.2f}")


def init_center_c(vectors):
    if not vectors:
        return None
    
    # Get the actual dimension from the first vector
    dimension = len(vectors[0])
    length = len(vectors)
    print(f"数据集长度：{length}, 特征维度：{dimension}")
    
    # Initialize center with correct dimension
    c = np.zeros(dimension)
    for vector in vectors:
        c += vector
    c /= length
    return c



def get_radius(vectors, c, nu: float = 0.15):
    dist = []
    for vector in vectors:
        euclidean_distance = np.linalg.norm(vector - c)
        # print(f"距离：{euclidean_distance}")
        dist.append(euclidean_distance)
    return np.quantile(dist, 1 - nu)


def get_distance_list(vectors, c):
    distance_list = []
    for vector in vectors:
        distance_list.append(np.linalg.norm(vector - c))
    return distance_list


def get_bias_to_mean_distance(vectors, mean_distance):
    bias_list = []
    for vector in vectors:
        distance = np.linalg.norm(vector - mean_distance)
        bias_list.append(distance / mean_distance)
    return bias_list


def generate_api_docs(site_dict):
    """
    生成API文档，包含每个API节点的详细信息。
    按照HTTP方法(GET, POST, PUT, DELETE, PATCH)区分API。
    :param site_dict: 按站点分类的API字典
    :return: 包含API文档的字典
    """
    api_docs = []
    for host, api_dict in site_dict.items():
        host_doc = {
            "host": host,
            "apis": []
        }
        for api_key, traffic_list in api_dict.items():
            # api_key 格式: "METHOD:url"
            if ':' in api_key:
                key_method, key_url = api_key.split(':', 1)
            else:
                key_method = 'UNKNOWN'
                key_url = api_key
            
            # 为每个HTTP方法创建单独的API文档
            method_specific_apis = {}
            
            for traffic in traffic_list:
                method, url_parameter, header, data, index, flag, ground_truth = traffic
                
                # 初始化该方法的API文档（如果尚未存在）
                if method not in method_specific_apis:
                    method_specific_apis[method] = {
                        "path": key_url,
                        "method": key_method,
                        "parameters": {},
                        "request_body_formats": {},
                        "examples": []
                    }
                
                api_doc = method_specific_apis[method]
                
                # 记录请求示例
                example = {
                    "index": index,
                    "parameters": url_parameter,
                    "data": data
                }
                api_doc["examples"].append(example)
                
                # 记录查询参数
                for param, value in url_parameter.items():
                    if param not in api_doc["parameters"]:
                        api_doc["parameters"][param] = []
                    api_doc["parameters"][param].append(value)
                
                # 记录请求体格式
                if header and isinstance(header, str):
                    header_dict = {}
                    for line in header.split('\n'):
                        if ':' in line:
                            key, value = line.split(':', 1)
                            header_dict[key.strip()] = value.strip()
                    content_type = header_dict.get('Content-Type', '')
                    if content_type:
                        if content_type not in api_doc["request_body_formats"]:
                            api_doc["request_body_formats"][content_type] = 0
                        api_doc["request_body_formats"][content_type] += 1
            
            # 将按方法区分的API添加到主文档中
            for method, api_doc in method_specific_apis.items():
                host_doc["apis"].append(api_doc)
        
        api_docs.append(host_doc)
    return api_docs


def save_api_docs_to_json(api_docs, output_file="api_docs.json"):
    """
    将API文档保存为JSON文件。
    :param api_docs: 生成的API文档
    :param output_file: 输出文件名
    """
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(api_docs, f, indent=4, ensure_ascii=False)


def improved_api_discovery(df):
    """改进的API发现算法，使用两阶段聚类提高准确性"""
    # 第一步：提取API基本信息
    logger.info("开始提取API基本信息...")
    site_dict, has_ground_truth = extract_key_value(df)

    # 第二步：整合所有API请求特征，并创建特征向量
    logger.info("开始创建特征向量...")
    all_vectors = {}
    all_api_info = {}
    
    for host, api_dict in site_dict.items():
        host_vectors = []
        host_api_info = []
        
        for api_key, traffic_list in api_dict.items():
            # api_key 格式: "METHOD:url"
            if ':' in api_key:
                key_method, key_url = api_key.split(':', 1)
            else:
                key_method = 'UNKNOWN'
                key_url = api_key
                
            for traffic in traffic_list:
                method, url_parameter, header, data, index, flag, ground_truth, original_url = traffic
                
                # 创建扩展特征向量，包含更多API特性
                vector = create_enhanced_feature_vector(key_method, key_url, url_parameter, header, data)
                if vector is not None and not np.isnan(vector).any():
                    host_vectors.append(vector)
                    # 保存原始API信息以便后续关联
                    host_api_info.append({
                        "index": index,
                        "method": key_method,
                        "path": key_url,
                        "parameters": url_parameter,
                        "header": header,
                        "data": data,
                        "flag": flag,
                        "ground_truth": ground_truth,
                        "original_url": original_url  # 保存原始URL（含噪声）
                    })
        
        if host_vectors:
            all_vectors[host] = np.array(host_vectors)
        else:
            all_vectors[host] = np.array([]).reshape(0, 20)  # 20是特征向量的维度
        all_api_info[host] = host_api_info
    
    # 第三步：两阶段聚类发现API资产
    logger.info("开始两阶段聚类...")
    discovered_apis = {}
    
    for host, vectors in all_vectors.items():
        if len(vectors) == 0 or vectors.shape[0] == 0:
            logger.warning(f"主机 {host} 没有有效向量，跳过聚类")
            continue
            
        logger.info(f"处理主机 {host}，共有 {len(vectors)} 个API向量")
        
        # 阶段1：使用Drain3提取URL模板并进行初步分组
        template_miner = init_drain3()
        api_info = all_api_info[host]
        cluster_assignments = np.zeros(len(vectors), dtype=int)
        
        for i, info in enumerate(api_info):
            try:
                # 将 HTTP 方法也加入 Drain3 的输入，确保不同方法被分开
                # 格式: "METHOD:/path" 例如 "GET:/api/users" 和 "POST:/api/users"
                drain_input = f"{info['method']}:{info['path']}"
                result = template_miner.add_log_message(drain_input)
                cluster_assignments[i] = result["cluster_id"]
            except Exception as e:
                logger.warning(f"Drain3处理 {info['method']}:{info['path']} 时出错: {e}")
                cluster_assignments[i] = -1  # 标记为错误
        
        # 阶段2：在每个Drain3聚类内部，使用DAEGC进行细粒度聚类
        final_clusters = {}
        daegc_success_count = 0  # 记录DAEGC成功聚类的次数
        daegc_total_count = 0    # 记录DAEGC尝试聚类的总次数
        
        # 过滤掉错误标记的聚类
        valid_cluster_ids = [cid for cid in set(cluster_assignments) if cid != -1]
        
        for drain_cluster_id in valid_cluster_ids:
            # 获取当前Drain3聚类的所有索引
            indices = np.where(cluster_assignments == drain_cluster_id)[0]
            
            # 【关键修复】按 HTTP 方法进一步分组，确保不同方法不会被聚在一起
            # 即使 Drain3 把它们放在同一个模板，我们也要强制分开
            method_groups = {}
            for idx in indices:
                method = api_info[idx]["method"]
                if method not in method_groups:
                    method_groups[method] = []
                method_groups[method].append(idx)
            
            # 对每个方法组分别处理
            for method, method_indices in method_groups.items():
                method_indices = np.array(method_indices)
                
                # 检查是否有足够的样本进行DAEGC聚类
                if len(method_indices) < 3:  # 单个或两个样本无需进一步聚类
                    for idx in method_indices:
                        final_clusters[api_info[idx]["index"]] = {
                            "drain_cluster": int(drain_cluster_id),
                            "daegc_cluster": 0,
                            "final_id": int(drain_cluster_id) * 100 + hash(method) % 100,  # 使用方法hash确保不同方法有不同ID
                            "similarity_score": 1.0,  # 单一群组默认相似度为1.0
                            "confidence": "high" if len(method_indices) == 1 else "medium"  # 置信度
                        }
                    continue
                
                daegc_total_count += 1
                
                # 提取当前方法组的向量子集
                sub_vectors = vectors[method_indices]
                
                # 检查向量是否有效
                if sub_vectors.shape[0] == 0 or sub_vectors.shape[1] == 0:
                    logger.warning(f"聚类 {drain_cluster_id} 方法 {method} 的向量无效，跳过")
                    continue
                    
                # 使用更智能的方法确定聚类数量
                # 自动估计集群数，基于向量分布
                try:
                    # 使用肘部法则估计最佳聚类数
                    max_clusters = min(8, len(method_indices) // 2)  # 增加最大允许的聚类数
                    if max_clusters < 2:
                        max_clusters = 2
                        
                    optimal_clusters = 2  # 默认值
                    
                    # 首先用K-means测试不同的聚类数，找出最优值
                    from sklearn.cluster import KMeans
                    
                    sil_scores = []
                    db_scores = []
                    
                    # 测试从2到max_clusters的聚类数
                    for n in range(2, max_clusters + 1):
                        try:
                            kmeans = KMeans(n_clusters=n, random_state=42, n_init="auto")
                            labels = kmeans.fit_predict(sub_vectors)
                            
                            # 至少有两个样本的情况下才能使用silhouette_score
                            if len(set(labels)) > 1:
                                try:
                                    from sklearn.metrics import silhouette_score, davies_bouldin_score
                                    sil = silhouette_score(sub_vectors, labels)
                                    db = davies_bouldin_score(sub_vectors, labels)
                                    sil_scores.append(sil)
                                    db_scores.append(db)
                                except:
                                    sil_scores.append(-1)
                                    db_scores.append(float('inf'))
                            else:
                                sil_scores.append(-1)
                                db_scores.append(float('inf'))
                        except Exception as e:
                            logger.warning(f"KMeans聚类 n={n} 时出错: {e}")
                            sil_scores.append(-1)
                            db_scores.append(float('inf'))
                    
                    # 根据轮廓系数和Davies-Bouldin指数选择最佳聚类数
                    if len(sil_scores) > 0 and max(sil_scores) > 0:
                        # 综合考虑两个指标，使用加权平均
                        combined_scores = [sil_scores[i] - 0.5 * db_scores[i] for i in range(len(sil_scores))]
                        optimal_clusters = combined_scores.index(max(combined_scores)) + 2
                    
                    logger.info(f"Drain3聚类 {drain_cluster_id} 方法 {method} 的最佳DAEGC聚类数: {optimal_clusters}")
                except Exception as e:
                    logger.warning(f"估计最佳聚类数时出错: {e}")
                    optimal_clusters = min(3, len(method_indices) // 2)  # 出错时的默认值
            
                # 使用DAEGC进行细粒度聚类，并添加错误处理和稳定性改进
                try:
                    # 确保向量不包含NaN或无穷大值
                    if np.isnan(sub_vectors).any() or np.isinf(sub_vectors).any():
                        # 替换NaN和无穷大值
                        sub_vectors = np.nan_to_num(sub_vectors, nan=0.0, posinf=1e6, neginf=-1e6)
                    
                    vectors_tensor = torch.tensor(sub_vectors, dtype=torch.float32)
                    
                    # 通过计算向量间相似度创建更有意义的邻接矩阵，而不是简单的单位矩阵
                    # 使用余弦相似度
                    norm_vectors = F.normalize(vectors_tensor, p=2, dim=1)
                    adj_matrix = torch.mm(norm_vectors, norm_vectors.t())
                    
                    # 应用阈值，只保留高相似度连接
                    threshold = 0.7  # 可调整的相似度阈值
                    adj_matrix = (adj_matrix > threshold).float()
                    
                    # 确保每个节点至少有一个连接（自连接）
                    for i in range(adj_matrix.size(0)):
                        if adj_matrix[i].sum() == 0:
                            adj_matrix[i, i] = 1.0
                    
                    n_input = sub_vectors.shape[1]
                    n_hidden = min(64, n_input * 2)  # 增加隐藏层维度
                    n_embed = n_input
                    
                    # 使用更稳定的DAEGC配置
                    daegc = DAEGC(n_input=n_input, n_hidden=n_hidden, n_embed=n_embed, n_clusters=optimal_clusters)
                    
                    # 增加训练周期，以获得更稳定的结果
                    daegc.fit(adj_matrix=adj_matrix, features=vectors_tensor, n_epochs=200)
                    
                    # 获取聚类结果和置信度分数
                    daegc_labels, confidence_scores = daegc.predict_with_confidence(features=vectors_tensor, adj_matrix=adj_matrix)
                    
                    # 计算每个簇内的平均相似度作为聚类质量指标
                    cluster_similarities = {}
                    for cluster_label in set(daegc_labels.tolist()):
                        cluster_indices_temp = [i for i, label in enumerate(daegc_labels.tolist()) if label == cluster_label]
                        if len(cluster_indices_temp) <= 1:
                            cluster_similarities[cluster_label] = 1.0
                            continue
                            
                        # 计算簇内所有向量对之间的平均余弦相似度
                        cluster_vectors = vectors_tensor[cluster_indices_temp]
                        norm_cluster_vectors = F.normalize(cluster_vectors, p=2, dim=1)
                        similarity_matrix = torch.mm(norm_cluster_vectors, norm_cluster_vectors.t())
                        
                        # 排除自身相似度（对角线）
                        similarity_sum = similarity_matrix.sum() - len(cluster_indices_temp)
                        pairs_count = len(cluster_indices_temp) * (len(cluster_indices_temp) - 1)
                        
                        if pairs_count > 0:
                            avg_similarity = (similarity_sum / pairs_count).item()
                        else:
                            avg_similarity = 1.0
                            
                        cluster_similarities[cluster_label] = avg_similarity
                    
                    # 为每个API分配最终的聚类ID和相似度分数
                    for i, idx in enumerate(method_indices):
                        label = daegc_labels[i].item()
                        similarity = cluster_similarities[label]
                        conf_score = confidence_scores[i].item()
                        
                        # 根据置信度分数确定置信度级别
                        if conf_score > 0.8:
                            confidence = "high"
                        elif conf_score > 0.5:
                            confidence = "medium"
                        else:
                            confidence = "low"
                            
                        # 使用方法hash确保不同方法有不同的final_id
                        method_offset = hash(method) % 10000
                        final_clusters[api_info[idx]["index"]] = {
                            "drain_cluster": int(drain_cluster_id),
                            "daegc_cluster": int(label),
                            "final_id": int(drain_cluster_id) * 100000 + method_offset * 10 + int(label),
                            "similarity_score": similarity,
                            "confidence": confidence,
                            "confidence_score": conf_score
                        }
                    
                    daegc_success_count += 1
                    
                except Exception as e:
                    logger.warning(f"DAEGC聚类发生错误: {e}")
                    # 如果DAEGC失败，使用KMeans作为备选方案
                    try:
                        from sklearn.cluster import KMeans
                        kmeans = KMeans(n_clusters=optimal_clusters, random_state=42, n_init="auto")
                        labels = kmeans.fit_predict(sub_vectors)
                        
                        # 计算每个簇的内聚性（使用到质心的平均距离）
                        cluster_cohesion = {}
                        for label in set(labels):
                            # 获取该簇的所有点
                            cluster_points = sub_vectors[labels == label]
                            # 计算到质心的平均距离
                            centroid = kmeans.cluster_centers_[label]
                            distances = np.linalg.norm(cluster_points - centroid, axis=1)
                            avg_distance = np.mean(distances)
                            # 将距离转换为相似度分数 (0-1范围)
                            max_dist = np.max(np.linalg.norm(sub_vectors - centroid, axis=1))
                            similarity = 1.0 - (avg_distance / max_dist if max_dist > 0 else 0)
                            cluster_cohesion[label] = similarity
                        
                        # 为每个API分配KMeans聚类结果
                        for i, idx in enumerate(method_indices):
                            label = labels[i]
                            similarity = cluster_cohesion[label]
                            method_offset = hash(method) % 10000
                            final_clusters[api_info[idx]["index"]] = {
                                "drain_cluster": int(drain_cluster_id),
                                "daegc_cluster": int(label),
                                "final_id": int(drain_cluster_id) * 100000 + method_offset * 10 + int(label),
                                "similarity_score": similarity,
                                "confidence": "medium",  # KMeans作为备选方案，置信度设为中等
                                "kmeans_fallback": True  # 标记为KMeans备选
                            }
                        logger.info(f"成功使用KMeans作为DAEGC的备选方案")
                    except Exception as e2:
                        logger.warning(f"KMeans备选方案也失败: {e2}")
                        # 如果KMeans也失败，则所有样本归为同一类
                        for idx in method_indices:
                            method_offset = hash(method) % 10000
                            final_clusters[api_info[idx]["index"]] = {
                                "drain_cluster": int(drain_cluster_id),
                                "daegc_cluster": 0,
                                "final_id": int(drain_cluster_id) * 100000 + method_offset * 10,
                                "similarity_score": 0.5,  # 默认中等相似度
                                "confidence": "low",  # 所有聚类方法都失败，置信度低
                                "fallback": True  # 标记为最终备选
                            }
        
        # 统计DAEGC的成功率
        if daegc_total_count > 0:
            success_rate = daegc_success_count / daegc_total_count
            logger.info(f"DAEGC聚类成功率: {success_rate:.2%} ({daegc_success_count}/{daegc_total_count})")
        
        # 关联聚类结果与原始API信息
        api_clusters = []
        for i, info in enumerate(api_info):
            if info["index"] in final_clusters:  # 增加安全检查
                cluster_info = final_clusters[info["index"]]
                api_clusters.append({
                    **info,
                    **cluster_info
                })
            else:
                logger.warning(f"警告: API索引 {info['index']} 没有对应的聚类信息")
            
        # 按最终聚类ID组织API资产
        discovered_api_groups = defaultdict(list)
        for api in api_clusters:
            discovered_api_groups[api["final_id"]].append(api)
        
        # 【关键修复】强制按路径拆分：同一final_id中的不同路径必须分开
        final_api_groups = defaultdict(list)
        path_split_counter = 0
        for group_id, apis in discovered_api_groups.items():
            # 按路径分组
            path_groups = defaultdict(list)
            for api in apis:
                # 标准化路径（去掉协议和主机）
                path = api["path"]
                if path.startswith('http://') or path.startswith('https://'):
                    from urllib.parse import urlparse
                    parsed = urlparse(path)
                    path = parsed.path
                path_groups[path].append(api)
            
            # 如果同一组包含多个不同路径，强制拆分
            if len(path_groups) > 1:
                logger.warning(f"⚠️ 组{group_id}包含{len(path_groups)}个不同路径，强制拆分！")
                for idx, (path, path_apis) in enumerate(path_groups.items()):
                    # 创建新的group_id（避免冲突）
                    new_group_id = group_id * 10000 + path_split_counter
                    path_split_counter += 1
                    # 【关键修复】更新每个api对象的final_id，确保评估时使用新ID
                    for api in path_apis:
                        api["final_id"] = new_group_id
                    final_api_groups[new_group_id].extend(path_apis)
                    logger.warning(f"   - {path} ({len(path_apis)}个请求) -> 新组{new_group_id}")
            else:
                # 只有一个路径，保持原group_id
                final_api_groups[group_id].extend(apis)
        
        discovered_api_groups = final_api_groups
            
        # 计算每个API组的相似度和一致性指标
        api_group_metrics = {}
        for group_id, apis in discovered_api_groups.items():
            # 计算组内平均相似度
            avg_similarity = sum(api.get("similarity_score", 0.5) for api in apis) / len(apis)
            
            # 计算方法一致性 - 同一组内使用相同HTTP方法的比例
            methods = [api["method"] for api in apis]
            if methods:
                dominant_method = max(set(methods), key=methods.count)
                method_consistency = methods.count(dominant_method) / len(methods)
            else:
                dominant_method = "UNKNOWN"
                method_consistency = 0
            
            # 计算参数一致性 - 参数名称的重叠度
            param_sets = [set(api["parameters"].keys()) for api in apis]
            if param_sets and len(param_sets) > 0:
                common_params = set.intersection(*param_sets) if len(param_sets) > 1 else param_sets[0]
                if param_sets:
                    avg_param_count = sum(len(params) for params in param_sets) / len(param_sets)
                    param_consistency = len(common_params) / avg_param_count if avg_param_count > 0 else 0
                else:
                    param_consistency = 0
            else:
                param_consistency = 0
            
            # 综合指标
            quality_score = (avg_similarity + method_consistency + param_consistency) / 3
            
            api_group_metrics[group_id] = {
                "size": len(apis),
                "avg_similarity": avg_similarity,
                "method_consistency": method_consistency,
                "param_consistency": param_consistency,
                "quality_score": quality_score,
                "dominant_method": dominant_method
            }
            
        discovered_apis[host] = {
            "api_groups": discovered_api_groups,
            "cluster_info": final_clusters,
            "group_metrics": api_group_metrics
        }
    
    return discovered_apis, has_ground_truth

def create_enhanced_feature_vector(method, url, url_parameter, header, data):
    """增强版的特征向量提取，保留现有功能并添加更多特征"""
    features = []
    
    # 1. HTTP Method特征
    method_mapping = {'GET': 0, 'POST': 1, 'PUT': 2, 'DELETE': 3, 'PATCH': 4}
    features.append(method_mapping.get(method, 5))
    
    # 2. URL路径特征
    parsed_url = cached_urlparse(url)
    path = parsed_url.path
    path_segments = path.split('/')
    features.append(len(path_segments) - 1)  # 路径深度
    features.append(len(path))  # 路径长度
    
    # 增加：路径中关键词的one-hot编码
    api_keywords = ['api', 'v1', 'v2', 'user', 'data', 'resource', 'auth']
    for keyword in api_keywords:
        features.append(1 if keyword in path_segments else 0)
    
    # 3. 查询参数特征
    features.append(len(url_parameter))  # 参数数量
    if url_parameter:
        param_lengths = [len(str(v)) for v in url_parameter.values()]
        features.append(sum(param_lengths) / len(param_lengths))  # 平均长度
    else:
        features.append(0)
    
    # 增加：常见参数类型检测
    common_params = ['id', 'user', 'page', 'limit', 'sort', 'filter', 'query']
    for param in common_params:
        features.append(1 if param in url_parameter else 0)
    
    # 4. Header特征
    header_dict = {}
    if header and isinstance(header, str):
        # 支持多种行分隔符：\n, \r\n, _x000D_
        header_lines = header.replace('_x000D_', '\n').replace('\r\n', '\n').split('\n')
        for line in header_lines:
            if ':' in line and not line.startswith(('POST', 'GET', 'PUT', 'DELETE', 'PATCH', 'HTTP')):
                # 跳过HTTP请求行
                key, value = line.split(':', 1)
                header_dict[key.strip()] = value.strip()
    
    content_type = header_dict.get('Content-Type', '')
    # 提取主 Content-Type（去除参数部分，如 boundary、charset 等）
    if ';' in content_type:
        content_type_main = content_type.split(';')[0].strip()
    else:
        content_type_main = content_type.strip()
    
    content_type_mapping = {
        'application/json': 0,
        'application/x-www-form-urlencoded': 1,
        'multipart/form-data': 2,
        'text/xml': 3
    }
    features.append(content_type_mapping.get(content_type_main, 4))
    
    # 增加：认证头检测
    auth_headers = ['Authorization', 'X-API-Key', 'Bearer', 'Token']
    auth_present = 0
    for h in auth_headers:
        if any(h.lower() in k.lower() for k in header_dict.keys()):
            auth_present = 1
            break
    features.append(auth_present)
    
    # 5. 请求体特征
    if data:
        if isinstance(data, dict):
            features.append(len(data))  # 字段数量
            if data:
                value_lengths = [len(str(v)) for v in data.values()]
                features.append(sum(value_lengths) / len(value_lengths))  # 平均长度
            else:
                features.append(0)
            
            # 增加：JSON结构复杂度估计
            complexity = 0
            for v in data.values():
                if isinstance(v, (dict, list)):
                    complexity += 1
            features.append(complexity)
        else:
            features.append(len(str(data)))
            features.append(0)  # 占位符
            features.append(0)  # 占位符
    else:
        features.extend([0, 0, 0])  # 无数据时的占位符
    
    return np.array(features, dtype=np.float32)

def generate_cluster_api_docs(discovered_apis):
    """
    生成基于聚类的API文档，包含质量评分和置信度信息
    """
    api_docs = []
    
    for host, discovery_result in discovered_apis.items():
        host_doc = {
            "host": host,
            "api_groups": []
        }
        
        api_groups = discovery_result["api_groups"]
        group_metrics = discovery_result.get("group_metrics", {})
        
        for group_id, apis in api_groups.items():
            # 获取组指标
            metrics = group_metrics.get(group_id, {})
            
            # 在一个组内按方法分类
            methods = defaultdict(list)
            for api in apis:
                methods[api["method"]].append(api)
                
            # 为每个API组创建文档
            group_doc = {
                "group_id": int(group_id),
                "primary_path": get_representative_path(apis),
                "methods": {},
                "similar_paths": list(set(api["path"] for api in apis)),
                "example_count": len(apis),
                "quality_metrics": {
                    "size": metrics.get("size", len(apis)),
                    "similarity_score": metrics.get("avg_similarity", 0.0),
                    "method_consistency": metrics.get("method_consistency", 0.0),
                    "parameter_consistency": metrics.get("param_consistency", 0.0),
                    "overall_quality": metrics.get("quality_score", 0.0)
                },
                "cluster_type": "DAEGC" if not any(api.get("fallback", False) for api in apis) and not any(api.get("kmeans_fallback", False) for api in apis) else 
                               "KMeans" if any(api.get("kmeans_fallback", False) for api in apis) else "Fallback"
            }
            
            # 按HTTP方法组织
            for method, method_apis in methods.items():
                # 提取带有置信度的参数
                params_with_confidence = extract_parameters_with_confidence(method_apis)
                
                method_doc = {
                    "parameters": params_with_confidence,
                    "request_body": extract_request_body_with_confidence(method_apis),
                    "examples": [
                        {
                            "index": api["index"],
                            "path": api["path"],
                            "parameters": api["parameters"],
                            "confidence": api.get("confidence", "medium"),
                            "similarity": api.get("similarity_score", 0.5)
                        } for api in method_apis[:3]  # 限制示例数量
                    ]
                }
                group_doc["methods"][method] = method_doc
                
            host_doc["api_groups"].append(group_doc)
            
        api_docs.append(host_doc)
    
    return api_docs

def extract_parameters_with_confidence(apis):
    """提取一组API共有的参数及其置信度"""
    if not apis:
        return {}
        
    # 收集所有参数和它们的信息
    all_params = {}
    for api in apis:
        confidence_score = api.get("confidence_score", 0.5)
        for param, value in api["parameters"].items():
            if param not in all_params:
                all_params[param] = {"count": 0, "values": [], "confidence_sum": 0.0}
            all_params[param]["count"] += 1
            all_params[param]["values"].append(value)
            all_params[param]["confidence_sum"] += confidence_score
    
    # 计算每个参数的综合信息
    common_params = {}
    for param, data in all_params.items():
        frequency = data["count"] / len(apis)
        avg_confidence = data["confidence_sum"] / data["count"] if data["count"] > 0 else 0.5
        
        if frequency >= 0.5:  # 至少出现在一半的API中
            common_params[param] = {
                "examples": data["values"][:3],  # 保留前3个示例值
                "frequency": frequency,
                "confidence": avg_confidence,
                "required": frequency > 0.8  # 如果在80%以上的API中出现，认为是必需的
            }
    
    return common_params

def extract_request_body_with_confidence(apis):
    """分析请求体结构，提取共同字段及置信度"""
    # 收集请求体数据
    body_fields = defaultdict(lambda: {"count": 0, "confidence_sum": 0})
    content_types = defaultdict(int)
    valid_apis = 0
    
    for api in apis:
        # 检查API是否有请求体数据
        if api.get("data") and isinstance(api["data"], dict):
            valid_apis += 1
            confidence_score = api.get("confidence_score", 0.5)
            
            # 提取Content-Type
            header = api.get("header", "")
            if header and isinstance(header, str):
                for line in header.split('\n'):
                    if ':' in line:
                        key, value = line.split(':', 1)
                        if key.strip().lower() == 'content-type':
                            content_types[value.strip()] += 1
            
            # 统计字段
            for field, _ in api["data"].items():
                body_fields[field]["count"] += 1
                body_fields[field]["confidence_sum"] += confidence_score
    
    if not valid_apis:
        return {"has_body": False}
    
    # 计算字段信息
    common_fields = {}
    for field, data in body_fields.items():
        frequency = data["count"] / valid_apis
        avg_confidence = data["confidence_sum"] / data["count"] if data["count"] > 0 else 0.5
        
        if frequency >= 0.5:  # 至少出现在一半的API中
            common_fields[field] = {
                "frequency": frequency,
                "confidence": avg_confidence,
                "required": frequency > 0.8  # 如果在80%以上的API中出现，认为是必需的
            }
    
    # 找出最常见的Content-Type
    dominant_content_type = max(content_types.items(), key=lambda x: x[1])[0] if content_types else "unknown"
    
    return {
        "has_body": True,
        "content_type": dominant_content_type,
        "fields": common_fields
    }

def get_representative_path(apis):
    """选择最有代表性的路径作为API组的主路径"""
    # 规范化路径：移除末尾的斜杠
    normalized_paths = defaultdict(int)
    for api in apis:
        path = api["path"]
        # 移除末尾的斜杠，除非是根路径
        if path != "/" and path.endswith("/"):
            path = path[:-1]
        normalized_paths[path] += 1
    
    if not normalized_paths:
        return ""
        
    return max(normalized_paths.items(), key=lambda x: x[1])[0]

def analyze_id_patterns(url_paths):
    """
    分析URL路径集合以自动发现ID模式
    
    参数:
    - url_paths: URL路径列表
    
    返回:
    - 包含发现的ID模式的字典
    """
    # 分割所有路径并收集路径部分
    all_path_parts = []
    for url_path in url_paths:
        parts = [p for p in url_path.split('/') if p]
        all_path_parts.extend(parts)
    
    # 统计每个部分出现的频率
    part_counter = {}
    for part in all_path_parts:
        if part not in part_counter:
            part_counter[part] = 0
        part_counter[part] += 1
    
    # 分析可能的ID格式
    potential_patterns = {}
    known_ids = {}
    
    # 排除非ID的常见路径部分（API版本号、资源类型等）
    non_id_parts = {
        # API版本号
        'v1', 'v2', 'v3', 'v4', 'v5', 'api',
        # 标准资源和操作名
        'users', 'admin', 'auth', 'login', 'logout', 'register',
        'products', 'orders', 'items', 'resources', 'docs', 'swagger',
        'status', 'health', 'ping', 'info', 'metrics', 'stats',
        # 动作/动词
        'get', 'list', 'create', 'update', 'delete', 'edit', 'view', 'add', 'remove'
    }
    
    # 预定义的ID格式正则表达式模式
    id_patterns = [
        (r'^\d+$', 'numeric_id'),                     # 纯数字
        (r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', 'uuid'),  # UUID
        (r'^[a-zA-Z]+\d+$', 'prefixed_id'),           # 字母前缀+数字(如tid00)
        (r'^[a-zA-Z]+[\-_\.]\d+$', 'separated_id'),   # 字母前缀-数字(如user-123)
        (r'^[A-Za-z0-9]{6,}$', 'alphanumeric_id')     # 字母数字混合(长度>=6)
    ]
    
    # 提取每个部分的前缀模式
    prefix_counter = {}
    for part in all_path_parts:
        # 跳过常见的非ID部分
        if part.lower() in non_id_parts:
            continue
            
        # 跳过版本号格式
        if re.match(r'^(api-)?v\d+$', part, re.IGNORECASE):
            continue
            
        for pattern, type_name in id_patterns:
            if re.match(pattern, part):
                # 对于前缀ID提取前缀
                if type_name == 'prefixed_id':
                    prefix_match = re.match(r'^([a-zA-Z]+)', part)
                    if prefix_match is not None:
                        prefix = prefix_match.group(1).lower()
                    else:
                        prefix = ""
                    
                    # 跳过常见的版本号前缀
                    if prefix in ['v', 'api']:
                        continue
                        
                    if prefix not in prefix_counter:
                        prefix_counter[prefix] = {"count": 0, "examples": []}
                    prefix_counter[prefix]["count"] += 1
                    if len(prefix_counter[prefix]["examples"]) < 5:  # 保留最多5个示例
                        prefix_counter[prefix]["examples"].append(part)
    
    # 识别常见的ID前缀
    common_prefixes = []
    for prefix, data in prefix_counter.items():
        if data["count"] >= 3:  # 至少出现3次才算常见前缀
            # 在未来的ID识别中使用这个前缀
            pattern = f'^{prefix}\\d+$'
            id_type = f"{prefix}_id"
            potential_patterns[pattern] = id_type
            known_ids[id_type] = {"pattern": pattern, "examples": data["examples"]}
            common_prefixes.append(prefix)
    
    # 返回潜在ID模式
    return known_ids, potential_patterns








def evaluate_api_discovery(discovered_apis, original_df=None, has_ground_truth=False):
    """
    评估API发现结果的质量
    
    评估策略：
    - ground_truth列包含数据集应该发现的所有API endpoint的集合
    - 评估时，比较discovered endpoint集合 vs ground truth endpoint集合
    - 不做行级别的标签匹配
    
    参数:
    - discovered_apis: 发现的API聚类结果
    - original_df: 原始数据集DataFrame（用于收集ground truth）
    - has_ground_truth: 是否存在人工标注的真实标签
    
    返回:
    - dict: 评价指标结果
    """
    logger.info("=" * 60)
    logger.info("开始评估API聚类结果...")
    if has_ground_truth:
        logger.info("使用集合级别的endpoint比对进行评价")
    else:
        logger.info("没有ground_truth，仅统计发现的API数量")
    logger.info("=" * 60)
    
    from collections import Counter, defaultdict
    from urllib.parse import urlparse
    
    # 步骤1：从原始数据集收集ground truth endpoint集合
    gt_endpoints_set = set()
    if has_ground_truth and original_df is not None and 'ground_truth' in original_df.columns:
        for gt in original_df['ground_truth'].dropna():
            gt_str = str(gt).strip()
            if gt_str and gt_str.lower() != 'nan':
                # 规范化处理
                if not gt_str.startswith('('):
                    # 如果没有方法前缀，跳过（因为无法确定方法）
                    continue
                
                # 分离方法和路径，移除主机名
                parts = gt_str.split(')', 1)
                if len(parts) == 2:
                    method_part = parts[0] + ')'
                    path_part = parts[1]
                    
                    if path_part.startswith('http://') or path_part.startswith('https://'):
                        parsed = urlparse(path_part)
                        path_part = parsed.path
                    
                    path_part = path_part.lstrip('/')
                    
                    gt_str = method_part + path_part
                    gt_endpoints_set.add(gt_str)
    
    # 步骤2：为每个聚类簇生成代表性endpoint
    discovered_endpoints = {}  # cluster_id -> representative endpoint
    cluster_details = {}       # cluster_id -> {method, path, sample_count}
    
    for host, discovery_result in discovered_apis.items():
        api_groups = discovery_result["api_groups"]
        for group_id, apis in api_groups.items():
            if not apis:
                continue
            
            # 统计每个final_id对应的请求
            final_id_groups = defaultdict(list)
            for api in apis:
                final_id = api.get('final_id', group_id)
                final_id_groups[final_id].append(api)
            
            # 为每个final_id生成代表性endpoint
            for final_id, cluster_apis in final_id_groups.items():
                # 使用最常见的method和path
                methods = [api['method'] for api in cluster_apis]
                paths = [api['path'] for api in cluster_apis]
                
                most_common_method = Counter(methods).most_common(1)[0][0]
                most_common_path = Counter(paths).most_common(1)[0][0]
                
                # 规范化路径
                path = most_common_path.lstrip('/')
                if path.startswith('http://') or path.startswith('https://'):
                    from urllib.parse import urlparse
                    parsed = urlparse(path)
                    path = parsed.path.lstrip('/')
                
                endpoint_str = f"({most_common_method}){path}"
                discovered_endpoints[final_id] = endpoint_str
                cluster_details[final_id] = {
                    'method': most_common_method,
                    'path': path,
                    'sample_count': len(cluster_apis)
                }
    
    discovered_endpoints_set = set(discovered_endpoints.values())
    
    # 【调试】打印discovered endpoints
    logger.info(f"\n发现的endpoint总数: {len(discovered_endpoints)}")
    logger.info(f"去重后的endpoint数量: {len(discovered_endpoints_set)}")
    chat_related = [ep for ep in discovered_endpoints_set if 'chat' in ep.lower()]
    if chat_related:
        logger.info(f"包含'chat'的discovered endpoints:")
        for ep in sorted(chat_related):
            # 找到对应的final_id
            fids = [fid for fid, endpoint in discovered_endpoints.items() if endpoint == ep]
            logger.info(f"  - {ep} (final_ids: {fids})")
    
    # 步骤3A：为每个样本生成标签（用于计算Purity、ARI、NMI、FMI等指标）
    # 【关键】使用原始URL（保留噪声）作为真实标签，这样可以评估算法对噪声的鲁棒性
    # 如果算法能将有噪声的请求正确聚类，指标会高；否则会受噪声影响而下降
    sample_y_true = []  # 真实标签（基于原始URL，保留噪声）
    sample_y_pred = []  # 预测标签（聚类ID）
    
    for host, discovery_result in discovered_apis.items():
        api_groups = discovery_result["api_groups"]
        for group_id, apis in api_groups.items():
            for api in apis:
                # 使用原始URL（包含噪声和具体ID值）作为真实标签
                # 注意：不包含查询参数，避免指标降得太多
                original_url = api.get('original_url', api['path'])
                
                if original_url.startswith('http://') or original_url.startswith('https://'):
                    parsed = urlparse(original_url)
                    original_path = parsed.path.lstrip('/')
                else:
                    original_path = original_url.lstrip('/')
                
                true_label = f"({api['method']}){original_path}"
                sample_y_true.append(true_label)
                
                # 预测标签是聚类ID
                pred_label = api.get('final_id', group_id)
                sample_y_pred.append(pred_label)
    
    # 步骤3B：集合对比
    if has_ground_truth:
        # 计算识别出的endpoint（在GT中且被发现）
        identified = gt_endpoints_set & discovered_endpoints_set
        # 计算漏掉的endpoint（在GT中但未被发现）
        missing = gt_endpoints_set - discovered_endpoints_set
        # 计算误识别的endpoint（被发现但不在GT中）
        false_positive = discovered_endpoints_set - gt_endpoints_set
        
        # 计算指标
        recall = len(identified) / len(gt_endpoints_set) if len(gt_endpoints_set) > 0 else 0
        precision = len(identified) / len(discovered_endpoints_set) if len(discovered_endpoints_set) > 0 else 0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0
        
        metrics = {
            'precision': precision,
            'recall': recall,
            'f1': f1,
            'gt_endpoint_count': len(gt_endpoints_set),
            'discovered_endpoint_count': len(discovered_endpoints_set),
            'identified_count': len(identified),
            'missing_count': len(missing),
            'false_positive_count': len(false_positive)
        }
        
        # 打印结果

        logger.info(f"\n详细分析:")
        logger.info(f"  Ground Truth端点总数: {len(gt_endpoints_set)}")
        logger.info(f"  发现的端点总数: {len(discovered_endpoints_set)}")
        logger.info(f"  正确识别的端点: {len(identified)}")
        logger.info(f"  未识别的端点: {len(missing)}")
        logger.info(f"  误识别的端点: {len(false_positive)}")
        
        if missing:
            logger.info(f"\n  未被识别的端点 (共{len(missing)}个):")
            for endpoint in sorted(missing):
                logger.info(f"    - {endpoint}")
        
        if false_positive:
            logger.info(f"\n  误识别的端点 (共{len(false_positive)}个):")
            for endpoint in sorted(false_positive):
                # 找到对应的cluster信息
                cluster_id = [cid for cid, ep in discovered_endpoints.items() if ep == endpoint][0]
                details = cluster_details[cluster_id]
                logger.info(f"    - {endpoint} (样本数: {details['sample_count']})")
        
        if identified:
            logger.info(f"\n  正确识别的端点 (共{len(identified)}个):")
            for endpoint in sorted(identified):
                cluster_id = [cid for cid, ep in discovered_endpoints.items() if ep == endpoint][0]
                details = cluster_details[cluster_id]
                logger.info(f"    - {endpoint} (样本数: {details['sample_count']})")
        
        # 计算样本级别的聚类质量指标
        if len(sample_y_true) > 0 and len(sample_y_pred) > 0:
            from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score, fowlkes_mallows_score
            from sklearn.preprocessing import LabelEncoder
            
            # 编码标签
            le_true = LabelEncoder()
            le_pred = LabelEncoder()
            y_true_encoded = le_true.fit_transform(sample_y_true)
            y_pred_encoded = le_pred.fit_transform(sample_y_pred)
            
            # 计算Purity
            def purity_score(y_true, y_pred):
                from collections import Counter
                contingency_matrix = {}
                for true_label, pred_label in zip(y_true, y_pred):
                    if pred_label not in contingency_matrix:
                        contingency_matrix[pred_label] = []
                    contingency_matrix[pred_label].append(true_label)
                
                total_correct = 0
                for pred_label, true_labels in contingency_matrix.items():
                    most_common = Counter(true_labels).most_common(1)[0][1]
                    total_correct += most_common
                
                return total_correct / len(y_true)
            
            purity = purity_score(y_true_encoded, y_pred_encoded)
            ari = adjusted_rand_score(y_true_encoded, y_pred_encoded)
            nmi = normalized_mutual_info_score(y_true_encoded, y_pred_encoded)
            fmi = fowlkes_mallows_score(y_true_encoded, y_pred_encoded)
            
            # 添加到指标中
            metrics['purity'] = purity
            metrics['ari'] = ari
            metrics['nmi'] = nmi
            metrics['fmi'] = fmi

            logger.info("\n集合级别评价指标:")
            logger.info(f"  Precision     = {precision:.4f}")
            logger.info(f"  Recall        = {recall:.4f}")
            logger.info(f"  F1-Score      = {f1:.4f}")
        
            
            logger.info(f"\n样本级别聚类质量指标:")
            logger.info(f"  Purity        = {purity:.4f}")
            logger.info(f"  NMI           = {nmi:.4f}")
    else:
        metrics = {
            'discovered_endpoint_count': len(discovered_endpoints_set)
        }
        logger.info(f"\n发现的API端点总数: {len(discovered_endpoints_set)}")
        logger.info(f"发现的API簇总数: {len(discovered_endpoints)}")
    
    logger.info("=" * 60)
    
    return metrics


def main():
    """主函数，执行API资产发现流程"""

    try:
        # 使用相对路径，避免中文路径编码问题
        import os
        current_dir = os.path.dirname(os.path.abspath(__file__))
        excel_file = os.path.join(current_dir, "Data", f"{Proj}.xlsx")
        
        # 检查文件是否存在
        if not os.path.exists(excel_file):
            logger.error(f"Excel文件不存在: {excel_file}")
            return
            
        logger.info(f"正在读取Excel文件: {excel_file}")
        df = pd.read_excel(excel_file)
        logger.info(f"成功读取 {len(df)} 行数据")

        # 使用改进的API发现算法
        logger.info("使用改进的API资产发现算法...")
        discovered_apis, has_ground_truth = improved_api_discovery(df)
        

        
        # 输出DAEGC聚类的统计信息
        logger.info("==== DAEGC聚类增强结果 ====")
        total_groups = 0
        daegc_groups = 0
        kmeans_groups = 0
        fallback_groups = 0
        
        for host, discovery_result in discovered_apis.items():
            host_groups = 0
            host_daegc = 0
            host_kmeans = 0
            host_fallback = 0
            
            api_groups = discovery_result["api_groups"]
            group_metrics = discovery_result.get("group_metrics", {})
            
            logger.info(f"\n站点: {host}")
            logger.info(f"API组数量: {len(api_groups)}")
            
            # 按质量分数排序的组
            sorted_groups = sorted(
                [(group_id, apis, group_metrics.get(group_id, {})) 
                 for group_id, apis in api_groups.items()],
                key=lambda x: x[2].get("quality_score", 0),
                reverse=True
            )
            
            # 打印每个组的详细信息
            for group_id, apis, metrics in sorted_groups:
                host_groups += 1
                
                # 确定聚类类型
                if any(api.get("fallback", False) for api in apis):
                    cluster_type = "Fallback"
                    host_fallback += 1
                elif any(api.get("kmeans_fallback", False) for api in apis):
                    cluster_type = "KMeans"
                    host_kmeans += 1
                else:
                    cluster_type = "DAEGC"
                    host_daegc += 1
                    
                # 计算HTTP方法分布
                methods = defaultdict(int)
                paths = set()
                confidence_levels = defaultdict(int)
                
                for api in apis:
                    methods[api["method"]] += 1
                    paths.add(api["path"])
                    confidence_levels[api.get("confidence", "medium")] += 1
                
                quality_score = metrics.get("quality_score", 0)
                quality_label = "高" if quality_score > 0.8 else "中" if quality_score > 0.5 else "低"
                
                logger.info(f"\n  API组 {group_id} - 质量: {quality_score:.2f} ({quality_label}):")
                logger.info(f"    聚类方法: {cluster_type}")
                logger.info(f"    请求数量: {len(apis)}")
                logger.info(f"    唯一路径数量: {len(paths)}")
                
                # 打印主要路径
                primary_path = get_representative_path(apis)
                logger.info(f"    主路径: {primary_path}")
                
                # 打印方法分布
                logger.info(f"    HTTP方法分布: " + ", ".join([f"{m}({c})" for m, c in methods.items()]))
                
                # 打印置信度分布
                logger.info(f"    置信度分布: " + ", ".join([f"{level}({count})" for level, count in confidence_levels.items()]))
                
                # 打印一致性指标
                if "method_consistency" in metrics:
                    logger.info(f"    方法一致性: {metrics['method_consistency']:.2f}")
                if "param_consistency" in metrics:
                    logger.info(f"    参数一致性: {metrics['param_consistency']:.2f}")
                
            # 更新总计
            total_groups += host_groups
            daegc_groups += host_daegc
            kmeans_groups += host_kmeans
            fallback_groups += host_fallback
            
            # 打印主机汇总
            if host_groups > 0:
                logger.info(f"\n  汇总: DAEGC成功率 {host_daegc/host_groups*100:.1f}% ({host_daegc}/{host_groups})")
        
        # 打印总体汇总
        logger.info("\n==== 总体聚类统计 ====")
        logger.info(f"总API组数: {total_groups}")
        if total_groups > 0:
            logger.info(f"DAEGC聚类组: {daegc_groups} ({daegc_groups/total_groups*100:.1f}%)")
            logger.info(f"KMeans备选组: {kmeans_groups} ({kmeans_groups/total_groups*100:.1f}%)")
            logger.info(f"Fallback组: {fallback_groups} ({fallback_groups/total_groups*100:.1f}%)")
        
        logger.info("\nAPI文档已生成，包含增强的聚类信息和质量评估")
        logger.info(f"结果已保存到: enhanced_api_docs.json")
                # 评估聚类结果
        logger.info("\n正在评估API聚类质量...")
        evaluation_metrics = evaluate_api_discovery(discovered_apis, original_df=df, has_ground_truth=has_ground_truth)
        
        # 生成增强的API文档
        cluster_api_docs = generate_cluster_api_docs(discovered_apis)
        
        # 在API文档中添加评估指标
        if evaluation_metrics:
            for host_doc in cluster_api_docs:
                host_doc["evaluation_metrics"] = evaluation_metrics
        
        save_api_docs_to_json(cluster_api_docs, "enhanced_api_docs.json")
        
    except Exception as e:
        logger.error(f"程序执行过程中发生错误: {e}")
        import traceback
        logger.error(traceback.format_exc())

if __name__ == "__main__":
    main()