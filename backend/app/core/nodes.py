"""四个节点函数 — 归属 M3。labs/04、05 迁移过来，强制读取 domains 配置。
"""
from __future__ import annotations


def retrieve(state: dict) -> dict:
    raise NotImplementedError("M3：找资料")


def evaluate(state: dict) -> dict:
    raise NotImplementedError("M3：质检,读原文打分")


def rewrite(state: dict) -> dict:
    raise NotImplementedError("M3：带失败历史改写")


def generate(state: dict) -> dict:
    raise NotImplementedError("M3：流式写答案")