"""运行期模型配置解析 — 归属 M9。给 core 引擎在每次调用时读「生效模型名」。

三层优先级：DB(node_model_settings 表) > yaml(domains/{domain}/config.yaml) > 代码默认。

为什么独立成 core 模块：
  - 引擎各节点（nodes.py / retrievers.py）每次调用前都要拿到「当前生效的模型名」，
    之前只读 yaml，导致 M9 后台改模型名落库后引擎仍用 yaml —— 功能形同虚设。
  - api/model_settings.py 属于 fastapi 层，core 铁律禁止 import fastapi，
    所以把解析逻辑下沉到 core，两边共用同一份真相。

DB 读取：
  - 每次调用现读（短会话用完即关），保证后台改动「下一次提问即生效」，无需重启。
  - 读失败（MySQL 未起/抖动）不抛错，回落 yaml/默认 —— 引擎不因配置查询而崩。

温度：**刻意不在此统一解析**。各节点温度是逐调用点调校的稳定性参数
  （质检/自评=0 保证 JSON 稳定、改写=0.8 保证发散、生成=0.6 偏稳定），
  用一个「节点级温度」覆盖会打乱这些调校，故本模块只解析模型名，温度仍由调用点写死。
"""
from __future__ import annotations

from app.domains.config import load_domain
from app.models.common import SessionLocal
from app.models.model_setting import NodeModelSetting

# 节点 → (默认模型名)。rerank 在 yaml 里嵌在 retrieve.rerank 下，路径特殊处理。
_DEFAULTS: dict[str, str] = {
    "query_understand": "qwen-turbo",
    "judge": "qwen-turbo",
    "generate": "qwen-turbo",
    "selfcheck": "qwen-turbo",
    "vision": "qwen3.8-omni-flash",
    "rerank": "gte-rerank-v2",
}


def _db_model(domain: str, node: str) -> str | None:
    """查 node_model_settings 表该 (domain, node) 有没有模型名覆盖。失败回落 None。"""
    try:
        db = SessionLocal()
        try:
            row = db.get(NodeModelSetting, (domain, node))
            if row and row.model_name:
                return row.model_name
            return None
        finally:
            db.close()
    except Exception:
        return None


def _yaml_model(domain: str, node: str) -> str | None:
    """从 domains/{domain}/config.yaml 读该节点的模型名。rerank 路径特殊。"""
    cfg = load_domain(domain)
    if node == "rerank":
        rr = (cfg.get("retrieve") or {}).get("rerank") or {}
        return rr.get("model")
    section = cfg.get(node)
    if isinstance(section, dict):
        return section.get("model")
    return None


def resolve_model(domain: str, node: str) -> str:
    """返回该节点最终生效的模型名（DB > yaml > 默认）。"""
    return _db_model(domain, node) or _yaml_model(domain, node) or _DEFAULTS.get(node, "qwen-turbo")


def resolve_source(domain: str, node: str) -> str:
    """该节点模型名来自哪一层：db / yaml / default。供管理端展示「来源」用。"""
    if _db_model(domain, node):
        return "db"
    if _yaml_model(domain, node):
        return "yaml"
    return "default"
