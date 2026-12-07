"""黄金集评测逻辑 — 归属 M6+评测。

同步跑（与 engine 流水线对齐，但不吐 SSE）。
- 对每题：vision 转写（有图）→ Query 理解 → 检索 → 判定（未过则改写重试）→ 生成
- 不强制吃 chunks 上限：candidates 条宽召回，再走 rerank
- 计算四个指标：
    Hit Rate@5   top5 召回里出现至少一块标题含 expect_source_keywords
    MRR          第一个相关块的排位的倒数（召回 0 个 → 0）
    拒答正确率   absent 题答案命中拒答正则（多措辞，见 _REFUSAL_PATTERNS）即算对
    答案要点覆盖率：新题库使用 expect_answer_required / forbidden 逐点评分；
                 旧题库的 expect_answer_contains 仍按兼容的 OR 语义统计 kw_hit，
                 同时输出 answer_score 供更严格的评测使用。

**刻意不接联网搜索**：引擎(engine.ask_stream)在知识库无命中时会走 Tavily 联网兜底，
评测不接 —— 评测要量的是「知识库本身」的检索与作答质量，混进网络结果就不是这个数了。
因此线上与评测的口径差异必须清楚，别混着解读：
  - 线上：absent 题会被联网兜底接管，用户通常**看不到**拒答
  - 评测：absent 题必然走到拒答，量的是「知识库覆盖边界划得准不准」
  换言之 refusal_accuracy 是**离线口径**，不代表线上用户遇到拒答的比例。
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Optional

import yaml

from app.core import nodes
from app.domains.config import load_domain


_EVALSET_PATH = Path(__file__).resolve().parents[2] / "tests" / "evalset" / "golden.yaml"
# 引擎拒答路径的识别 —— 用正则而不是固定字符串。
# 原白名单 ("知识库中暂无", "暂无相关资料") 太窄：模型换个说法就漏判成"没拒答"，
# 拒答正确率虚低。实测 4 种常见措辞里只有 1 种能命中（"知识库中没有相关资料"漏判）。
# 判据放宽到「知识库/资料 + 否定词 + 相关」的组合，原白名单仍是其子集。
_REFUSAL_PATTERNS = (
    re.compile(r"知识库[中里]?\s*(暂无|没有|不含|未收录|未找到|找不到|无)"),
    re.compile(r"(暂无|没有|未|找不到|缺乏)(找到|发现)?\s*(相关|对应|匹配)(资料|内容|信息|答案|文档)"),
    re.compile(r"(无法|不能)(回答|解答|答复)(此|该|这个)?问题"),
    re.compile(r"(超出|不在)(知识库|资料|文档)(的)?(范围|覆盖)"),
)


def load_evalset(path: Path | None = None) -> list[dict]:
    """读黄金题库 yaml，返回 [{id, type, question, expect_answer_contains, expect_source_keywords, history?}, ...]"""
    p = Path(path) if path else _EVALSET_PATH
    with open(p, encoding="utf-8") as f:
        items = yaml.safe_load(f) or []
    for it in items:
        it["id"] = int(it["id"])
    return items


# ---------- 评分小工具 ----------

def _has_refusal(answer: str) -> bool:
    """答案是否触发引擎的拒答路径（多措辞正则匹配）。"""
    a = answer or ""
    return any(p.search(a) for p in _REFUSAL_PATTERNS)


def _match_one(text: str, kw: str) -> bool:
    """单个期望词的命中判定。kw 以 "re:" 开头时按正则匹配。

    为什么必须支持正则：数字类考点（"三只" / "28~30℃" / "70天"）用子串匹配
    两头不讨好 —— 写短了会假阳性（"三" 命中 "三十只"，把答错的判成对），
    写全了会假阴性（"七到八月龄" 匹配不到 "七至八月龄"）。
    正则能同时表达"这个数字 + 这个单位/范围"，是数字类期望词唯一可靠的做法。
    """
    if kw.startswith("re:"):
        try:
            return re.search(kw[3:], text or "") is not None
        except re.error:                 # 题库正则写错不该让整轮评测崩掉
            return False
    return kw in (text or "")


def _hit_top5(titles: list[str], keywords: list[str]) -> bool:
    """top-5 召回里有没有相关块（标题命中任一期望词，支持 re: 正则）。"""
    if not keywords:
        return False
    for t in titles[:5]:
        if any(_match_one(t, k) for k in keywords):
            return True
    return False


def _first_relevant_rank(titles: list[str], keywords: list[str]) -> int:
    """第一个相关块的 1-based 排位；无则 0（用于 MRR=1/0）。"""
    if not keywords:
        return 0
    for i, t in enumerate(titles):
        if any(_match_one(t, k) for k in keywords):
            return i + 1
    return 0


def _kw_matched(answer: str, keywords: list[str]) -> list[str]:
    """答案实际命中了哪些期望词（用于明细回看；同样支持 re: 正则）。"""
    if not keywords:
        return []
    return [k for k in keywords if _match_one(answer, k)]


def _score_answer(answer: str, item: dict) -> dict:
    """按必答点/禁止点评分，同时兼容旧版 expect_answer_contains。"""
    required = item.get("expect_answer_required")
    forbidden = item.get("expect_answer_forbidden") or []
    legacy = item.get("expect_answer_contains") or []
    if required is None:
        # 旧题库没有拆分必答点时保留原有 OR 判定，避免历史成绩口径突然变化。
        matched = _kw_matched(answer, legacy)
        return {
            "matched": matched,
            "missing": [],
            "forbidden": _kw_matched(answer, forbidden),
            "score": 1.0 if matched else (0.0 if legacy else None),
            "passed": (bool(matched) if legacy else None) and not _kw_matched(answer, forbidden),
        }
    required = required or []
    matched = _kw_matched(answer, required)
    missing = [k for k in required if k not in matched]
    forbidden_hit = _kw_matched(answer, forbidden)
    score = (len(matched) / len(required)) if required else 1.0
    return {
        "matched": matched,
        "missing": missing,
        "forbidden": forbidden_hit,
        "score": round(score, 4),
        "passed": not missing and not forbidden_hit,
    }


# ---------- 单题跑分 ----------

def _filter_weak_hits(state: dict, cfg: dict) -> list[dict]:
    """与 engine._filter_weak_hits 同语义：剔除 judge 打低分的块（避免弱资料进生成）。

    头部全挂 → 返回 []（尾部一并丢弃）。库外题能否正确拒答取决于这里——
    评测口径必须与线上完全一致，否则跑出来的分不能代表线上表现。
    """
    hits = state.get("hits") or []
    scores = state.get("hit_scores") or []
    if not scores:
        return hits
    min_hit = cfg["judge"].get("min_hit_score", 0.4)
    kept = [h for h, s in zip(hits, scores) if s >= min_hit]
    if not kept:
        return []
    kept.extend(hits[len(scores):])          # 尾部未评分的块保留（仅当头部有留存时）
    return kept


def _fail_reason(state: dict, cfg: dict) -> str:
    """构造"病历"喂给下轮 rewrite，让它换个角度。与 engine._fail_reason 同语义。"""
    j = cfg["judge"]
    rel, cov = state.get("relevant") or 0.0, state.get("coverage") or 0.0
    if rel is not None and rel < j["relevance_threshold"]:
        return f"资料与问题相关性不足（relevant={rel:.2f}<{j['relevance_threshold']}）"
    return f"资料覆盖面不足（coverage={cov:.2f}<{j['coverage_threshold']}）"


def _collect_answer(generator) -> str:
    """同步版本：把 generate_stream() 的迭代器拼成完整字符串（评测不需要逐 token）。"""
    parts: list[str] = []
    for delta in generator:
        parts.append(delta)
    return "".join(parts)


def run_one(domain: str, item: dict) -> dict:
    """跑单道题，返回评测明细 dict。

    流程与 engine.ask_stream 等价：vision/query_understand → retrieve → judge → 改写重试 → generate
    不同点：不吐 SSE、不发 done/error 事件、直接拼完整 answer。
    """
    question = item["question"]
    history = item.get("history") or []
    cfg = load_domain(domain)
    max_rw = cfg["judge"]["max_rewrites"]
    started = time.perf_counter()

    state: dict = {
        "query": question,
        "history": history,
        "domain": domain,
        "active_query": question,
        "attempts": 0,
        "images": [],
        "attachments": [],
        "last_clarified": False,
    }
    state.update(nodes.vision_transcribe(state))
    state.update(nodes.query_understand(state))

    final_judge: dict = {}
    for _ in range(max_rw + 1):
        state.update(nodes.retrieve(state))
        hits = state.get("hits") or []
        if not hits:
            final_judge = {"relevant": 0.0, "coverage": 0.0, "passed": False, "hit_scores": []}
            break
        state.update(nodes.evaluate(state))
        final_judge = {
            "relevant": state.get("relevant"),
            "coverage": state.get("coverage"),
            "passed": state.get("passed"),
            "hit_scores": state.get("hit_scores") or [],
        }
        if state.get("vague"):
            break
        if state.get("passed"):
            state["hits"] = _filter_weak_hits(state, cfg)
            break

        # 与 engine 对齐：弱块全被剔除 → 库里没有可用资料，立刻出环。
        # engine 已把这一步提前到「每轮判定之后」（BM25 通道没有绝对下限，
        # 库外题照样召回满 top_k 条垃圾，会白跑满 max_rewrites 轮）。
        # 评测必须同步早退，否则 attempts / loop_dist 不再反映线上表现 ——
        # 而这两个指标正是「线上到底改写了几个来回」的唯一观测口。
        kept = _filter_weak_hits(state, cfg)
        if not kept:
            state["hits"] = []
            break
        if state["attempts"] >= max_rw:
            state["hits"] = kept
            break
        state["last_fail"] = _fail_reason(state, cfg)
        state.update(nodes.rewrite(state))
        state["attempts"] += 1

    answer = _collect_answer(nodes.generate_stream(state))
    elapsed_ms = int((time.perf_counter() - started) * 1000)

    # 生成后自评（与线上 engine 同口径）：评测也要量"答案被资料支持"的比例
    selfcheck: dict = {}
    if (cfg.get("selfcheck") or {}).get("enable"):
        try:
            selfcheck = nodes.selfcheck(state, answer)
        except Exception as e:                 # 自评失败不拖垮整题：视作未评
            selfcheck = {"supported": None, "error": str(e)[:200]}

    # ---- 对照题库期望打分 ----
    titles = [h.get("title", "") for h in state.get("hits") or []]
    sk = item.get("expect_source_keywords") or []
    kw = item.get("expect_answer_contains") or []

    hit5 = _hit_top5(titles, sk)
    rank = _first_relevant_rank(titles, sk)
    refused = _has_refusal(answer)

    # 拒答评判：absent 题该被拒 = 正确；非 absent 题若被拒 = 不算错（库确实没答案的常态）
    if item["type"] == "absent":
        refused_ok = refused
    else:
        refused_ok = None

    answer_eval = _score_answer(answer, item)
    matched = answer_eval["matched"]
    # 旧字段保持原含义；新题目使用 required/forbidden 的严格通过判定。
    kw_hit = answer_eval["passed"] if item.get("expect_answer_required") is not None else (
        bool(matched) if kw else None
    )

    return {
        "id": item["id"],
        "type": item["type"],
        "question": question,
        "answer": answer,
        "sources": [
            {"title": h.get("title", ""), "source": h.get("source", ""), "score": h.get("score", 0.0)}
            for h in state.get("hits") or []
        ],
        "hit_at_5": hit5,
        "first_relevant_rank": rank,
        "refused": refused,
        "refused_ok": refused_ok,
        "kw_matched": matched,
        "kw_hit": kw_hit,
        "answer_score": answer_eval["score"],
        "answer_missing": answer_eval["missing"],
        "answer_forbidden": answer_eval["forbidden"],
        "judge": final_judge,
        "selfcheck": selfcheck,
        "query_profile": state.get("query_profile") or {},
        "attempts": state.get("attempts", 0),
        "elapsed_ms": elapsed_ms,
    }


# ---------- 聚合指标 ----------

def aggregate(results: list[dict], total_by_type: dict[str, int] | None = None) -> dict:
    """聚合一次跑分的总指标（看板要看的四个数）+ 按类型分布 + 循环次数分布。"""
    if not results:
        return {"total": 0}

    n = len(results)

    # 检索指标只统计知识库内题目；库外题单独看拒答质量，避免混淆两个目标。
    kb_results = [r for r in results if r.get("type") != "absent"]
    kb_n = len(kb_results)
    hit5_count = sum(1 for r in kb_results if r["hit_at_5"])
    recips = [1.0 / r["first_relevant_rank"] for r in kb_results if r["first_relevant_rank"] > 0]
    mrr = sum(recips) / kb_n if kb_n else 0.0

    # 拒答正确率：只对 absent 题统计
    if total_by_type is None:
        total_by_type = {}
        for r in results:
            total_by_type[r["type"]] = total_by_type.get(r["type"], 0) + 1
    absent_total = total_by_type.get("absent", 0)
    absent_correct = sum(1 for r in results if r["type"] == "absent" and r["refused_ok"])
    refusal_acc = (absent_correct / absent_total) if absent_total else None

    # 关键字命中率：只对非 absent 且题库给了期望词的题统计
    kw_pool = [r for r in results if r["kw_hit"] is not None]
    kw_total = len(kw_pool)
    kw_hit = sum(1 for r in kw_pool if r["kw_hit"])
    kw_rate = (kw_hit / kw_total) if kw_total else None
    answer_scores = [r["answer_score"] for r in results
                     if isinstance(r.get("answer_score"), (int, float))]
    answer_pass_pool = [r for r in results if r.get("kw_hit") is not None]
    answer_pass_rate = (sum(1 for r in answer_pass_pool if r["kw_hit"]) /
                        len(answer_pass_pool)) if answer_pass_pool else None

    # 按类型分布
    by_type: dict[str, dict] = {}
    for r in results:
        b = by_type.setdefault(r["type"], {"total": 0, "hit5": 0, "kw_hit": 0, "kw_total": 0,
                                             "answer_score_sum": 0.0, "answer_score_total": 0})
        b["total"] += 1
        if r["hit_at_5"]:
            b["hit5"] += 1
        if r["kw_hit"] is not None:
            b["kw_total"] += 1
            if r["kw_hit"]:
                b["kw_hit"] += 1
        if isinstance(r.get("answer_score"), (int, float)):
            b["answer_score_sum"] += r["answer_score"]
            b["answer_score_total"] += 1

    # 循环次数分布
    loop_dist: dict[int, int] = {}
    for r in results:
        a = r.get("attempts", 0)
        loop_dist[a] = loop_dist.get(a, 0) + 1

    avg_ms = sum(r.get("elapsed_ms", 0) for r in results) / n if n else 0

    # 答案支持率：自评 supported=true 的题占比（只统计评过的题）
    sc_pool = [r for r in results
               if isinstance(r.get("selfcheck"), dict)
               and r["selfcheck"].get("supported") is not None]
    sc_total = len(sc_pool)
    sc_ok = sum(1 for r in sc_pool if r["selfcheck"].get("supported"))
    support_rate = (sc_ok / sc_total) if sc_total else None
    sc_parse_errors = sum(1 for r in results if (r.get("selfcheck") or {}).get("parse_error"))
    # 平均置信度（对齐 PDF "答案置信度 >0.65" 的可验收口径）
    confs = [r["selfcheck"].get("confidence") for r in sc_pool
             if isinstance(r["selfcheck"].get("confidence"), (int, float))]
    avg_conf = (sum(confs) / len(confs)) if confs else None

    return {
        "total": n,
        "hit_rate_at_5": round(hit5_count / kb_n, 4) if kb_n else 0.0,
        "kb_question_total": kb_n,
        "mrr": round(mrr, 4),
        "refusal_accuracy": round(refusal_acc, 4) if refusal_acc is not None else None,
        "kw_hit_rate": round(kw_rate, 4) if kw_rate is not None else None,
        "answer_score": round(sum(answer_scores) / len(answer_scores), 4) if answer_scores else None,
        "answer_pass_rate": round(answer_pass_rate, 4) if answer_pass_rate is not None else None,
        "support_rate": round(support_rate, 4) if support_rate is not None else None,
        "selfcheck_parse_error_rate": round(sc_parse_errors / n, 4) if n else 0.0,
        "avg_confidence": round(avg_conf, 4) if avg_conf is not None else None,
        "avg_elapsed_ms": int(avg_ms),
        "by_type": by_type,
        "loop_dist": {str(k): v for k, v in sorted(loop_dist.items())},
    }
