# geoAgent 契约与归属文档

> 这份文档是"谁写哪些文件 + 接口怎么定"的唯一依据，和 `README.md` 一起看。
> 认领任何一块，先读你自己那节的"你要写的文件"，再从定义它的文件开始动手。
> 完整施工细节见 `dev-handbook.html`（本仓库 docs/ 有）。

***

## 0. 契约是什么、为什么这次先定了

团队 6 块地盘、5 个人。要让 4 个人并行写代码不打架，必须在开工前定死三样东西：

1. **谁写哪个文件**（目录即地盘，防止两个人改同一份文件）
2. **数据长什么样**（入库格式、六种事件、错误格式——别人靠这个读你的数据）
3. **代码怎么分层**（core 不许碰 fastapi / 不许出现领域词）

文档和代码一样会漂移，所以本文件写得**极简可改**。任何一行要改，在群里@相关 owner 确认后改这里，别只在口头改。

***

## 1. 文件归属一览（就地盘认领）

| 文件                                          | 归属 | 状态   | 备注                                             |
| ------------------------------------------- | -- | ---- | ---------------------------------------------- |
| `backend/pyproject.toml`                    | M1 | ✔ 已建 | 依赖分组：llm / doc / dev                           |
| `docker-compose.dev.yml`                    | M1 | ✔ 已建 | 本地 MySQL 容器                                    |
| `.env.example` / `.gitignore` / `README.md` | M1 | ✔ 已建 | <br />                                         |
| `frontend/package.json` `vite.config.js`    | M1 | ✔ 已建 | vue-echarts 已放依赖                               |
| `backend/app/main.py` **入口+CORS+建表**        | M4 | 骨架   | D2 冻结，見 §7                                     |
| `backend/app/api/auth.py`                   | M4 | 占位   | 注册/登录/刷新/me                                    |
| `backend/app/api/documents.py`              | M4 | 占位   | 上传/列表/预览/审核                                    |
| `backend/app/api/history.py`                | M4 | 占位   | 会话列表/回看（读 Message 表）                           |
| `backend/app/api/admin.py`                  | M4 | 占位   | 图表统计数据包                                        |
| `backend/app/auth/*`                        | M4 | 占位   | JWT 签发+ `require_login`                        |
| `backend/app/models/*`                      | M4 | 占位   | User/Session/Document 表                        |
| `frontend/src/api/rest.js`                  | M4 | 占位   | fetch 封装 + JWT 拦截                              |
| `frontend/src/router/*`                     | M4 | 占位   | 前端路由表                                          |
| `frontend/src/views/login.vue`              | M4 | 占位   | <br />                                         |
| `frontend/src/views/admin.vue`              | M4 | 占位   | 上传/预览/审核                                       |
| `frontend/src/views/charts.vue`             | M4 | 占位   | 四张图                                            |
| `frontend/src/views/history.vue`            | M4 | 占位   | <br />                                         |
| `backend/app/api/chat.py`                   | M5 | 占位   | SSE 传话筒                                        |
| `backend/app/models/message.py`             | M5 | 占位   | Message 表（管理线读）                                |
| `frontend/src/api/sse.js`                   | M5 | 占位   | EventSource 封装                                 |
| `frontend/src/views/chat.vue`               | M5 | 占位   | 问答页打字机                                         |
| `frontend/src/stores/chatStore.js`          | M5 | 占位   | <br />                                         |
| `frontend/src/components/ThinkingPanel.vue` | M5 | 占位   | 思考面板                                           |
| `frontend/src/components/AnswerBubble.vue`  | M5 | 占位   | <br />                                         |
| `backend/app/core/*`                        | M3 | 骨架   | 引擎，禁领域词禁 fastapi；`retrievers.py`(检索首砖) 由 M2 先搭 |
| `backend/app/ingest/*`                      | M2 | ✔ 已建 | parser/chunker/pipeline                        |
| `backend/app/domains/config.py`             | M2 | ✔ 已建 | 领域配置读取                                         |
| `backend/app/domains/goose/*`               | M2 | ✔ 已建 | 鹅知识库 + config.yaml + 样例                        |
| `backend/app/domains/student/*`             | M2 | 占位   | 学生版（可后补）                                       |
| `backend/tests/*`                           | M6 | ✔ 已建 | chunker/parser/pipeline 单测 + 验收脚本              |

> 其他根级共同文件：`frontend/src/main.js` `App.vue`（M4 建骨架即可）；`data/uploads/`(gitignore 内，运行时产生)。

***

## 2. 三条铁律（谁踩谁负责）

1. **`backend/app/core/`** **禁止出现具体领域词**——不许写"鹅/学生"。领域知识只活在 `domains/`。换领域不改引擎。
2. **`backend/app/core/`** **禁止** **`import fastapi`**——引擎不知道自己被谁调用。
3. **一人一文件**——两线各写各的 `api/` 文件、各写各的前端目录；共有地基(main.py/rest.js/路由)建好冻结，改前必群聊。

***

## 3. 数据契约

### 3.1 向量库入库格式（M2 产出 → M3 消费）

