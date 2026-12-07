# 鹅知识库数据目录（放 goose_knowledge.md 等源知识文件）
# M2 把文档放这里，config.yaml 的 data_file 指向它。

## 知识图谱

`goose_graph.yaml` 是当前领域的可版本化**种子数据**，不是图计算引擎，结构分为：

- `entities`：实体 ID、名称、类型和别名；
- `relations`：起点、关系类型、展示名称、终点、证据原文和来源文件。

开发环境把种子数据加载为 NetworkX 有向多重图，并使用 Louvain 标注社区；
问答时图谱与向量、BM25 并行检索，结果先做 RRF 融合，再进入现有 rerank。
图谱访问统一走 `GraphStore` 契约，生产环境把 `provider` 切换为 `neo4j` 并配置
`NEO4J_URI`、`NEO4J_USER`、`NEO4J_PASSWORD` 后，上层检索流程无需修改。

本地 Neo4j 初始化：

```powershell
cd D:\Goose
docker compose -f docker-compose.dev.yml up -d neo4j
cd backend
uv sync --extra llm --extra doc --extra dev --extra graph
.\.venv\Scripts\python.exe scripts\import_graph_to_neo4j.py --domain goose
```

Neo4j Browser 默认地址为 `http://localhost:7474`。种子数据修改后重新运行导入命令，
脚本会只替换 `goose` 领域的节点和关系，不影响其他领域。
新增关系时必须同时填写 `evidence` 和 `source_document`，不得加入无法在来源材料中
核验的结论。图谱开关、路径、最大跳数和返回数量在领域 `config.yaml` 的
`retrieve.knowledge_graph` 中配置。
