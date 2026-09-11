"""geoAgent 后端入口 — 归属：M4 管理线（全队共用地基，D2 后冻结）。

职责：
  1. 挂载全部路由
  2. CORS 中间件（开发期允许 localhost，第一天就配好，别删）
  3. （D2 由你在 lifespan 里补 create_all 建表）
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, chat, documents, history, admin

app = FastAPI(title="geoAgent 校园智能问答")

# ===== CORS：前端 5173 调后端 8000 必须配 =====
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ===== 路由：一人一文件 =====
app.include_router(auth.router)        # 管理线
app.include_router(documents.router)   # 管理线
app.include_router(history.router)     # 管理线
app.include_router(admin.router)       # 管理线
app.include_router(chat.router)        # 问答线


@app.get("/api/health")
def health():
    return {"status": "ok"}