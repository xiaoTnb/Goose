"""检索器 — core 引擎的检索入口（M2 先搭一个可用的雏形）。

遵守 core 铁律：不 import fastapi；不硬编码领域词 —— collection 名、
检索参数都从 domains/{domain}/config.yaml 读（core 读配置，不写配置）。
复用 app.ingest.pipeline 的向量库助手（_embed/_client/_collection）。

两种模式（config retrieve.mode 决定，nodes.retrieve 分发）：
  vector : 纯向量余弦（原行为，acceptance.py 依赖它）
  hybrid : 向量 + BM25（jieba 分词）+ 可选知识图谱多路召回 → RRF 融合
           向量补语义、BM25 补关键词/专有名词、图谱补实体关系证据。
"""
from __future__ import annotations

import re

from app.core.model_config import resolve_model
from app.core.knowledge_graph import search_graph
from app.domains.config import load_domain
from app.ingest.pipeline import _client, _collection, _embed

# RRF 融合常数：业界常用 60，rank 越靠前贡献越大（1/(k+rank)）
RRF_K = 60

# 判断 token 是否"有检索意义"：至少含一个中日韩字符或字母。
# 纯数字/纯标点（如 "3"、"？"）不算 —— 防止"3"这种无意义输入靠 BM25 矮子拔将军。
_CJK_OR_ALPHA = re.compile(r"[\u4e00-\u9fffA-Za-z]")

# 中文虚词表：这些词在**几乎任何**文档里都能匹配上，留着只会让 BM25 把库外问题
# 召回成一堆垃圾（实测："jev模型是干嘛的能干嘛呢" 靠"是/能/干嘛"命中了满 top_k 条），
# 进而让引擎的"空检索短路"失效、白跑满 max_rewrites 轮 judge+rewrite。
# 注意：只过滤虚词，实体词（哪怕单字，如"鹅"）必须保留 —— 那正是我们要找的东西。
_STOPWORDS: frozenset = frozenset("""
是 的 了 和 与 或 有 在 为 对 从 到 把 被 让 给 能 会 要 就 都 也 还 又 很 太 更 最 而 及 等 着 过
什么 怎么 怎样 怎么样 如何 为何 为什么 哪些 哪个 哪里 多少 多大 多久 干嘛 干什么 干啥
呢 吗 吧 啊 呀 哦 嗯 么 我 你 他 她 它 咱 我们 你们 他们
这 那 这个 那个 这些 那些 这里 那里 一下 一个 一些 一点 可以 需要 应该 能不能 有没有
请问 告诉 介绍 说明 情况 方面 问题 时候 现在 具体 一般 大概 主要 相关 关于 以及 还有
""".split())


