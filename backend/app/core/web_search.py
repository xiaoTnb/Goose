"""联网搜索 — Tavily。知识库检索不足时的兜底，把网络结果转成 hits 结构喂给生成。

设计原则（core 铁律：不 import fastapi、不硬编码领域词）：
  - 优雅降级：.env 未配 TAVILY_API_KEY → 返回 []（联网搜索静默禁用）；
    调用失败（限额/网络）→ 返回 []（不拖垮主流程，退回原诚实拒答）。
  - **总时长超时**：timeout_s 是整体 wall-clock 上限，不是单次读超时。
    requests 的 timeout=(connect, read) 只约束"相邻两次数据到达的间隔"——
    Tavily 慢速流式返回时每个 chunk 都落在间隔内，总耗时会远超预期
    （实测一次联网跑了 30 秒，前端面板只能干等一行"正在联网搜索"），
    所以这里改用 urllib3.Timeout(total=) 卡总时长。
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
DEFAULT_TIMEOUT_S = 12.0        # 总时长上限：超过就放弃联网，退回诚实拒答


def search_web(query: str, max_results: int = 5,
               timeout_s: float = DEFAULT_TIMEOUT_S) -> list[dict] | None:
    """联网搜索：query → Tavily → 结构化结果列表。

    三态返回，让调用方能区分"真的没结果"和"等超时了"：
      None  —— 超时（调用方显式告诉用户"联网超时"，不再静默降级成拒答）
      []    —— 未配 key / 调用失败 / 确实搜不到
      [...] —— 命中，每项 {title, source, text, score, origin:"web", url}

    score 取 Tavily 相关度（0~1），与知识库 hit 的 score 同口径，前端可直接展示。
    """
    key = os.getenv("TAVILY_API_KEY", "").strip()
    if not key:
        return []

    import requests               # 惰性：避免顶层 import 拖慢冷启动
    import urllib3

    payload = {
        "api_key": key,
        "query": query,
        "search_depth": "basic",       # basic 够用：要的是摘要，不是整页抓取
        "max_results": max_results,
        "include_answer": False,       # 不让 Tavily 代生成答案，答案交给 generate
        "include_raw_content": False,  # 不要整页原文，摘要即可（省 token）
    }
    timeout = urllib3.Timeout(connect=5.0, total=float(timeout_s))
    try:
        resp = requests.post(_TAVILY_URL, json=payload, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
    except (requests.exceptions.Timeout, urllib3.exceptions.TimeoutError):
        print(f"[warn] 联网搜索超时（总时长 >{timeout_s}s），本轮改走诚实拒答")
        return None
    except Exception as e:  # noqa: BLE001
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
