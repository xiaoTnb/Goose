"""引擎出口 — 归属 M3。组装 LangGraph 流程图，对外只给 ask_stream。

契约：CONTRACT §3.2。禁止 import fastapi、禁止领域词。
"""
from __future__ import annotations

from typing import AsyncIterator, Optional


async def ask_stream(
    domain: str,
    query: str,
    session_id: str,
    history: Optional[list] = None,
) -> AsyncIterator[dict]:
    """返回六种事件流（retrieve/judge/rewrite/token/done/error），见 CONTRACT §3.3。"""
    raise NotImplementedError("M3 认领后实现")
    yield  # pragma: no cover