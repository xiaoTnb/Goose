"""节点函数 — 归属 M3。强力读取 domains 配置。

State = 流水线上推的手推车：每个节点吃整辆车的当前状态，
吐"我要往车上加的新货"(dict)。字段契约见 EngineState。
core 铁律：不 import fastapi；不硬编码领域词 —— 模型/阈值/提示词从 yaml 读。

节点清单（M3+ 升级版）：
  vision_transcribe : 图片 → 文字问题（多模态入口，无图不动）
  query_understand  : Query 理解（指代消解 + 意图识别 + 结构化要素抽取）
  contextualize     : 旧版多轮指代消解（保留兼容，不再由主流程调用）
  retrieve          : 找资料（config retrieve.mode 分发 vector/hybrid）
  evaluate          : 质检（整体双指标 + 逐条评分 + 模糊问题识别）
  rewrite           : 带失败史改写
  generate_stream   : 真流式写答案（逐段 yield，含历史/附件上下文）
"""
from __future__ import annotations

import json
import re
from typing import Iterator, Optional, TypedDict

from app.core import retrievers
from app.core.llm import call_llm, call_video_vl, call_vl, stream_llm
from app.core.model_config import resolve_model
from app.domains.config import load_domain

# 引擎拒答路径的标志句（与 generate_stream 拒答文案同口径）：
# 自评时遇到拒答答案直接跳过——没有可核查的断言。
_REFUSAL_MARKERS = ("知识库中暂无", "暂无相关资料")


class EngineState(TypedDict, total=False):
    # —— 进来就有的 ——
    query: str                  # 用户原话，永远不变，质检锚定它
    history: Optional[list]     # 最近 5 轮 [{"q":..,"a":..}]
    domain: str                 # 决定查哪个 collection、读哪套 config
    images: Optional[list]      # 用户图片（data URL / 公网 URL），VL 转写用
    videos: Optional[list]      # 用户视频（百炼可访问的公网 URL），VL 转写用
    attachments: Optional[list] # 用户当轮附件 [{"filename","text"}]，不入库只进上下文
    # —— 各节点中途添货 ——
    active_query: str           # 当轮用哪个问题检索（初始=query，改写后替换）
    hits: Optional[list]        # retrieve 放：检索到的 top_k 块
    relevant: Optional[float]   # judge 放
    coverage: Optional[float]   # judge 放
    passed: Optional[bool]      # judge 放
    hit_scores: Optional[list]  # judge 放：与 hits 逐条对应的相关度
    vague: Optional[bool]       # judge 放：问题是否模糊/含未消解指代
    clarify_question: Optional[str]  # judge 放：vague 时反问用户的话
    attempts: Optional[int]     # 已改写重试了几轮
    last_fail: Optional[str]    # 上次为啥不通过（喂给 rewrite）
    vision_used: Optional[bool] # 本轮是否用了 VL 转写
    contextualized: Optional[bool]  # 本轮是否做了指代消解
    query_profile: Optional[dict]   # Query 理解提取的领域结构化要素
    query_understood: Optional[bool]  # Query 理解是否成功得到合法 JSON
    query_understand_error: Optional[str]  # Query 理解降级原因（不阻断主流程）
    web_used: Optional[bool]    # 本轮是否用了联网搜索兜底（来源走网络）


def vision_transcribe(state: dict) -> dict:
    """多模态入口：图片 + 用户原话 → 自包含的文字问题。

    之后走既有文本管线（检索/质检/生成零改动）——最小侵入的多模态。
    无图不动；模型与提示词从 config 的 vision 段读。
    """
    images = state.get("images") or []
    videos = state.get("videos") or []
    if not images and not videos:
        return {}

    cfg = load_domain(state["domain"])
    prompt = cfg["prompts"]["vision"]

    # 用户的话必须拼进 VL 输入：只发图会被转写成纯图片描述，
    # 丢掉"这是什么/怎么样"的提问意图，检索词就跑偏了。
    # 反过来也要防"只复述用户的话"：图片描述是后续生成的唯一依据，缺了等于没看图。
    question = state["query"] or "（用户未输入文字，请只根据图片内容提出最可能的问法）"
    vl_text = (
        f"{prompt}\n用户的话：{question}\n\n"
        "注意：输出必须先具体描述图片里看到的内容，再接上用户想问的事；"
        "禁止只复述用户的话或只输出提问。"
    )
    model = resolve_model(state["domain"], "vision")
    descriptions: list[str] = []
    if images:
        descriptions.append(call_vl(vl_text, images, model=model).strip())
    for video in videos:
        descriptions.append(call_video_vl(vl_text, video, model=model).strip())
    transcribed = "\n".join(item for item in descriptions if item).strip()

    return {
        "active_query": transcribed or state["query"],
        "vision_used": True,
    }


