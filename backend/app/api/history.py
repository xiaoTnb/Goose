"""会话列表 / 回看 — 归属：M4 管理线（只读问答线建的 Message 表）。

Message 表结构由问答线 D2 发到群里，你只写 SQL 读它，别替他改表。
"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/api/history", tags=["历史"])