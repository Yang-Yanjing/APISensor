import torch
import torch.nn as nn
import torch.nn.functional as F
from torch_geometric.nn import GATConv
from sklearn.cluster import KMeans
# 修复AdamW导入问题
from torch.optim.adamw import AdamW
# 修复ReduceLROnPlateau导入问题
from torch.optim.lr_scheduler import ReduceLROnPlateau

class DAEGC(nn.Module):
    def __init__(self, n_input, n_hidden, n_embed, n_clusters):
        super(DAEGC, self).__init__()
        # 增加dropout层防止过拟合
        self.dropout = nn.Dropout(0.2)
        # 增加注意力头数
        self.gat1 = GATConv(n_input, n_hidden, heads=2)
        self.gat2 = GATConv(n_hidden * 2, n_embed, heads=1)
        # 先声明聚类中心参数但不初始化
        self.cluster_center = nn.Parameter(torch.Tensor(n_clusters, n_embed))  
        nn.init.xavier_uniform_(self.cluster_center)  # 临时初始化

    def forward(self, x, edge_index):
        x = F.relu(self.gat1(x, edge_index))
        x = self.dropout(x)
        x = self.gat2(x, edge_index)
        return F.normalize(x, p=2, dim=1)

    def fit(self, features, adj_matrix, n_epochs=100):
        self._init_center(features)
        edge_index = torch.nonzero(adj_matrix, as_tuple=False).t()
        # 使用AdamW优化器并添加权重衰减
        optimizer = AdamW(self.parameters(), lr=0.01, weight_decay=1e-5)
        # 添加学习率调度器
        scheduler = ReduceLROnPlateau(optimizer, 'min', patience=5)
        
        best_loss = float('inf')
        patience_counter = 0
        patience_limit = 10  # 早停的耐心值
        best_model_state = None  # 初始化最佳模型状态
        
        for epoch in range(n_epochs):
            self.train()
            optimizer.zero_grad()
            embeddings = self(features, edge_index)
            loss = self._loss(embeddings)
            loss.backward()
            # 梯度裁剪防止梯度爆炸
            torch.nn.utils.clip_grad_norm_(self.parameters(), max_norm=1.0)
            optimizer.step()
            
            # 学习率调整
            scheduler.step(loss)
            
            # 改进的早停机制
            current_loss = loss.item()
            if current_loss < best_loss * 0.99:  # 至少要有1%的改进
                best_loss = current_loss
                patience_counter = 0
                # 保存最佳模型状态
                best_model_state = {
                    'gat1': self.gat1.state_dict(),
                    'gat2': self.gat2.state_dict(),
                    'cluster_center': self.cluster_center.clone()
                }
            else:
                patience_counter += 1
                
            if patience_counter >= patience_limit and epoch > 20:
                print(f"Early stopping at epoch {epoch}, best loss: {best_loss:.4f}")
                # 恢复最佳模型状态
                if best_model_state is not None:
                    self.gat1.load_state_dict(best_model_state['gat1'])
                    self.gat2.load_state_dict(best_model_state['gat2'])
                    self.cluster_center.data = best_model_state['cluster_center']
                break
                
            if epoch % 10 == 0:
                print(f"Epoch {epoch}, Loss: {current_loss:.4f}")

    def _init_center(self, features):
        # 将特征数据转到CPU进行K-means
        features_np = features.cpu().detach().numpy()
        # 修复KMeans参数问题，使用正确的n_init参数类型
        kmeans = KMeans(n_clusters=self.cluster_center.size(0), n_init='auto')
        kmeans.fit(features_np)
        # 将聚类中心复制回原设备
        self.cluster_center.data.copy_(
            torch.tensor(kmeans.cluster_centers_, 
                       device=features.device, 
                       dtype=torch.float32)
        )

    def _loss(self, embeddings):
        q = self._get_q(embeddings)
        p = self._get_p(q)
        # 添加正则化项
        reg_loss = torch.mean(torch.norm(self.cluster_center, dim=1))
        # 组合KL散度和正则化损失
        return F.kl_div(q.log(), p, reduction='batchmean') + 0.1 * reg_loss

    def _get_q(self, embeddings):
        dist = torch.cdist(embeddings, self.cluster_center)
        q = 1.0 / (1.0 + dist**2 / 1.0)  # 1.0为温度系数
        q = q**2 / torch.sum(q, dim=1, keepdim=True)
        return q

    def _get_p(self, q):
        p = torch.sum(q, dim=0, keepdim=True)
        p = p**2 / torch.sum(p)
        p = p / torch.sum(p, dim=1, keepdim=True)
        return p.detach()  # 阻止梯度传播

    def predict(self, features, adj_matrix):
        self.eval()
        with torch.no_grad():
            edge_index = torch.nonzero(adj_matrix, as_tuple=False).t()
            embeddings = self(features, edge_index)
            q = self._get_q(embeddings)
            return torch.argmax(q, dim=1).cpu().numpy()
    
    def predict_with_confidence(self, features, adj_matrix):
        """
        预测聚类结果并返回置信度分数
        
        Args:
            features: 输入特征张量
            adj_matrix: 邻接矩阵
            
        Returns:
            labels: 预测的聚类标签
            confidence_scores: 每个样本的聚类置信度分数
        """
        self.eval()
        with torch.no_grad():
            edge_index = torch.nonzero(adj_matrix, as_tuple=False).t()
            embeddings = self(features, edge_index)
            
            # 计算样本到各聚类中心的概率分布
            q = self._get_q(embeddings)
            
            # 获取最可能的聚类标签
            labels = torch.argmax(q, dim=1)
            
            # 计算置信度分数：使用最大概率值作为置信度
            confidence_scores = torch.max(q, dim=1)[0]
            
            return labels, confidence_scores
            
    def get_embedding(self, features, adj_matrix):
        """
        获取数据的嵌入表示
        
        Args:
            features: 输入特征张量
            adj_matrix: 邻接矩阵
            
        Returns:
            embeddings: 嵌入向量
        """
        self.eval()
        with torch.no_grad():
            edge_index = torch.nonzero(adj_matrix, as_tuple=False).t()
            embeddings = self(features, edge_index)
            return embeddings