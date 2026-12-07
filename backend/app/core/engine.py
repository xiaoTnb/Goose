"""引擎出口 — 归属 M3。组装节点 + 评审→改写重试环，对外只给 ask_stream。

契约：CONTRACT §3.2/§3.3。不用 LangGraph（见 docs/m3-engine-guide.html §11），
手写 for 循环搭环。不 import fastapi、不硬编码领域词（阈值/提示词/model 全部从 domains 配置读）。

开发循环（M3+ 升级版）：
  [图片] → vision 转写 → Query 理解（指代消解 + 结构化抽取）
  → retrieve（vector/hybrid）→ judge
      ├ 模糊问题 → clarify 反问，本轮结束（不硬答）
      ├ 未过 → rewrite →（改写后再 retrieve，最多 max_rewrites 次）
      └ 过了 → 弱块剔除 → generate 真流式 → token → done
事件类型见 CONTRACT §3.3：retrieve / judge / rewrite / clarify / token / done / error。
（M7 增加 selfcheck 事件：生成后自评不达标时补发一条，供前端提示"部分回答"。）
"""
from __future__ import annotations

import time
from typing import AsyncIterator, Optional

from app.core import nodes
from app.core.web_search import DEFAULT_TIMEOUT_S, search_web
from app.domains.config import load_domain


def _fail_reason(state: dict, cfg: dict) -> str:
    """judge 没过时，根据双指标构造'失败病历'，喂给下一轮 rewrite，让它换个角度。"""
    j = cfg["judge"]
    rel, cov = state["relevant"], state["coverage"]
    if rel is not None and rel < j["relevance_threshold"]:
        return f"资料与问题相关性不足（relevant={rel:.2f}<{j['relevance_threshold']}）"
    return f"资料覆盖面不足（coverage={cov:.2f}<{j['coverage_threshold']}）"


def _filter_weak_hits(state: dict, cfg: dict) -> list[dict]:
    """judge 逐条打分低的块剔除，不进 generate（弱资料宁可不用）。

    判官只给前 max_materials 条打分：
      - 头部有留下的 → 尾部未打分的块保守保留（打分器没覆盖到，不该替它判死刑）
      - 头部**全挂** → 尾部一并丢弃，返回 []（generate 走诚实拒答）
        头 6 条都不相关，排在后面、分数更低的尾部不可能相关；留着只会让
        generate 误以为"有资料"而硬答——库外题被答成内容的根因就在这里。
    """
    hits = state.get("hits") or []
    scores = state.get("hit_scores") or []
    if not scores:
        return hits
    min_hit = cfg["judge"].get("min_hit_score", 0.4)
    kept = [h for h, s in zip(hits, scores) if s >= min_hit]
    if not kept:
        return []
    kept.extend(hits[len(scores):])          # 没打分的尾部保留（仅当头部有留存时）
    return kept


