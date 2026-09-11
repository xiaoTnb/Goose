"""检索封装 — 归属 M3。LlamaIndex 把 ChromaDB 包成 retrieve(query)->hits。
永远带过滤 status=="approved"。
"""
from __future__ import annotations


def retrieve(query: str, domain: str, top_k: int = 8) -> list:
    raise NotImplementedError("M3 实现")