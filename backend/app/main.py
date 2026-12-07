"""geoAgent 后端入口 — 归属：M4 管理线（全队共用地基，D2 后冻结）。

职责：
  1. 挂载全部路由
  2. CORS 中间件（开发期允许 localhost，第一天就配好，别删）
  3. lifespan 里启动建表（依赖 models/common.py 的地基）
"""
from __future__ import annotations

from contextlib import asynccontextmanager
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, chat, documents, history, admin, evaluation, model_settings
from app.models import common
from app.models import message  # 确保 messages 表注册进 Base.metadata，启动时 create_all
from app.models import chat_asset  # 同上：chat_assets 表（聊天图片/附件持久化）
from app.models import user, document  # users / documents 表（M6 认证 + 文档登记簿）
from app.models import session_meta  # session_metas：会话自定义标题（重命名）
from app.models import feedback  # message_feedbacks：👍/👎（评测闭环入口）
from app.models.common import Base, engine

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时建表（MySQL 必须先在 docker 里起来）。没连上只警告、不崩，方便本地调试。
    try:
        Base.metadata.create_all(bind=engine)
    except Exception as e:  # D1 可能还没起 MySQL，不让它挡住 uvicorn
        print(f"[warn] 建表失败（MySQL 是否已启动？）：{e}")
    # 轻量迁移：create_all 只建新表不加列，messages.domain（M6 看板）手动补
    try:
        from sqlalchemy import text
        with engine.begin() as conn:
            try:
                conn.execute(text("ALTER TABLE messages ADD COLUMN domain VARCHAR(32) NULL"))
            except Exception:
                pass  # 列已存在（重复启动）
            # 存量消息全是 goose 域（前端此前写死 goose），回填让看板有数据
            conn.execute(text("UPDATE messages SET domain = 'goose' WHERE domain IS NULL"))
    except Exception as e:
        print(f"[warn] messages.domain 迁移跳过：{e}")
    # 轻量迁移 2：messages.user_id（会话隔离）——存量消息归属记 NULL（匿名）
    try:
        from sqlalchemy import text
        with engine.begin() as conn:
            try:
                conn.execute(text("ALTER TABLE messages ADD COLUMN user_id INT NULL"))
            except Exception:
                pass  # 列已存在
            conn.execute(text("CREATE INDEX ix_messages_user_id ON messages (user_id)"))
    except Exception as e:
        print(f"[warn] messages.user_id 迁移跳过：{e}")
    # 轻量迁移 3：messages.selfcheck（M7 生成后自评）+ 评测表新增列
    try:
        from sqlalchemy import text
        with engine.begin() as conn:
            for ddl in (
                "ALTER TABLE messages ADD COLUMN selfcheck TEXT NULL",
                "ALTER TABLE evaluation_runs ADD COLUMN support_rate FLOAT NULL",
                "ALTER TABLE evaluation_runs ADD COLUMN avg_confidence FLOAT NULL",
                "ALTER TABLE evaluation_runs ADD COLUMN kb_question_total INT NULL",
                "ALTER TABLE evaluation_runs ADD COLUMN answer_score FLOAT NULL",
                "ALTER TABLE evaluation_runs ADD COLUMN answer_pass_rate FLOAT NULL",
                "ALTER TABLE evaluation_runs ADD COLUMN selfcheck_parse_error_rate FLOAT NULL",
                "ALTER TABLE evaluation_details ADD COLUMN selfcheck JSON NULL",
                "ALTER TABLE evaluation_details ADD COLUMN answer_score FLOAT NULL",
                "ALTER TABLE evaluation_details ADD COLUMN answer_missing JSON NULL",
                "ALTER TABLE evaluation_details ADD COLUMN answer_forbidden JSON NULL",
            ):
                try:
                    conn.execute(text(ddl))
                except Exception:
                    pass  # 列已存在（重复启动）
    except Exception as e:
        print(f"[warn] M7 自评字段迁移跳过：{e}")
    # 轻量迁移 4：M8 —— 用户禁用 + 知识库双开关（上传≠入库）
    #   users.is_active        禁用开关（登录与取票两处都拦）
    #   documents.ingested     **存量默认 1**：改造前上传的文档块已在 Chroma 里，
    #                          标成已入库，审核通过时只翻状态、不重复写块
    #   documents.searchable   检索开关（维度二）
    #   documents.need_review  提交时快照的域级策略（维度一）
    try:
        from sqlalchemy import text
        with engine.begin() as conn:
            for ddl in (
                "ALTER TABLE users ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT 1",
                "ALTER TABLE documents ADD COLUMN ingested BOOLEAN NOT NULL DEFAULT 1",
                "ALTER TABLE documents ADD COLUMN searchable BOOLEAN NOT NULL DEFAULT 1",
                "ALTER TABLE documents ADD COLUMN need_review BOOLEAN NOT NULL DEFAULT 1",
                "ALTER TABLE documents ADD COLUMN uploader_id INT NULL",
                "ALTER TABLE documents ADD COLUMN uploader_name VARCHAR(32) NULL",
                "ALTER TABLE documents ADD COLUMN error TEXT NULL",
                "ALTER TABLE documents ADD COLUMN ingested_at DATETIME NULL",
            ):
                try:
                    conn.execute(text(ddl))
                except Exception:
                    pass  # 列已存在（重复启动）
            try:
                conn.execute(text("CREATE INDEX ix_documents_uploader_id ON documents (uploader_id)"))
            except Exception:
                pass
    except Exception as e:
        print(f"[warn] M8 双开关/禁用字段迁移跳过：{e}")
    yield