def retrieve(query: str, domain: str = "goose", top_k: int = 3,
             status: str = "approved", min_score: float = 0.0) -> list[dict]:
    """问题 → 向量化 → 与库里每块算余弦 → 返回相似度最高的 top_k 块。

    永远只召回 status=approved 的块：pending/rejected 对引擎不可见
    （审核门禁在数据层的体现，和入库侧的 status 呼应）。

    min_score：绝对相似度下限（门禁）。score 低于它视为"与问题无关"，
    直接排除，避免"3"这种无意义输入矮子拔将军。默认 0.0 表示不过滤
    （兼容旧行为），具体值由 domains/*/config.yaml 的 retrieve.min_score 决定。

    返回值按相关度降序（distance 升序）排列，每项含 title/source/text/score。
    score = 1 - 余弦距离，越高越相关，约在 [0,1]。
    """
    cfg = load_domain(domain)
    if min_score <= 0:
        min_score = cfg.get("retrieve", {}).get("min_score", 0.0)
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

    # 去重：库内块数 < top_k 时 Chroma 会重复返回同一块。
    # 按 (title, score) 判同一条命中，只保留第一次出现的（序即相关度降序）。
    seen: set[tuple] = set()
    deduped = []
    for it in items:
        key = (it["title"], it["score"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(it)

    # 绝对相似度门禁：score 低于 min_score 的块视为与问题无关，剔除。
    # 保证"3"这种无意义输入搜不到任何可答资料 → 返回 [] → 引擎判"暂无资料"。
    filtered = [it for it in deduped if it["score"] >= min_score]
    return filtered


def _tokenize(text: str) -> list[str]:
    """jieba 分词 + 意义过滤。中文 BM25 的前置步骤。

    过滤两层：
      ① 纯数字/标点（"3"、"？"）—— 无检索意义；
      ② 中文虚词（"是/什么/怎么/能"）—— 它们在任何文档里都能匹配，
         留着会让 BM25 对**库外问题**也召回满 top_k 条垃圾，噪声直达 judge。
    实体词（含单字，如"鹅"）一律保留。
    """
    import jieba  # 惰性：llm 分组

    tokens = jieba.lcut(text.lower())
    return [
        t for t in tokens
        if t.strip() and _CJK_OR_ALPHA.search(t) and t not in _STOPWORDS
    ]


# 已注册领域词典的域（jieba.add_word 幂等，但每域只跑一次省重复开销）
_DOMAIN_WORDS_LOADED: set[str] = set()


def _load_domain_words(domain: str) -> None:
    """把领域关键词注册进 jieba（每域一次）。

    默认词典会把领域词切碎（'鹅瘟疫苗' → '鹅/瘟疫/苗'），BM25 通道等于白瞎；
    词表由 domains/*/config.yaml 的 retrieve.keywords 提供——core 只读配置，
    不硬编码领域词（铁律）。
    """
    if domain in _DOMAIN_WORDS_LOADED:
        return
    import jieba

    for w in (load_domain(domain).get("retrieve", {}).get("keywords") or []):
        jieba.add_word(w)
    _DOMAIN_WORDS_LOADED.add(domain)


def _approved_chunks(domain: str, status: str) -> list[dict]:
    """拉取该领域全部（默认 approved）块，供内存建 BM25 索引。

    不做缓存：校园库量级（几百块）建索引毫秒级，且免去
    "审核翻案后缓存过期"的一致性坑。量大再上带失效机制的缓存。
    """
    col = _collection(domain, _client())
    got = col.get(where={"status": status}, include=["documents", "metadatas"])
    chunks = []
    for i in range(len(got["ids"])):
        chunks.append({
            "title": got["metadatas"][i]["title"],
            "source": got["metadatas"][i]["source"],
            "text": got["documents"][i],
        })
    return chunks


def bm25_retrieve(query: str, domain: str = "goose", top_k: int = 3,
                  status: str = "approved") -> list[dict]:
    """BM25 通道：关键词精确匹配召回。返回按 BM25 分降序，score 归一化到 [0,1]。"""
    _load_domain_words(domain)           # 领域词先进词典，query 和语料都按它切
    tokens = _tokenize(query)
    if not tokens:                       # 无意义 token（纯数字/标点）→ 该通道直接空
        return []
    chunks = _approved_chunks(domain, status)
    if not chunks:
        return []

    from rank_bm25 import BM25Okapi      # 惰性：llm 分组

    corpus = [_tokenize(c["text"]) for c in chunks]
    corpus = [toks if toks else ["∅"] for toks in corpus]   # 空文档占位，BM25 不吃空列表
    bm25 = BM25Okapi(corpus)
    scores = bm25.get_scores(tokens)

    ranked = sorted(range(len(chunks)), key=lambda i: scores[i], reverse=True)
    top = [i for i in ranked if scores[i] > 0][:top_k]
    if not top:
        return []
    mx = max(scores[i] for i in top) or 1.0
    return [
        {**chunks[i], "score": round(float(scores[i] / mx), 4)}
        for i in top
    ]


def rrf_fuse(channel_a: list[dict], channel_b: list[dict], top_k: int) -> list[dict]:
    """Reciprocal Rank Fusion：按块内容(text)对齐两路排名，融合分 = Σ 1/(k+rank)。

    只用排名不用原始分 —— 向量分和 BM25 分量纲不同，RRF 天然免疫。
    """
    fused: dict[str, dict] = {}
    for channel in (channel_a, channel_b):
        for rank, it in enumerate(channel):
            key = it["text"]
            entry = fused.setdefault(key, {**it, "score": 0.0})
            entry["score"] += 1.0 / (RRF_K + rank + 1)
    ranked = sorted(fused.values(), key=lambda x: x["score"], reverse=True)
    return [{**it, "score": round(it["score"], 4)} for it in ranked[:top_k]]


def rrf_fuse_many(channels: list[list[dict]], top_k: int) -> list[dict]:
    """多通道 RRF；向量、BM25、图谱均使用同一排名融合契约。"""
    fused: dict[str, dict] = {}
    for channel in channels:
        for rank, item in enumerate(channel):
            key = item["text"]
            entry = fused.setdefault(key, {**item, "score": 0.0})
            entry["score"] += 1.0 / (RRF_K + rank + 1)
            names = entry.setdefault("channels", [])
            channel_name = item.get("channel", "text")
            if channel_name not in names:
                names.append(channel_name)
    ranked = sorted(fused.values(), key=lambda item: item["score"], reverse=True)
    return [{**item, "score": round(item["score"], 4)} for item in ranked[:top_k]]


def hybrid_retrieve(query: str, domain: str = "goose", top_k: int = 3,
                    status: str = "approved") -> list[dict]:
    """混合检索：向量、BM25、可选知识图谱多路召回 → RRF 融合取 top_k。

    向量分低于 min_score 的块不进向量通道，但可能经 BM25 通道回来 ——
    这正是混合检索的价值：专有名词/编号类 query 向量分往往压线，
    关键词通道能救回来。两路都空 → 返回 []（诚实拒答路径不变）。
    """
    cfg = load_domain(domain)
    r = cfg.get("retrieve", {})
    min_score = r.get("min_score", 0.0)

    vec_hits = retrieve(query, domain=domain, top_k=top_k,
                        status=status, min_score=min_score)
    bm_hits = bm25_retrieve(query, domain=domain, top_k=top_k, status=status)
    graph_hits = search_graph(query, domain=domain, top_k=top_k)
    for item in vec_hits:
        item.setdefault("channel", "vector")
    for item in bm_hits:
        item.setdefault("channel", "bm25")
    return rrf_fuse_many([vec_hits, bm_hits, graph_hits], top_k)


def rerank_hits(query: str, hits: list[dict], domain: str, top_n: int) -> list[dict]:
    """gte-rerank 精排：把宽召回的候选交给重排模型，按相关度取 top_n。

    score 替换为 relevance_score（0~1 连续，语义同"与 query 的相关度"，
    judge 的 min_hit_score 过滤逻辑天然兼容）。
    config retrieve.rerank.enable=false 或调用失败 → 原样返回 hits
    （精排是增强层，不挡主流程；调用方负责宽召回 candidates 条进来）。
    """
    cfg = load_domain(domain)
    rr = cfg.get("retrieve", {}).get("rerank") or {}
    if not rr.get("enable") or not hits:
        return hits
    try:
        from app.core import llm

        ranked = llm.rerank(query, [h["text"] for h in hits],
                            model=resolve_model(domain, "rerank"), top_n=top_n)
    except Exception as e:
        print(f"[warn] rerank 失败，退回 RRF 排序：{e}")
        return hits
    out = []
    for r in ranked:
        idx = r["index"]
        if 0 <= idx < len(hits):
            out.append({**hits[idx], "score": round(r["score"], 4)})
    return out or hits