def query_understand(state: dict) -> dict:
    """统一 Query 理解：补全问题并抽取可复用的结构化领域要素。

    输入优先采用 vision_transcribe 产出的 active_query，并结合最近对话完成
    指代消解。输出的 active_query 专供检索；query_profile 留给判官、生成、
    后续风险分级与检测分流。模型或 JSON 解析失败时安全退回原问法，不阻断问答。
    """
    cfg = load_domain(state["domain"])
    qu_cfg = cfg.get("query_understand") or {}
    if not qu_cfg.get("enable", True):
        return {}

    base_query = (state.get("active_query") or state.get("query") or "").strip()
    history = state.get("history") or []
    hist_text = "\n".join(
        f"问：{h.get('q', '')}\n答：{h.get('a', '')}" for h in history[-5:]
    ) or "（无历史对话）"
    prompt = (cfg.get("prompts") or {}).get("query_understand")
    if not prompt:
        return {
            "active_query": base_query,
            "query_profile": {},
            "query_understood": False,
            "query_understand_error": "缺少 query_understand 提示词",
        }

    try:
        raw = call_llm(
            system=prompt,
            user=(
                f"用户原始问题：{state.get('query', '')}\n\n"
                f"当前待理解问题：{base_query}\n\n"
                f"最近对话：\n{hist_text}\n\n"
                "请输出 Query 理解 JSON："
            ),
            model=resolve_model(state["domain"], "query_understand"),
            thinking=False,
            temperature=0.0,
        )
        parsed = _parse_query_understanding(raw, base_query)
    except Exception as exc:  # Query 理解是增强节点，失败时不能拖垮主问答
        return {
            "active_query": base_query,
            "query_profile": {},
            "query_understood": False,
            "query_understand_error": str(exc)[:200],
        }

    return {
        "active_query": parsed["active_query"],
        "query_profile": parsed["query_profile"],
        "query_understood": parsed["ok"],
        **({"query_understand_error": parsed["error"]} if parsed["error"] else {}),
    }


def _parse_query_understanding(raw: str, fallback_query: str) -> dict:
    """解析包含嵌套 query_profile 的 JSON；失败则保留原检索问法。"""
    try:
        cleaned = (raw or "").strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE)
        start = cleaned.find("{")
        if start < 0:
            raise ValueError("未找到 JSON 对象")
        obj, _ = json.JSONDecoder().raw_decode(cleaned[start:])
        if not isinstance(obj, dict):
            raise ValueError("Query 理解结果不是对象")
        active_query = str(
            obj.get("active_query") or obj.get("normalized_query") or fallback_query
        ).strip()
        profile = obj.get("query_profile") or {}
        if not isinstance(profile, dict):
            raise ValueError("query_profile 不是对象")
        return {
            "active_query": active_query or fallback_query,
            "query_profile": profile,
            "ok": True,
            "error": "",
        }
    except Exception as exc:
        return {
            "active_query": fallback_query,
            "query_profile": {},
            "ok": False,
            "error": str(exc)[:200],
        }


def contextualize(state: dict) -> dict:
    """旧版兼容入口；主流程已由 query_understand 统一完成指代消解。"""
    # 看图节点已经把可见症状与用户意图组成自包含检索词；若再按原始文字
    # 做多轮补全，会丢掉“瘫卧/眼睑/分泌物”等关键信号，导致召回跑偏。
    if state.get("vision_used"):
        return {}

    history = state.get("history") or []
    if not history:
        return {}
    understood = query_understand(state)
    new_query = understood.get("active_query")
    if not new_query or new_query == (state.get("active_query") or state["query"]):
        return {}
    return {"active_query": new_query, "contextualized": True}