```
collection 名：{领域}_kb        → goose_kb / student_kb
chunk id   ：md5(doc_id + 内容)  → 每文档块唯一；跨文档状态隔离
                                    （代价：不同文档含相同文本会各存一份，
                                      已放弃"内容md5→重复上传覆盖"）
text       ：≤600 字 + 相邻块 80 字重叠（阈值/重叠来自 config.yaml）
metadata   ：{
    "title"      : "所属章节标题",
    "doc_id"     : "来源文档id",
    "source"     : "原文件名",
    "ocr_used"   : bool,          # 是否 OCR 提取（暂固定 False，跟踪待导通）
    "status"     : "approved|pending|rejected",
    "created_at" : "ISO时间"
}
```

M3 检索**永远**带过滤 `status == "approved"`。（完整版：M2 章）

### 3.2 引擎出口 `ask_stream`（M3 产出 → M5 消费）

```
async def ask_stream(domain: str, query: str, session_id: str,
                     history: list | None = None, images: list | None = None,
                     attachments: list | None = None) -> AsyncIterator[dict]
  domain      : "goose" | "student"
  query       : 用户原话（质检锚定它，不锚定改写后）
  history     : 前几轮 [{"q":..,"a":..}]，最多 5 轮（Query 理解 + 生成上下文）
  images      : 图片 data URL / 公网 URL 列表；VL 模型转写成文字问题后走文本管线
  attachments : 当轮附件 [{"filename","text"}]；不入知识库只拼进生成上下文
```

### 3.3 七种 SSE 事件（M3 定义，M5 后端转发，前端渲染）

> 主力通道 `POST /api/chat/stream`（fetch 流式，支持图片/附件）；GET 版仅纯文字向后兼容。

| 事件         | data                                                                 | 前端动作                             |
| ---------- | -------------------------------------------------------------------- | -------------------------------- |
| `retrieve` | `{"queries":[..],"hits":[{"title","source","score"}],"vision"}`      | 思考面板：找到什么；`vision=true` 显示"看图提问" |
| `judge`    | `{"relevant","coverage","passed"}`                                   | 面板：绿勾/红叉                         |
| `rewrite`  | `{"attempt","query"}`                                                | 面板：显示新问法                         |
| `clarify`  | `{"question"}`                                                       | 反问气泡：问题模糊，本轮不生成                  |
| `token`    | `{"delta"}`                                                          | 真流式增量 → 打字机                      |
| `done`     | `{"answer","sources","elapsed_ms","user_msg_id","assistant_msg_id"}` | 收尾+存历史（消息 id 供"重新生成"回滚）          |
| `error`    | `{"code","message"}`                                                 | 系统故障提示                           |

> 陷阱：检索不到资料走 `done`（"知识库无法回答"），**不是** `error`；问题模糊走 `clarify`，也**不是** `error`。

### 3.4 错误统一格式（全后端通用）

任何错误返回：`{"code": "...", "message": "..."}`。HTTP 状态：401=没登录/过期，403=登录了但角色不够。

***

## 4. 条线与接口进度

> 未列出的约定不要create——先确认再做。

各模块详情见 dev-handbook 对应章节。本仓库交付的是**可跑骨架**：`main.py` 已含 CORS+health 路由，前端 `vite.config.js` 已把 `/api` 代理到 8000，后端无跨域烦恼。

***

## 5. 后台任务契约（OCR）

- M2 的 `ingest_document` 被 M4 用 `BackgroundTasks` 包（OCR 一页好几秒，不能同步等）。

- M4 前端轮询文档状态：`pending → ready / error`。

- 扫描件判定（已实现）：逐页判断，需同时满足「可提取字数 < 20」**且**「整页被一张 ≥85% 满幅图占据」，才走 PyMuPDF + qwen-vl。（单靠字数会把"图文并茂的数字 PDF"误判成扫描件）

- `ingest_document` 只吃一个文件路径，存 uploads / 写 MySQL Table 由 M4 负责；M2 只负责解析→入库 ChromaDB。

***

## 6. 每周节奏（9/12–9/18）

| 日       | 主题     | 傍晚能见                           |
| ------- | ------ | ------------------------------ |
| 9/11 今晚 | 认领     | 六地各有所主                         |
| D1 9/12 | 环境+对齐  | M1 三条命令跑通；M2 丢切块样例 JSON 到群     |
| D2 9/13 | 各地基    | M4 后端地基+JWT 依赖；M5 假流+打字机       |
| D3 9/14 | 功能日    | M2 OCR / M4 四件套+统计 / M5 面板+存历史 |
| D4 9/15 | 问答主线联调 | 真引擎接入，全链路走通                    |
| D5 9/16 | 管理链路联调 | 上传→审核→图表出数；M6 回归               |
| D6 9/17 | 彩排     | 演示走一遍，列 bug 清单                 |
| D7 9/18 | 冻结     | 只修 P0，M6 出报告                   |

***

## 7. 开局这几步（你就位即做）

1. `git clone` 本仓库，`main` 分支现在就可用。
2. 照 `README.md`「三分钟跑起来」起 MySQL、装依赖、起前后端。
3. 到 `dev-handbook.html` 认领地盘的章节，从它的任务清单第 1 步开始。
4. 你改的文件对应本书 §1 表格里你的行——**别人的文件只读不改**。