async def ask_stream(
    domain: str,
    query: str,
    session_id: str,
    history: Optional[list] = None,
    images: Optional[list] = None,
    videos: Optional[list] = None,
    attachments: Optional[list] = None,
    last_clarified: bool = False,
) -> AsyncIterator[dict]:
    """七种事件流，见 CONTRACT §3.3。

    history       : 最近几轮 [{"q":..,"a":..}]，做指代消解 + 生成上下文
    images        : 用户图片（data URL/公网 URL），VL 转写后走文本管线
    videos        : 用户视频（百炼可访问的公网 URL），VL 转写后走文本管线
    attachments   : 当轮附件 [{"filename","text"}]，不入库只拼进生成上下文
    last_clarified: 上一轮是否刚反问过（是 → 本轮再模糊也不反问，尽力回答，防死循环）
    """
    cfg = load_domain(domain)
    max_rw = cfg["judge"]["max_rewrites"]
    started = time.perf_counter()

    # —— 初始化手推车：query 永远保留原话，active_query 当轮检索用 ——
    state: dict = {
        "query": query,
        "history": history or [],
        "domain": domain,
        "active_query": query,
        "attempts": 0,
        "images": images or [],
        "videos": videos or [],
        "attachments": attachments or [],
        "last_clarified": last_clarified,
    }
    has_attachments = bool(state["attachments"])

    try:
        # ============ 前置：多模态转写 + Query 理解 ============
        # 这两个节点各含一次模型调用（VL / 文本模型），耗时以秒计。以前它们不发任何事件，
        # 前端那几秒只能挂着预置的"正在检索知识库"——面板与真实节点对不上的主因之一。
        if state["images"] or state["videos"]:
            label = "看视频" if state["videos"] else "看图"
            detail = "正在识别视频画面和声音" if state["videos"] else "正在识别图片内容"
            yield {"type": "stage", "name": "vision", "label": label, "detail": detail}
        state.update(nodes.vision_transcribe(state))    # 有图才走，一次 VL 调用
        yield {"type": "stage", "name": "query_understand", "label": "理解",
               "detail": "正在补全问题并提取领域要素"}
        state.update(nodes.query_understand(state))     # 每轮执行；失败安全退回原检索问法

        # ============ 评审 → 改写 → 重试 环 ============
        for _ in range(max_rw + 1):            # 最多 3 次改写，最差 3+1 轮判
            # 1. retrieve
            state.update(nodes.retrieve(state))
            hits = state.get("hits") or []
            yield {
                "type": "retrieve",
                "queries": [state["active_query"]],
                "original_query": state["query"],
                "hits": [{"title": h.get("title", ""), "source": h.get("source", ""), "score": h.get("score", 0.0)} for h in hits],
                "vision": bool(state.get("vision_used")),
                "query_profile": state.get("query_profile") or {},
                "attachments_used": has_attachments,
            }

            # 1.4 附件轮：资料由用户亲自提供，质检/改写环节整个跳过，直接生成
            if has_attachments:
                break

            # 1.5 空检索短路：库内一律没有 approved 资料，改写再多轮也造不出数据，
            #   直接出环去 generate 走"暂无相关资料"诚实拒答，省掉最多 3 轮 judge/rewrite 的 LLM 调用。
            if not hits:
                break

            # 2. judge
            state.update(nodes.evaluate(state))

            # 2.5 模糊问题 → 反问用户（只反问一次：上轮刚问过就不再问，
            #     带着现有资料走"部分覆盖"生成，避免反问死循环）
            if state.get("vague"):
                if cfg["judge"].get("clarify", True) and not state.get("last_clarified"):
                    related = [
                        {"title": h.get("title", ""), "text": (h.get("text") or "")[:150]}
                        for h in hits[:2]
                    ]
                    yield {
                        "type": "clarify",
                        "question": state.get("clarify_question") or "您的问题有点模糊，能补充一下具体想了解的内容吗？",
                        "related": related,       # 反问也带上知识库最接近的线索，不空手
                    }
                    return
                break                          # 已反问过一次，尽力回答

            passed = state["passed"]
            hit_scores = state.get("hit_scores") or []
            if passed:                          # 及格 → 剔除弱块 → 出环去生成
                before = len(hits)
                state["hits"] = _filter_weak_hits(state, cfg)
                yield {
                    "type": "judge",
                    "relevant": state["relevant"],
                    "coverage": state["coverage"],
                    "passed": True,
                    "hit_scores": hit_scores,
                    "dropped": before - len(state["hits"]),   # 被剔除的弱块数
                    "will_rewrite": False,          # 前端据此决定要不要画"改述"节点
                }
                break

            # 3. 弱块全被剔除 → 库里没有能用的资料，直接出环。
            #    为什么提前到这里（而不是只在上限处剔）：
            #    hybrid 的 BM25 通道没有绝对下限（它把最高分归一化成 1.0，永远"有结果"），
            #    库外问题照样召回满 top_k 条垃圾 → "空检索短路"永不触发 →
            #    白白跑满 max_rewrites 轮 judge+rewrite（实测 11 个思考步骤、十几秒）才掉到联网。
            #    改写的目的只是"换个角度找资料"，一份都不达标说明资料根本不在库里，
            #    再改写 N 轮也造不出来 —— 早退，把时间还给用户。
            kept = _filter_weak_hits(state, cfg)
            if not kept:
                state["hits"] = []                 # 空 → 走联网兜底 / 诚实拒答
                yield {
                    "type": "judge",
                    "relevant": state["relevant"],
                    "coverage": state["coverage"],
                    "passed": False,
                    "hit_scores": hit_scores,
                    "dropped": len(hits),          # 全数剔除，前端会显示"剔除 N 条弱资料"
                    "will_rewrite": False,         # 剔光了，改写也找不到资料，直接出环
                }
                break

            # 会不会真的改写？到上限就不再改写、直接出环。
            # 前端以前只看 passed 就画"改述"节点，于是这两条「不改写」的路径
            # 会在面板上留下一个引擎从未执行的幽灵节点 —— 所以把决定权交回引擎。
            will_rewrite = state["attempts"] < max_rw
            yield {
                "type": "judge",
                "relevant": state["relevant"],
                "coverage": state["coverage"],
                "passed": False,
                "hit_scores": hit_scores,
                "dropped": 0,
                "will_rewrite": will_rewrite,
            }

            # 3.5 到上限仍不过 → 剔一遍弱块再出环。
            #     这一步是关键：判定不通过时 hits 还是原始召回，若直接出环，
            #     generate 会看到满屏"资料"而硬答无关问题。
            if not will_rewrite:
                state["hits"] = kept
                break

            # 4. 否则：记病历 → 改写 → 回到环首，attempts+1
            state["last_fail"] = _fail_reason(state, cfg)
            state.update(nodes.rewrite(state))
            state["attempts"] += 1
            yield {
                "type": "rewrite",
                "query": state["active_query"],
                "attempt": state["attempts"],
            }

        # ============ 联网搜索兜底：知识库没命中（且无附件）→ 搜 web 补资料 ============
        # 触发：retrieve.web_search.enable 开 + 检索为空 + 本轮无附件。
        # 有附件时附件本身就是资料（generate 已豁免），不必联网。
        web_cfg = cfg.get("retrieve", {}).get("web_search") or {}
        if web_cfg.get("enable") and not state.get("hits") and not has_attachments:
            q = state.get("active_query") or state["query"]
            web_timeout = float(web_cfg.get("timeout_s", DEFAULT_TIMEOUT_S))
            # timeout_ms 交给前端：联网期间没有别的进度可显示，前端拿它做倒计时，
            # 别让用户对着"正在联网搜索"干等（实测一次干等了 30 秒）。
            yield {"type": "web_search", "status": "searching", "query": q,
                   "timeout_ms": int(web_timeout * 1000)}
            web_hits = search_web(q, max_results=int(web_cfg.get("max_results", 5)),
                                  timeout_s=web_timeout)
            if web_hits is None:
                # 超时：不静默降级成"无结果"，明确告诉用户这一轮为什么没答案
                yield {"type": "web_search", "status": "timeout"}
            elif web_hits:
                state["hits"] = web_hits
                state["web_used"] = True
                yield {
                    "type": "web_search",
                    "status": "done",
                    "hits": [{"title": h.get("title", ""), "source": h.get("source", ""), "score": h.get("score", 0.0)} for h in web_hits],
                }
            else:
                yield {"type": "web_search", "status": "none"}

        # ============ 出环收尾：generate 真流式 → token → done ============
        yield {"type": "stage", "name": "generate", "label": "生成",
               "detail": "正在组织回答"}
        answer_parts: list[str] = []
        for delta in nodes.generate_stream(state):
            answer_parts.append(delta)
            yield {"type": "token", "delta": delta}     # 真增量，逐段吐出
        answer = "".join(answer_parts)

        # ============ 生成后自评（Self-RAG 反思）：核查答案是否被资料支持 ============
        # 与环内 judge（生成前体检资料）互补：这里体检"已生成的答案"。
        # 不达标不重跑（首 token 已吐、重跑代价高），改为附一句"部分回答"提示，
        # 结果随 done 事件带给前端与落库，供看板统计。
        # 提示门槛：supported=false 才提醒（confidence 作为展示信息一并带给前端）。
        # 不用 confidence 单独触发——supported 已是综合判断，二次阈值易误伤；
        # min_confidence 留给看板/评测做"低置信度占比"统计用。
        selfcheck: dict = {}
        if nodes.selfcheck_enabled(state, answer):
            # 自评是一次完整的 LLM 往返，位置在「最后一个 token」之后、「done」之前。
            # 这段以前完全静默，前端只会表现为"答案已经打完，却还显示输出中"——
            # 先补一个 stage 事件，让面板明明白白显示正在自评。
            yield {"type": "stage", "name": "selfcheck", "label": "自评",
                   "detail": "正在核查答案是否有资料支持"}
            # 自评是"锦上添花"：它失败绝不能连累已经生成的答案。
            # 外层 try 会把它变成 error 事件，前端随即把整段回答换成错误提示 ——
            # 实测踩过一次：几十个 token 已经发出去，用户最后只看到"引擎处理失败"。
            try:
                selfcheck = nodes.selfcheck(state, answer)
            except Exception as e:  # noqa: BLE001
                print(f"[warn] 自评失败已跳过（不影响答案）：{e}")
                selfcheck = {}
            # 无论达标与否都回一次结果：前端与落库都靠它把"正在自评"这一步收尾，
            # 否则回看时会留下一条永远停在"正在核查…"的进行时步骤。
            if selfcheck:
                yield {"type": "selfcheck", **selfcheck}

        yield {
            "type": "done",
            "answer": answer,
            "sources": nodes.build_sources(state),
            "selfcheck": selfcheck,
            "query_profile": state.get("query_profile") or {},
            # 本轮答案为联网兜底（前端据此显式提示"来自网络、谨慎辨别"）
            "web_used": bool(state.get("web_used")),
            "saved": True,                      # 历史已存（真实持久化在 M5 外层做）
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }

    except Exception as exc:                    # 只在这种"系统坏了"时吐 error
        yield {"type": "error", "message": f"引擎处理失败：{exc}"}