def retrieve(state: dict) -> dict:
    """找资料：用当轮问法 active_query 召回 approved 的 top_k 块。
    config retrieve.mode 分发：vector（纯向量）/ hybrid（向量+BM25+可选图谱+RRF）。
    rerank 开启时先宽召回（candidates 条）→ gte-rerank 精排 → 取 top_k。
    """
    cfg = load_domain(state["domain"])
    r = cfg.get("retrieve", {})
    mode = r.get("mode", "vector")
    top_k = r.get("top_k", 3)
    rerank_cfg = r.get("rerank") or {}
    # 宽召回：rerank 开着才多召回（candidates 条），否则维持原 top_k
    recall_k = rerank_cfg.get("candidates", 20) if rerank_cfg.get("enable") else top_k
    kwargs = dict(
        domain=state["domain"],
        top_k=recall_k,
        status=r.get("status", "approved"),   # 永远只拿审核通过的块
    )
    q = state.get("active_query", state["query"])
    if mode == "hybrid":
        hits = retrievers.hybrid_retrieve(q, **kwargs)
    else:
        hits = retrievers.retrieve(q, min_score=0.0, **kwargs)
    if rerank_cfg.get("enable") and hits:
        hits = retrievers.rerank_hits(q, hits, state["domain"], top_n=top_k)
    return {"hits": hits}


def evaluate(state: dict) -> dict:
    """质检：判官读「用户原话 + 找回的块」，输出：
      relevant/coverage : 整体双指标（原行为，阈值判定用）
      hit_scores        : 逐条相关度（弱块由 engine 剔除）
      vague + clarify_question : 问题模糊/含未消解指代 → 反问用户
    锚定 state["query"]（原始问题）。防御性解析：抠 {...} 再 load，
    解析失败退回全 0 分让 passed 必 False，不让链断。
    """
    hits = state.get("hits") or []

    cfg = load_domain(state["domain"])
    j = cfg.get("judge", {})
    prompt = cfg["prompts"]["judge"]

    # 逐条编号喂给判官（条数上限从配置读，默认 6，对齐 top_k）
    max_mats = j.get("max_materials", 6)
    materials = "\n\n".join(f"[{i+1}] {h['text']}" for i, h in enumerate(hits[:max_mats]))

    active_query = state.get("active_query") or state["query"]
    profile = state.get("query_profile") or {}
    raw = call_llm(
        system=prompt,
        user=(
            f"用户原始问题：{state['query']}\n"
            f"规范化检索问题：{active_query}\n"
            f"结构化要素：{json.dumps(profile, ensure_ascii=False)}\n\n"
            f"给定资料：\n{materials or '（没有检索到任何资料）'}"
        ),
        model=resolve_model(state["domain"], "judge"),
        thinking=False,          # 质检关思考，快
        temperature=0.0,         # 质检要稳定输出
    )

    parsed = _parse_judge(raw)

    # 用配置门槛重新算 passed，不信判官自己算的
    rel_th = j.get("relevance_threshold", 0.7)
    cov_th = j.get("coverage_threshold", 0.6)
    relevant, coverage = parsed["relevant"], parsed["coverage"]
    passed = relevant >= rel_th and (hits and coverage >= cov_th)

    return {
        "relevant": relevant,
        "coverage": coverage,
        "passed": passed,
        "hit_scores": parsed["hit_scores"],
        "vague": parsed["vague"],
        "clarify_question": parsed["clarify_question"],
    }


def _parse_judge(raw: str) -> dict:
    """从判官回复里抠 JSON；解析失败退回全 0/False —— 拿不到分数就当
    "不合格"，信号明确且链不断。"""
    fallback = {
        "relevant": 0.0, "coverage": 0.0,
        "hit_scores": [], "vague": False, "clarify_question": "",
    }
    try:
        m = re.search(r"\{.*?\}", raw, re.DOTALL)   # 抠第一对 {...}
        obj = json.loads(m.group(0) if m else raw)
        hit_scores = obj.get("hit_scores") or []
        if not isinstance(hit_scores, list):
            hit_scores = []
        return {
            "relevant": float(obj.get("relevant", 0.0)),
            "coverage": float(obj.get("coverage", 0.0)),
            "hit_scores": [float(s) for s in hit_scores],
            "vague": bool(obj.get("vague", False)),
            "clarify_question": str(obj.get("clarify_question") or "").strip(),
        }
    except Exception:
        return fallback


