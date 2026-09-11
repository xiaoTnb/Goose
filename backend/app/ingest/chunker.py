"""切块器 — 归属 M2。纯 Python 纯函数：文本 -> 块列表，不碰 DB。
标题分节 + 段落贪心聚合，≤600 字/相邻 80 字重叠。
"""
from __future__ import annotations

MAX_CHARS = 600
OVERLAP = 80


def chunk_text(text: str) -> list[dict]:
    """返回 [{"title", "text"}]。边界：超长段落、空行分隔、无标题。"""
    raise NotImplementedError("M2 实现")