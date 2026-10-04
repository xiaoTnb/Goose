"""AI 调用统一出口 — 归属 M3。所有 DashScope 调用走这里。
质量指标：质检/改写关掉"深度思考"(enable_thinking=False)，生成保留。
模型降级：配置的模型不可用时（额度耗尽/端点不支持/未开通）按候选链自动换下一个，
          状态记在 core/model_health.py —— 换一次成功后不再重复试错。
core 铁律：不 import fastapi；模型名从 config 由调用方(m3 nodes)读 yaml 传进来，
这里不读具体领域配置、不硬编码领域词。
"""
from __future__ import annotations

import base64
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Iterator
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import load_dotenv

from app.core import model_health

# 从仓库根(geoAgent).env 读 DASHSCOPE_API_KEY 等
# llm.py 在 backend/app/core/ 下，parents[3] 才是仓库根 geoAgent（实测确认）
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(_PROJECT_ROOT / ".env")

# 可选：自定义服务端点（兼容网关/代理）。不配就走 dashscope 默认地址。
# ⚠ 切勿填 compatible-mode/v1：SDK 的原生 Generation/TextEmbedding 走 base_http_api_url，
#   填兼容端点会让原生调用变成 404。要用兼容端点独有的模型，得另开一条协议通道。
_BASE_URL = os.getenv("DASHSCOPE_BASE_URL", "").strip()
_OMNI_BASE_URL = os.getenv(
    "DASHSCOPE_OMNI_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
).strip().rstrip("/")

# 网络抖动特征（dashscope 底层是 requests，SSL 断连/超时的报错文本里都有这些词）
_NET_ERR_HINTS = ("ssl", "connection", "timeout", "eof")
_DATA_IMAGE_URL_RE = re.compile(r"^data:image/(png|jpe?g|webp|gif|bmp);base64,(.+)$", re.DOTALL)

# 「这个模型本身不可用」的特征 —— 换一个模型就能解决，值得自动降级。
# 刻意不把整个 InvalidParameter 都算进来：参数写错（比如图片格式不对）换模型也没用，
# 那种应该原样抛给用户看到真实原因；只有 "url error" 这个子类才是端点不支持该模型。
_MODEL_DOWN_HINTS = (
    "allocationquota",       # 配额类（FreeTierOnly 免费额度耗尽）
    "freetieronly",
    "free quota exhausted",
    "accessdenied",          # 未开通 / 无权限
    "access_denied",
    "url error",             # 该模型不在原生端点上
    # 模型名不存在 —— 各端点/各时期文案不统一，下面几种都实测见过：
    # 原生端点 400 回 "Model not exist."、兼容端点回 model_not_found / model_not_supported
    "model_not_found",
    "model not found",
    "model not exist",
    "model does not exist",
    "no such model",
    "model_not_supported",
    "model not supported",
)


def _apply_base_url() -> None:
    """每次调用前把 .env 配的端点写给 SDK（模块级全局，惰性 import 后调用）。"""
    if _BASE_URL:
        import dashscope
        dashscope.base_http_api_url = _BASE_URL


def _is_network_error(e: Exception) -> bool:
    msg = str(e).lower()
    return any(h in msg for h in _NET_ERR_HINTS)


def _model_down(code, message) -> bool:
    """判断这次失败是否属于「换模型能解决」。"""
    blob = f"{code} {message}".lower()
    return any(h in blob for h in _MODEL_DOWN_HINTS)


def _with_net_retry(fn):
    """跑一次调用；网络抖动（SSL/超时）重试一次，其余异常原样抛。"""
    try:
        return fn()
    except Exception as e:
        if not _is_network_error(e):
            raise
        return fn()


def _all_down_msg(what: str, tried: list[str], last: str) -> str:
    return f"{what}：候选模型全部不可用（已试 {', '.join(tried) or '无'}）：{last}"


def call_llm(
    system: str,
    user: str,
    *,
    model: str,
    thinking: bool = False,
    temperature: float = 0.7,
) -> str:
    """同步问一次大模型，返回整段文本。

    model       : 模型名（如 qwen-turbo），调用方从 config.yaml 读来传。
                  它只是**首选**：不可用时自动按候选链换（见 model_health）。
    thinking    : 是否开"深度思考"。质检/改写 False(快)，生成 True(质量)
    temperature : 创造性大小，改写略高、质检低
    失败抛 RuntimeError，供上游 ask_stream catch 后吐 error 事件。
    """
    from dashscope import Generation  # 惰性：llm 分组

    _apply_base_url()

    tried: list[str] = []
    last = ""
    for cand in model_health.candidates(model):
        resp = _with_net_retry(lambda c=cand: Generation.call(
            model=c,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            enable_thinking=thinking,
            temperature=temperature,
            result_format="message",
        ))
        if resp.status_code == 200:
            model_health.mark_good(model, cand)
            return resp.output.choices[0].message.content
        code = getattr(resp, "code", "UNKNOWN")
        msg = getattr(resp, "message", "")
        if _model_down(code, msg):
            tried.append(cand)
            model_health.mark_bad(model, cand, reason=str(code))
            last = f"{code} {msg}"
            continue
        raise RuntimeError(f"LLM 调用失败：{code} {msg}")
    raise RuntimeError(_all_down_msg("LLM 调用失败", tried, last))


