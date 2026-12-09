from collections import Counter
from itertools import combinations
from math import sqrt
from sklearn.metrics import (
    adjusted_rand_score,
    normalized_mutual_info_score,
    fowlkes_mallows_score
)


def evaluate_clustering(y_true, y_pred):
    """
    评价聚类结果的综合指标函数
    
    参数:
    - y_true: 真实标签列表 (ground-truth endpoint labels)
    - y_pred: 预测标签列表 (discovered template / cluster labels)
    
    返回:
    - dict: 包含所有评价指标的字典
        {
            'precision': float,
            'recall': float,
            'f1': float,
            'purity': float,
            'ari': float,  # Adjusted Rand Index
            'nmi': float,  # Normalized Mutual Information
            'fmi': float   # Fowlkes-Mallows Index
        }
    """
    # ----------------------------
    # 1. Precision / Recall / F1
    # ----------------------------
    gt_endpoints = set(y_true)
    pred_endpoints = set(y_pred)
    
    # Map cluster -> dominant ground-truth endpoint
    cluster_to_gt = {}
    for c in pred_endpoints:
        labels = [y_true[i] for i in range(len(y_true)) if y_pred[i] == c]
        if labels:
            cluster_to_gt[c] = Counter(labels).most_common(1)[0][0]
    
    TP = len(set(cluster_to_gt.values()))
    FP = len(pred_endpoints) - TP
    FN = len(gt_endpoints) - TP
    
    # 避免除零错误
    precision = TP / (TP + FP) if (TP + FP) > 0 else 0.0
    recall = TP / (TP + FN) if (TP + FN) > 0 else 0.0
    f1 = 2 * TP / (2 * TP + FP + FN) if (2 * TP + FP + FN) > 0 else 0.0
    
    # ----------------------------
    # 2. Cluster Purity
    # ----------------------------
    N = len(y_true)
    purity = 0.0
    for c in pred_endpoints:
        labels = [y_true[i] for i in range(N) if y_pred[i] == c]
        if labels:
            purity += Counter(labels).most_common(1)[0][1]
    purity = purity / N if N > 0 else 0.0
    
    # ----------------------------
    # 3. ARI / NMI / FMI
    # ----------------------------
    ari = adjusted_rand_score(y_true, y_pred)
    nmi = normalized_mutual_info_score(y_true, y_pred)
    fmi = fowlkes_mallows_score(y_true, y_pred)
    
    return {
        'precision': round(precision, 3),
        'recall': round(recall, 3),
        'f1': round(f1, 3),
        'purity': round(purity, 3),
        'ari': round(ari, 3),
        'nmi': round(nmi, 3),
        'fmi': round(fmi, 3)
    }


def print_evaluation_results(metrics):
    """
    打印评价指标结果
    
    参数:
    - metrics: evaluate_clustering函数返回的指标字典
    """
    print("=" * 50)
    print("聚类评价指标结果")
    print("=" * 50)
    print(f"Precision = {metrics['precision']}")
    print(f"Recall    = {metrics['recall']}")
    print(f"F1        = {metrics['f1']}")
    print(f"Purity    = {metrics['purity']}")
    print(f"ARI       = {metrics['ari']}")
    print(f"NMI       = {metrics['nmi']}")
    print(f"FMI       = {metrics['fmi']}")
    print("=" * 50)


# 测试示例
if __name__ == "__main__":
    # Each element corresponds to one API template
    # Ground-truth endpoint labels
    y_true = [
        "user", "user",
        "order", "order",
        "login",
        "logout"
    ]
    
    # Discovered template / cluster labels
    y_pred = [
        "A", "A",
        "B", "C",     # order endpoint is split
        "D",
        "E"           # extra cluster
    ]
    
    # 评估聚类结果
    metrics = evaluate_clustering(y_true, y_pred)
    
    # 打印结果
    print_evaluation_results(metrics)

