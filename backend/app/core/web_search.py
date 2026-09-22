"""联网搜索 — Tavily。知识库检索不足时的兜底，把网络结果转成 hits 结构喂给生成。

设计原则（core 铁律：不 import fastapi、不硬编码领域词）：
  - 优雅降级：.env 未配 TAVILY_API_KEY → 返回 []（联网搜索静默禁用）；
    调用失败（超时/限额/网络）→ 返回 []（不拖垮主流程，退回原诚实拒答）。
  - 返回结构与 retrievers 的 hit 一致（title/source/text/score），
    额外带 origin="web" 与 url，供 generate 引用、前端区分「知识库/网络」来源。
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# 从仓库根(geoAgent).env 读 TAVILY_API_KEY。本文件在 backend/app/core/ 下，
# parents[3] 才是仓库根 geoAgent（与 llm.py / signed.py 同口径）。
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(_PROJECT_ROOT / ".env")

_TAVILY_URL = "https://api.tavily.com/search"
_TIMEOUT = 15                      # 联网搜索稍慢，给足超时，超了就退回拒答


def search_web(query: str, max_results: int = 5) -> list[dict]:
    """联网搜索：query → Tavily → 结构化结果列表。未配 key / 失败 → []。

    返回每项：{title, source(url), text, score, origin:"web", url}
    score 取 Tavily 相关度（0~1），与知识库 hit 的 score 同口径，前端可直接展示。
    """
    key = os.getenv("TAVILY_API_KEY", "").strip()
    if not key:
        return []

    import requests  # 惰性：dashscope 依赖已带 requests，避免顶层 import 拖慢冷启动

    payload = {
        "api_key": key,
        "query": query,
        "search_depth": "basic",       # basic 够用：要的是摘要，不是整页抓取
        "max_results": max_results,
        "include_answer": False,       # 不让 Tavily 代生成答案，答案交给 generate
        "include_raw_content": False,  # 不要整页原文，摘要即可（省 token）
    }
    try:
        resp = requests.post(_TAVILY_URL, json=payload, timeout=_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        print(f"[warn] 联网搜索失败，退回知识库拒答：{e}")
        return []

    out: list[dict] = []
    for r in data.get("results") or []:
        text = (r.get("content") or "").strip()
        if not text:
            continue
        url = r.get("url") or ""
        out.append({
            "title": r.get("title") or "",
            "source": url,
            "text": text,
            "score": round(float(r.get("score") or 0.0), 4),
            "origin": "web",
            "url": url,
        })
    return out