app = FastAPI(title="geoAgent 校园智能问答", lifespan=lifespan)

# ===== 上传文件：签名 URL 门禁（/uploads/chat/xxx.jpg?t=exp.sig）=====
# 不再裸挂 StaticFiles（任何人都能枚举 URL 看图）。出站 URL 由 chat.py 用
# core/signed.sign_url 签发；这里只认签名，路径解析防穿越后回文件。
from pathlib import Path  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi import Query, Request  # noqa: E402

from app.core import signed  # noqa: E402

_UPLOADS_DIR = Path(__file__).resolve().parents[1] / "uploads"
_UPLOADS_DIR.mkdir(exist_ok=True)


@app.get("/uploads/{rel_path:path}")
async def serve_upload(rel_path: str, t: str = Query(""), request: Request = None):
    from fastapi import HTTPException
    url_path = f"/uploads/{rel_path}"
    if not signed.verify(url_path, t):
        raise HTTPException(status_code=404, detail="文件不存在或链接已失效")
    root = _UPLOADS_DIR.resolve()
    target = (root / rel_path).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise HTTPException(status_code=404, detail="文件不存在或链接已失效")
    return FileResponse(target)


# ===== CORS：前端 5173 调后端 8000 必须配 =====
# 允许来源从 .env 的 CORS_ORIGINS 读（逗号分隔）。没配退回本地开发默认并警告，
# 换域名 / 上生产只改 .env，不动代码。
_cors_env = os.getenv("CORS_ORIGINS", "")
_cors_origins = [o.strip() for o in _cors_env.split(",") if o.strip()]
if not _cors_origins:
    _cors_origins = ["http://localhost:5173", "http://127.0.0.1:5173"]
    print("[warn] 未配置 CORS_ORIGINS，仅放行本地开发前端（部署前请在 .env 配置）")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ===== 路由：一人一文件 =====
app.include_router(auth.router)        # 管理线
app.include_router(documents.router)   # 管理线
app.include_router(history.router)     # 管理线
app.include_router(admin.router)       # 管理线
app.include_router(evaluation.router)  # 管理线（评测报告）
app.include_router(chat.router)        # 问答线
app.include_router(model_settings.router)  # 模型配置（M9）


@app.get("/api/health")
def health():
    return {"status": "ok"}