def rewrite(state: dict) -> dict:
    """带失败历史改写：把原始问题换成更可检索的新问法，并让 AI 换个角度。
    - 只改 active_query（当轮检索问法），query 原话永远不动，留给 judge 锚定。
    - 把"上一轮问法 + 为什么不过(last_fail)"喂给 AI，防止原地复述。
    - temperature 抬到 0.8 让改写发散。thinking 关，快。
    """
    cfg = load_domain(state["domain"])
    rewrite_prompt = cfg["prompts"]["rewrite"]

    # 上一轮的当轮问法（初始为原始 query）与失败原因
    prev_query = state.get("active_query", state["query"])
    last_fail = state.get("last_fail", "判官认为资料不足以完整回答该问题")

    user = (
        f"原始问题：{state['query']}\n"
        f"上一轮问法：{prev_query}\n"
        f"结构化要素：{json.dumps(state.get('query_profile') or {}, ensure_ascii=False)}\n"
        f"上一轮不及格原因：{last_fail}\n\n"
        f"请据此改写一个切入角度不同的新问法："
    )

    new_query = call_llm(
        system=rewrite_prompt,
        user=user,
        model=resolve_model(state["domain"], "judge"),      # rewrite 借用 flash 档
        thinking=False,                  # 关思考，快
        temperature=0.8,                 # 发散，别照抄上轮
    ).strip().strip('"').strip()

    return {"active_query": new_query or state["query"]}


def _build_context(state: dict) -> str:
    """拼 generate 的上下文：最近对话（多轮记忆）+ 用户附件（当轮材料）。"""
    blocks: list[str] = []

    history = state.get("history") or []
    if history:
        hist_text = "\n".join(f"问：{h.get('q', '')}\n答：{h.get('a', '')}" for h in history[-2:])
        blocks.append(f"【最近对话（仅供理解指代，回答仍以资料为准）】\n{hist_text}")

    for att in state.get("attachments") or []:
        filename = att.get("filename", "附件")
        text = (att.get("text") or "").strip()
        if text:
            blocks.append(f"【用户上传附件：{filename}】\n{text}")

    return "\n\n".join(blocks)


def generate_stream(state: dict) -> Iterator[str]:
    """真流式写答案：逐段 yield 正文增量（不再是生成完再切片的假流式）。

    只依据 hits 里的资料 + 用户附件；资料不足就照实说"暂无相关资料"。
    thinking 开着（思考内容走 reasoning_content，不进 yield）。
    """
    hits = state.get("hits") or []
    attachments = [a for a in state.get("attachments") or [] if (a.get("text") or "").strip()]

    # 没有可用资料（库内无 approved 块，或门禁把不相关块全过滤了）且用户也没带附件：
    # 不调 LLM，直接诚实拒答，防止"3"这种无意义输入被硬编成答案。
    # 附件轮豁免：附件本身就是资料，知识库检索空了也能基于附件回答。
    if not hits and not attachments:
        yield "知识库中暂无可回答此问题的资料，请换个问题或补充相关文档。"
        return

    cfg = load_domain(state["domain"])
    prompt = cfg["prompts"]["generate"]

    materials = "\n\n".join(
        f"[{i+1}] 来源{'（网络）' if h.get('origin') == 'web' else ''}：{h.get('source', '')}\n内容：{h['text']}"
        for i, h in enumerate(hits)
    ) or "（知识库中没有直接相关的资料，请依据下方用户附件回答）"
    context = _build_context(state)

    # vision 轮用转写后的自包含问法当"用户问题"：它包含图片内容描述，
    # 生成模型靠它才知道图里有什么（原话"这是什么鹅"没有任何图信息）。
    # 并明确告诉模型：图描述是真实所见，可作为判断依据（不然"只依据资料"会把图信息压掉）。
    if state.get("active_query"):
        user = (
            f"用户原始问题：{state['query']}\n"
            f"规范化问题：{state['active_query']}\n"
            f"结构化要素：{json.dumps(state.get('query_profile') or {}, ensure_ascii=False)}\n\n"
        )
        if state.get("vision_used"):
            user += "（规范化问题中的图片描述是模型对用户图片的真实所见，可作为判断依据）\n\n"
    else:
        user = f"用户问题：{state['query']}\n\n"
    if context:
        user += f"{context}\n\n"
    web_hint = ("（资料来自联网搜索而非本地知识库，请客观转述，留意信息的时效性与权威性。）\n"
                if state.get("web_used") else "")
    user += f"可依据的资料：\n{materials}\n\n{web_hint}请给出回答："

    yield from stream_llm(
        system=prompt,
        user=user,
        model=resolve_model(state["domain"], "generate"),
        thinking=True,        # 生成开思考，要质量
        temperature=0.6,      # 偏稳定
    )


