"""文档 四件套（上传/列表/预览/审核）— 归属：M4 管理线。

调 M2 的四个函数（backend/app/ingest/pipeline.py）挂成网址。
OCR 文档走 FastAPI BackgroundTasks 异步处理，前端轮询状态。
"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/api/documents", tags=["文档"])