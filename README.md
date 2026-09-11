# geoAgent · 校园智能问答系统

一周冲刺版。人话版施工手册见 `docs/contracts/CONTRACT.md`（谁写哪些文件、接口怎么定），
完整版手册在 `docs/dev-handbook/`（拉到本仓库一并看）。

## 三分钟跑起来

前置：装好 [Python 3.13](https://www.python.org/downloads/)、[uv](https://docs.astral.sh/uv/)、
[Node 20+](https://nodejs.org/)、[Docker Desktop](https://www.docker.com/products/docker-desktop/)。

所有命令在**仓库根目录**执行。

```bash
# 1) 起本地 MySQL（第一次会拉镜像，耐心等，等完再看下一句）
docker compose -f docker-compose.dev.yml up -d

# 2) 后端：复制环境变量模板并填真实 key，然后装依赖、起服务
cp .env.example .env          # Windows: copy .env.example .env
cd backend
uv sync
uv run uvicorn app.main:app --reload --port 8000

# 3) 前端：开一个新终端
cd frontend
npm install
npm run dev
```

### 看到什么算成功
- 后端：浏览器开 <http://localhost:8000/docs> 出现接口文档页 —— ✅
- 前端：浏览器开 <http://localhost:5173> 出现页面 —— ✅
- 数据库：`docker compose -f docker-compose.dev.yml ps` 里 mysql 状态是 `Up` —— ✅

> 容器 `Up` ≠ 数据库就绪，MySQL 内部还要初始化十几秒。起完 etc 若后端连库报错，等 10 秒重跑。

## 每天开工
```bash
docker compose -f docker-compose.dev.yml up -d   # 起 MySQL（关机重启后）
# 后端终端：backend 下 uv run uvicorn app.main:app --reload
# 前端终端：frontend 下 npm run dev
```

## 谁写哪些文件
见 [docs/contracts/CONTRACT.md](docs/contracts/CONTRACT.md)，核心铁律：
1. `app/core/` 禁止出现具体领域词（不许写"鹅"），只读 domains 的知识。
2. `app/core/` 禁止 `import fastapi`——引擎不知道自己被谁调用。
3. 一人一文件，两条业务线各写各的 `api/` 文件、各写各的前端目录。