def rerank(query: str, documents: list[str], *, model: str, top_n: int) -> list[dict]:
    """gte-rerank 精排：query + 候选文本列表 → 按相关度重排取 top_n。

    返回 [{"index": 候选原下标, "score": relevance_score(0~1)}] 降序。
    模型名由调用方从 config 读来（如 gte-rerank-v2）。
    网络抖动重试一次（照 call_llm 模式）；失败抛 RuntimeError。
    注：这里不做模型降级 —— rerank 的调用方已有「失败退回 RRF 排序」的兜底，
        再套一层降级反而会让失败原因变模糊。
    """
    from dashscope import TextReRank  # 惰性：llm 分组

    _apply_base_url()

    resp = _with_net_retry(lambda: TextReRank.call(
        model=model, query=query, documents=documents,
        top_n=top_n, return_documents=False,
    ))
    if resp.status_code != 200:
        raise RuntimeError(
            f"rerank 调用失败：{getattr(resp, 'code', 'UNKNOWN')} "
            f"{getattr(resp, 'message', '')}"
        )
    return [
        {"index": r["index"], "score": float(r["relevance_score"])}
        for r in resp.output.results
    ]


def stream_llm(
    system: str,
    user: str,
    *,
    model: str,
    thinking: bool = True,
    temperature: float = 0.7,
) -> Iterator[str]:
    """流式问一次大模型，逐段 yield 正文增量（真流式，非生成完再切片）。

    参数含义同 call_llm。enable_thinking=True 时思考内容走
    reasoning_content 字段，这里只吐 content，思考过程不外泄。
    单块失败抛 RuntimeError，由 ask_stream 统一转 error 事件。

    降级时机：只在**吐出第一个 chunk 之前**换模型。一旦开始 yield，
    再换模型就会把两个模型的回答拼在一起 —— 宁可报错也不能吐半截再重来。
    """
    from dashscope import Generation  # 惰性：llm 分组

    _apply_base_url()

    def _open(cand: str):
        return Generation.call(
            model=cand,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            stream=True,
            incremental_output=True,   # 增量模式：每块只带新增字
            enable_thinking=thinking,
            temperature=temperature,
            result_format="message",
        )

    tried: list[str] = []
    last = ""
    for cand in model_health.candidates(model):
        try:
            gen = iter(_open(cand))
            first = next(gen, None)
        except Exception as e:
            if _model_down("", str(e)):
                tried.append(cand)
                model_health.mark_bad(model, cand, reason=type(e).__name__)
                last = str(e)
                continue
            if not _is_network_error(e):
                raise
            # 网络抖动：重建流重试一次（此时还没吐过任何字，重建是安全的）
            gen = iter(_open(cand))
            first = next(gen, None)

        if first is None:
            # 空响应：不换模型的话用户会收到一个静默的空回答，比报错更难查
            tried.append(cand)
            model_health.mark_bad(model, cand, reason="流式返回空响应")
            last = "流式返回空响应"
            continue

        if first.status_code != 200:
            code = getattr(first, "code", "UNKNOWN")
            msg = getattr(first, "message", "")
            if _model_down(code, msg):
                tried.append(cand)
                model_health.mark_bad(model, cand, reason=str(code))
                last = f"{code} {msg}"
                continue
            raise RuntimeError(f"LLM 流式调用失败：{code} {msg}")

        # ---- 首个 chunk 正常，从这里开始不再降级 ----
        model_health.mark_good(model, cand)
        delta = first.output.choices[0].message.content or ""
        if delta:
            yield delta
        for resp in gen:
            if resp.status_code != 200:
                raise RuntimeError(
                    f"LLM 流式调用失败：{getattr(resp, 'code', 'UNKNOWN')} "
                    f"{getattr(resp, 'message', '')}"
                )
            delta = resp.output.choices[0].message.content or ""
            if delta:
                yield delta
        return

    raise RuntimeError(_all_down_msg("LLM 流式调用失败", tried, last))


