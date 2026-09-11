"""AI 调用统一出口 — 归属 M3。所有 DashScope 调用走这里。
质量指标：质检/改写关掉"深度思考"(enable_thinking=False)，生成保留。
"""
from __future__ import annotations


def call_llm(system: str, user: str, *, thinking: bool = False, stream: bool = False, temperature: float = 0.7):
    raise NotImplementedError("M3 实现")