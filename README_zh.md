# APISensor：从流量识别 Web API 端点

[论文 arXiv](https://arxiv.org/abs/2603.23852) · [英文说明与完整对比表](README.md) ·
[论文复现包](paper_artifact/README.md)

工具接受 HTTP 流量 CSV，输出按站点、HTTP 方法和参数化路径组织的端点清单。
底层保留原始 RQ2 版本的过滤、路径归一化、Drain3 模板挖掘和 DAEGC 流程。

## 安装与使用

Python 3.10–3.12，支持 CPU。Windows PowerShell：

```powershell
git clone https://github.com/Yang-Yanjing/APISensor.git
cd APISensor
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
apisensor discover examples/traffic.csv -o output/demo
apisensor discover your_traffic.csv -o output/my-app --seed 42
```

输入列为 `method,url,headers,body`，兼容原工作簿的 `method,url,head,data`。
`headers` 可以是 JSON 字典或完整请求头文本，CSV 中换行字段需要正常引用。
相对 URL 使用 `--origin https://app.example` 或提供 Host 请求头。
原流程要求请求 Content-Type；缺少该字段的 GET/HEAD 可能被过滤，清单会报告数量。
具体格式见 [CSV_FORMAT.md](docs/CSV_FORMAT.md)。

输出 `endpoints.csv`、`endpoints.json`、`openapi.json` 和 `manifest.json`。
普通导出仅包含观察到的参数名；不会写出请求头和正文值。工具只分析本地流量，
不会执行发现的端点。OpenAPI 是候选接口清单，需要补充参数约束、鉴权和响应结构。

## 原始结果与复现优先级

原论文报告跨六项目平均 PGA/RGA/FGA 为 95.92%/94.36%/94.91%。
完整的主流解析方法与 Optic、mitmproxy2swagger 等 API 逆向工具对比放在
[仓库首页](README.md#comparison-with-discovery-and-api-reverse-engineering-methods)。
对比表为原论文的历史结果；当前工具版本和原实验适配脚本的范围不同。

`paper_artifact` 按 RQ1–RQ4 建立目录，每个目录有 README 和启动脚本。
P0 先核验保存结果并运行合成示例；P1 跑原始 RQ1/RQ2；P2 跑碰撞、过滤审计和并发；
P3 跑完整效率矩阵。每次新运行写入 `runs/` 并记录与原日志的差值。
原始全局消融的运行脚本缺失，已明确标记，保存表格不会冒充重跑结果。

本地 `paper_artifact/data` 已整理原工作簿；完整原日志在 `private_archive`。
两者包含捕获的数据，不纳入公共 Git。公开仓库可通过
[Figshare 原包](https://figshare.com/s/3cd5647be82946acef85) 和
`scripts/prepare_data.py` 导入并逐个校验 SHA-256。

```powershell
python paper_artifact/scripts/verify_archive.py
python paper_artifact/RQ1/run.py --dataset memos --run-id first
python paper_artifact/RQ2/run.py --dataset Standard --run-id first
```

本地新跑结果及尚未复现的差异见
[REPRODUCTION_NOTES.md](paper_artifact/REPRODUCTION_NOTES.md)。
