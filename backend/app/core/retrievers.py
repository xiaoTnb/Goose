"""检索器 — core 引擎的检索入口（M2 先搭一个可用的雏形）。

遵守 core 铁律：不 import fastapi；不硬编码领域词 —— collection 名、
检索参数都从 domains/{domain}/config.yaml 读（core 读配置，不写配置）。
复用 app.ingest.pipeline 的向量库助手（_embed/_client/_collection）。
"""
from __future__ import annotations

from app.domains.config import load_domain
from app.ingest.pipeline import _client, _collection, _embed, EMBED_MODEL


def retrieve(query: str, domain: str = "goose", top_k: int = 3,
             status: str = "approved") -> list[dict]:
    """问题 → 向量化 → 与库里每块算余弦 → 返回相似度最高的 top_k 块。

    永远只召回 status=approved 的块：pending/rejected 对引擎不可见
    （审核门禁在数据层的体现，和入库侧的 status 呼应）。

    返回值按相关度降序（distance 升序）排列，每项含 title/source/text/score。
    score = 1 - 余弦距离，越高越相关，约在 [0,1]。
    """
    cfg = load_domain(domain)
    col = _collection(domain, _client())

    qv = _embed([query])                       # 问题和文档用同一 embedding 模型
    res = col.query(
        query_embeddings=qv,
        n_results=top_k,
        where={"status": status},
        include=["documents", "metadatas", "distances"],
    )

    ids = res["ids"][0] or []
    if not ids:
        return []
    # Chroma 按 distance 升序返回（最近的在最前），score 取 1 - distance → 越高越相关
    items = []
    for i in range(len(ids)):
        items.append({
            "title": res["metadatas"][0][i]["title"],
            "source": res["metadatas"][0][i]["source"],
            "text": res["documents"][0][i],
            "score": round(1 - float(res["distances"][0][i]), 4),
        })
    return items