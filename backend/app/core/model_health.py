"""模型可用性自动降级 — 归属 M3。

背景：一个模型「免费额度耗尽 / 端点不支持 / 未开通」时，整套问答直接不可用。
      人工去后台换模型既慢，又最容易漏节点 —— selfcheck 这种不起眼的节点，
      报错信息跟 judge/generate 一模一样，改一半就会卡在它身上。

做法：给每个「配置里写死的模型名」挂一条候选链。
      调用返回「不可用」类错误时按链换下一个；成功后记住，后续请求直接用记住的那个，
      不再重复拿同一个死模型去试。
      失败过的模型进冷却名单，冷却到期会自动再试一次 —— 额度是会恢复的，
      一次失败就永久拉黑会让用户之后白白少用一个更合适的模型。

设计取舍：
  - 缓存 key 是 (文本/视觉, 配置里的模型名)，**不是节点名**。
    这样调用方（call_llm/stream_llm/call_vl）完全不用改签名，就能各自独立降级。
  - 纯内存 + 线程锁，进程重启即重置。不落库：自动改配置会让人看不出是谁改的，
    真要持久化应该由管理端显式操作，这里是「保命」不是「改配置」。

不 import fastapi（core 铁律）。
"""
from __future__ import annotations

import threading
import time

# ---- 候选链（按优先级依次尝试）---------------------------------------------
# 选型硬约束：必须能在 DashScope **原生端点**（api/v1）上调用，
# 因为 SDK 的 Generation / MultiModalConversation 走的就是原生端点。
# 只存在于兼容端点（compatible-mode/v1）的模型放进来只会得到 400 url error —— 白白多试一轮。
# 注意不能放 qwen3.8-omni-flash：它只支持多模态调用，当文本模型调 Generation 会
# 400 InvalidParameter，而那不属于"可降级"错误 → 会让 call_llm 直接抛（实测踩过）。
TEXT_CHAIN: list[str] = [
    "qwen-turbo",             # 最便宜档，判官/自评够用
    "qwen-plus",              # 质量档
    "deepseek-v4-flash-0731",
    "deepseek-v4-flash",
]

VISION_CHAIN: list[str] = [
    "qwen3.8-omni-flash",     # 实测原生端点可用的图像理解模型（qwen-vl-* 已全部欠费）
    "qwen-vl-plus",
    "qwen3-vl-flash",
    "qwen-vl-max",
]

# 失败模型的冷却时长。额度耗尽通常是「这个月没了」，但也可能是临时的限流，
# 30 分钟后重试一次是成本与收益的折中（失败调用不计费，代价只是多一次往返）。
_COOLDOWN_SEC = 1800.0

_lock = threading.Lock()
_good: dict[tuple[str, str], str] = {}     # (kind, 配置模型) -> 上次成功的实际模型
_bad: dict[tuple[str, str], float] = {}    # (kind, 模型)      -> 冷却到期时间戳


def _kind(vision: bool) -> str:
    return "vision" if vision else "text"


def candidates(configured: str, *, vision: bool = False) -> list[str]:
    """返回该配置下应依次尝试的模型列表（已剔除冷却中的）。

    configured 排在最前（它是管理端的显式选择，值得优先尊重）；
    但若它上次失败进过冷却，就会被过滤掉，直接落到候选链上。
    """
    with _lock:
        k = _kind(vision)
        chain = VISION_CHAIN if vision else TEXT_CHAIN
        ordered: list[str] = []
        seen: set[str] = set()
        # 上次成功的模型放最前：它是「在这个配置下实测能用」的那个
        for m in (_good.get((k, configured)), configured, *chain):
            if m and m not in seen:
                seen.add(m)
                ordered.append(m)
        now = time.time()
        alive = [m for m in ordered if _bad.get((k, m), 0.0) <= now]
        # 全在冷却时退回完整链：宁可多试错，也不要直接告诉用户「所有模型都不可用」
        return alive or ordered


def mark_good(configured: str, model: str, *, vision: bool = False) -> None:
    """记下「这个配置下 model 跑通了」，后续请求直接用它。

    只在**首次发生切换**时打印 —— 之后每次请求都会走到这里（命中同一份记忆），
    照原样再打一遍会让排查的人以为一直在换模型。
    """
    with _lock:
        k = _kind(vision)
        prev = _good.get((k, configured))
        _good[(k, configured)] = model
        _bad.pop((k, model), None)
        first_switch = prev != model and model != configured
    if first_switch:
        print(f"[model] {configured} 不可用，已自动切换到 {model}")


def mark_bad(configured: str, model: str, *, vision: bool = False, reason: str = "") -> None:
    """把不可用的模型加入冷却名单，并打印还剩哪些候选。"""
    with _lock:
        k = _kind(vision)
        _bad[(k, model)] = time.time() + _COOLDOWN_SEC
        if _good.get((k, configured)) == model:
            _good.pop((k, configured), None)
        chain = VISION_CHAIN if vision else TEXT_CHAIN
        now = time.time()
        rest = [m for m in chain if _bad.get((k, m), 0.0) <= now]
    print(
        f"[warn] 模型 {model} 不可用（{reason or '未知原因'}），已冷却 "
        f"{int(_COOLDOWN_SEC / 60)} 分钟；本链剩余可用候选：{', '.join(rest) or '无'}"
    )


def snapshot() -> dict:
    """当前记忆状态，供诊断/自检查看。"""
    with _lock:
        now = time.time()
        return {
            "good": {f"{k[0]}:{k[1]}": v for k, v in _good.items()},
            "bad": {
                f"{k[0]}:{k[1]}": int(v - now)
                for k, v in _bad.items()
                if v > now
            },
        }


def reset() -> None:
    """清空记忆（自检/测试用）。"""
    with _lock:
        _good.clear()
        _bad.clear()
