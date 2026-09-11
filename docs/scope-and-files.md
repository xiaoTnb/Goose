# geoAgent · 每块地盘（M）的工作文件与目录范围

> 这份是 CONTRACT.md §1 的展开：告诉你认领这块后，**具体动哪个目录、改哪些文件、绝对不能碰什么**。
> 配合 git-guideline.md（你怎么提交）一起看。原则：**目录即地盘，一人一文件**。

---

## M1 · 基础环境（你负责 @你先）

**目标**：让所有人 `git clone` 后「三条命令」跑起来。
**时长**：只 D1 一天，之后你转 M2。

你要写的文件（大部分已建好，你是维护者）：
- `docker-compose.dev.yml` — MySQL 容器端口/密码封装，别让队友改
- `.env.example` / `.gitignore` / `README.md` — 团队怎么跑的唯一出口
- `backend/pyproject.toml` — 依赖分组（llm / doc / dev），队友加包你得把关
- `frontend/package.json` `vite.config.js` — 前端依赖与 /api 代理

目录范围：只碰仓库根级这几个文件。不要进 app/ 写业务。

**别踩**：.env 里不写真实 key；有人在 README 之外另写"安装教程"时，让他合并进 README。

---

## M2 · 文档管线（含 OCR）

**目标**：文件 → 解析（含扫描件 OCR）→ 切块 → 入库。
**文件**：
```
backend/app/ingest/
    parser.py      # 格式→文本（md/docx/pdf，PDF 滑件走 OCR）
    chunker.py     # 文本→块（纯函数，≤600字，80重叠）
    pipeline.py    # 四个交付函数：ingest/list/preview/review
backend/app/domains/goose/
    config.yaml    # 领域配置（阈值/提示词/collection名）
    data/          # 鹅知识源文件放这里
backend/app/domains/student/config.yaml + data/
backend/app/ingest/__init__.py
```
**目录范围**：`backend/app/ingest/` + `backend/app/domains/`。可新建 `backend/scripts/` 做重建库脚本。

**别看/别碰**：`app/core/`（引擎，M3 的）、`app/api/`、`app/models/`。

**给别人的口**：(1) pipeline 四个函数签名发群里（M4 挂网址）；
(2) D1 丢一份切块样例 JSON（M3 定字段）。

---

## M3 · 检索引擎（答辩主角）

**目标**：问题 → 找资料 → 质检 → 重试 → 流式写答案，全程吐事件。
**文件（全在你地盘，labs 迁移）**：
```
backend/app/core/
    engine.py      # 组装 LangGraph + ask_stream 出口
    nodes.py       # 四节点：retrieve/evaluate/rewrite/generate
    retrievers.py  # ChromaDB 检索封装（只要 approved）
    llm.py         # DashScope 统一调用（质检/改写关思考，生成保留）
backend/app/domains/goose/config.yaml   # 只 READ，别改内部他人约定
```
**目录范围**：`backend/app/core/`。检索时读 M2 入的 ChromaDB（goose_kb）。

**红线**：① core 里禁止出现领域词（不许写"鹅"）② 禁止 import fastapi。

**给别人的口**：`ask_stream(domain, query, session_id, history)` → 六种事件流。

---

## M4 · 管理线（前后端一条龙 + 全队地基）

**目标**：登录(JWT) + 文档四件套 + 统计图表 + 历史回看；先立全队地基。
**文件（你的地盘）**：
```
backend/app/api/auth.py        documents.py  history.py  admin.py
backend/app/auth/jwt.py        # JWT + require_login / require_admin
backend/app/models/common.py   # Base（已建）
backend/app/models/user.py     # User/Session/Document 表（你建）
backend/app/main.py            # 入口+CORS+建表（D2 后冻结）
frontend/src/api/rest.js       # 全队共用 fetch 封装
frontend/src/router/index.js   # 路由表
frontend/src/views/login.vue  admin.vue  charts.vue  history.vue
frontend/src/App.vue main.js
```
**目录范围**：后端 `app/api/`（除 chat.py）+ `app/auth/` + `app/models/`(除 message.py)
                            + `app/main.py`；前端 `api/rest.js`、`router/`、4 个 views。

**别人在你地盘上的接口**：
- 问答线的 `chat.py`、`models/message.py`（他已建好，你设计，但别替他改）
- 你的 `require_login` 是他的依赖——D2 必须交付，否则卡他进度。

---

## M5 · 问答线（前后端一条龙，全项目门面）

**目标**：SSE 流 + 打字机 + 思考面板。
**文件（你的地盘）**：
```
backend/app/api/chat.py        # SSE 传话筒（D1 假流 → D4 真引擎）
backend/app/models/message.py  # Message 表（已建，D2 把结构发管理线）
frontend/src/api/sse.js        # EventSource 封装
frontend/src/views/chat.vue    # 问答页打字机
frontend/src/stores/chatStore.js
frontend/src/components/ThinkingPanel.vue  AnswerBubble.vue
```
**目录范围**：后端只动 `api/chat.py` + `models/message.py`；前端 `api/sse.js`、`chat.vue`、`chatStore.js`、两个招牌组件。

**别人接你的**：管理线读你的 Message 表（历史+统计 SQL）——所以表结构 D2 必须发群里。
**你接别人的**：`require_login`(M4)、`ask_stream`(M3)。

---

## M6 · 测试（守门员 + 弹药库）

**目标**：题库 + 接口回归 + 演示剧本 + 验收报告。
**文件**：
```
backend/tests/evalset/golden.yaml   # 20 道黄金题（模板已建）
backend/tests/                      # 接口测试脚本
```
**但是**：你**不写业务代码**——发现 bug 记 issue `[地盘] 现象`，谁的地盘谁修。

---

## 认领速查(一张表)

| 地盘 | 主目录 | 约几个文件 | 别碰 |
|---|---|---|---|
| M1 | 仓库根级 5 件 | 5 | app/ 业务 |
| M2 | app/ingest + domains | ~8 | app/core, api |
| M3 | app/core | ~5 | 其他全部(禁领域词/fastapi) |
| M4 | app/api(除chat)+auth+models+4目录 | ~11 | chat.py, message.py |
| M5 | api/chat.py+message.py+前端3件+2组件 | ~6 | 管理线的 views/rest.js |
| M6 | tests/evalset + 脚本 | ~3 | 一切业务代码 |