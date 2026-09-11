"""SSE 传话筒 /api/chat/stream — 归属：M5 问答线（全项目核心端点）。

D1 先用假流（见 dev-handbook M5 章代码），D4 换 M3 的 ask_stream。
六种事件照 CONTRACT §3.3 表转发，不做加工。
"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/api/chat", tags=["问答"])