def call_vl(
    prompt: str,
    images: list[str],
    *,
    model: str,
) -> str:
    """多模态一次调用：图片列表 + 指令 → 文本。

    images : data URL（data:image/...;base64,...）或公网 URL 列表
    model  : 视觉模型名（如 qwen3.8-omni-flash），从 config 的 vision 段读来传。
             不可用时自动按**视觉**候选链换（qwen-vl-* 系额度耗尽时的救命通道）。
    用途：把用户图片转写成自包含的文字问题，之后走既有文本管线。
    """
    from dashscope import MultiModalConversation  # 惰性：llm 分组

    _apply_base_url()

    content: list[dict] = [{"image": img} for img in images]
    content.append({"text": prompt})

    tried: list[str] = []
    last = ""
    for cand in model_health.candidates(model, vision=True):
        # 某些兼容端点会错误校验 data:image/...；Omni 使用 DashScope SDK 的
        # file:// 本地文件输入，由 SDK 转成模型可访问的临时资源。
        if cand == "qwen3.8-omni-flash":
            try:
                result = _call_omni_image_vl(prompt, images, model=cand)
            except RuntimeError as exc:
                if not _model_down("HTTP", str(exc)):
                    raise
                tried.append(cand)
                model_health.mark_bad(model, cand, vision=True, reason=str(exc))
                last = str(exc)
                continue
            model_health.mark_good(model, cand, vision=True)
            return result

        resp = _with_net_retry(lambda c=cand: MultiModalConversation.call(
            model=c, messages=[{"role": "user", "content": content}]
        ))
        if resp.status_code == 200:
            model_health.mark_good(model, cand, vision=True)
            # VL 返回的 content 可能是 str，也可能是 list[{text:...}]（同 parser OCR 的兼容处理）
            out = resp.output.choices[0].message.content
            if isinstance(out, str):
                return out
            if isinstance(out, list):
                return "\n".join(
                    item.get("text", "") for item in out if isinstance(item, dict)
                )
            return ""
        code = getattr(resp, "code", "UNKNOWN")
        msg = getattr(resp, "message", "")
        if _model_down(code, msg):
            tried.append(cand)
            model_health.mark_bad(model, cand, vision=True, reason=str(code))
            last = f"{code} {msg}"
            continue
        raise RuntimeError(f"视觉模型调用失败：{code} {msg}")
    raise RuntimeError(_all_down_msg("视觉模型调用失败", tried, last))


def _call_omni_image_vl(prompt: str, images: list[str], *, model: str) -> str:
    """以 SDK 的 file:// 输入调用 Omni，规避兼容端点对 data URL 的误判。"""
    from dashscope import MultiModalConversation

    _apply_base_url()
    with tempfile.TemporaryDirectory(prefix="geoagent-vl-") as directory:
        content = [{"image": _materialize_image_url(image, Path(directory), index)}
                   for index, image in enumerate(images)]
        content.append({"text": prompt})
        resp = _with_net_retry(lambda: MultiModalConversation.call(
            model=model, messages=[{"role": "user", "content": content}]
        ))
    if resp.status_code != 200:
        raise RuntimeError(f"视觉模型调用失败：{resp.code} {resp.message}")
    output = resp.output.choices[0].message.content
    if isinstance(output, str):
        return output
    if isinstance(output, list):
        return "\n".join(item.get("text", "") for item in output if isinstance(item, dict))
    return ""


def _materialize_image_url(image: str, directory: Path, index: int) -> str:
    """将 Data URI 写为临时图片；公网 URL 保持原样。"""
    match = _DATA_IMAGE_URL_RE.match(image.strip())
    if not match:
        return image
    extension = "jpg" if match.group(1).startswith("jp") else match.group(1)
    target = directory / f"image-{index}.{extension}"
    try:
        target.write_bytes(base64.b64decode(match.group(2), validate=True))
    except ValueError as exc:
        raise RuntimeError("视觉模型调用失败：图片 Base64 数据无效") from exc
    return target.resolve().as_uri()


def _response_output_text(data: dict) -> str:
    """兼容 Responses API 的 output_text 快捷字段与标准 output 结构。"""
    text = str(data.get("output_text") or "").strip()
    if text:
        return text
    parts: list[str] = []
    for output in data.get("output") or []:
        for content in output.get("content") or []:
            if content.get("type") == "output_text" and content.get("text"):
                parts.append(str(content["text"]))
    text = "\n".join(parts).strip()
    if text:
        return text
    raise RuntimeError("视觉模型调用失败：Responses API 未返回文本内容")


def call_video_vl(prompt: str, video_url: str, *, model: str) -> str:
    """调用 Responses API 理解一段可公开访问的视频并返回文本转写。"""
    api_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("视觉模型调用失败：未配置 DASHSCOPE_API_KEY")
    if not _OMNI_BASE_URL:
        raise RuntimeError("视觉模型调用失败：未配置 DASHSCOPE_OMNI_BASE_URL")

    payload = {
        "model": model,
        "input": [{
            "role": "user",
            "content": [
                {"type": "input_text", "text": prompt},
                {"type": "input_video", "video_url": video_url},
            ],
        }],
    }
    request = Request(
        f"{_OMNI_BASE_URL}/responses",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=180) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"视觉模型调用失败：HTTP {exc.code} {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"视觉模型调用失败：网络连接失败：{exc.reason}") from exc

    return _response_output_text(data)