def selfcheck_enabled(state: dict, answer: str) -> bool:
    """自评这一步是否真的会跑（enable 开 + 有正文 + 不是拒答）。

    单独抽成函数是给 engine 用的：引擎要在进入自评前发一个进度事件。
    条件判断若两边各写一套，迟早漂移成"面板说有自评、实际没跑"。
    """
    sc = (load_domain(state["domain"]).get("selfcheck")) or {}
    if not sc.get("enable") or not (answer or "").strip():
        return False
    # 拒答/反问不需要自评（答案本就没有可核查的断言）
    return not any(m in answer for m in _REFUSAL_MARKERS)


def selfcheck(state: dict, answer: str) -> dict:
    """生成后自评（Self-RAG 反思）：答案是否被资料支持 + 关键点是否答到。

    与 judge 的区别：judge 在**生成前**体检资料；selfcheck 在**生成后**体检答案。
    补的是"资料够了但答跑偏/漏点"这类 judge 抓不到的错。

    返回 {"supported": bool, "confidence": float, "missing": [str], "note": str}。
    config selfcheck.enable=false / 回答本身就是拒答 → 跳过，不花 LLM 调用。
    解析失败返回 unknown，不把模型输出异常误记为可信答案。
    """
    if not selfcheck_enabled(state, answer):
        return {}
    cfg = load_domain(state["domain"])
    sc = cfg.get("selfcheck") or {}

    hits = state.get("hits") or []
    materials = "\n\n".join(
        f"[{i+1}] {h['text']}" for i, h in enumerate(hits[: sc.get("max_materials", 6)])
    ) or "（无资料）"

    raw = call_llm(
        system=cfg["prompts"]["selfcheck"],
        user=(
            f"用户原始问题：{state['query']}\n"
            f"规范化问题：{state.get('active_query') or state['query']}\n"
            f"结构化要素：{json.dumps(state.get('query_profile') or {}, ensure_ascii=False)}\n\n"
            f"给定资料：\n{materials}\n\n待核查的回答：\n{answer}"
        ),
        model=resolve_model(state["domain"], "selfcheck"),
        thinking=False,       # 关思考，快
        temperature=0.0,      # 核查要稳定
    )
    return _parse_selfcheck(raw)


def _parse_selfcheck(raw: str) -> dict:
    """解析自评 JSON；失败返回 unknown，并保留 parse_error 供评测统计。"""
    fallback = {
        "supported": None,
        "confidence": None,
        "missing": [],
        "note": "自评结果解析失败",
        "parse_error": True,
    }
    try:
        m = re.search(r"\{.*?\}", raw, re.DOTALL)
        obj = json.loads(m.group(0) if m else raw)
        missing = obj.get("missing") or []
        if not isinstance(missing, list):
            missing = []
        return {
            "supported": bool(obj.get("supported", True)),
            "confidence": float(obj.get("confidence", 0.0) or 0.0),
            "missing": [str(x) for x in missing],
            "note": str(obj.get("note") or "").strip(),
            "parse_error": False,
        }
    except Exception:
        return fallback


def build_sources(state: dict) -> list[dict]:
    """从 hits 组装引用出处（带原文片段供前端展开查看）。"""
    return [
        {
            "title": h.get("title", ""),
            "source": h.get("source", ""),
            "score": h.get("score", 0.0),
            "text": h.get("text", ""),
            "origin": h.get("origin", "kb"),   # kb=知识库 / web=联网搜索（前端据此标"网络"）
        }
        for h in state.get("hits") or []
    ]
