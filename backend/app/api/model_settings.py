"""模型配置管理 — M9。管理员可切换生成/判官等节点的模型名与温度，支持运行期生效。

API：
  GET /api/admin/settings/models/{domain}       读各节点生效值 + 来源（yaml/db）
  PUT /api/admin/settings/models/{domain}       保存前做连通性测试（失败不落库）
  GET /api/admin/settings/models-options        可选模型清单（qwen 系列白名单 + 自定义输入）

注意：API key 不存 DB，只放在 .env；这里只改模型名/温度。
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.auth import require_admin
from app.core.llm import call_llm
from app.core.model_config import resolve_model, resolve_source
from app.models.common import get_db
from app.models.model_setting import NodeModelSetting
from app.models.user import User

router = APIRouter(prefix="/api/admin/settings", tags=["模型配置"])


# 节点模型名的三层解析（DB > yaml > 默认）已下沉到 core/model_config.py，
# 引擎各节点与这里共用 resolve_model / resolve_source，避免「后台改了模型名、
# 引擎仍读 yaml」的死代码。


# 全部可配节点（与 core/model_config._DEFAULTS 的键保持一致）
ALL_NODES = ("query_understand", "judge", "generate", "selfcheck", "vision", "rerank")


class ModelBody(BaseModel):
    domain: str = Field(..., description="领域名")
    node: str = Field(..., pattern="^(query_understand|judge|generate|selfcheck|vision|rerank)$", description="节点名")
    model_name: str = Field(..., min_length=1, max_length=64, description="模型名")
    temperature: float = Field(default=0.7, ge=0.0, le=2.0, description="创造性")


class SaveModelsBody(BaseModel):
    domain: str = Field(..., description="领域名")
    settings: list[ModelBody] = Field(..., min_length=1)


class TestBody(BaseModel):
    model_name: str = Field(..., min_length=1, max_length=64)


def _test_model(model_name: str) -> bool:
    """连通性测试：用候选模型发一条极短 prompt，成功返回 True，否则 False。"""
    try:
        resp = call_llm(
            system="你是一个助手。",
            user="你好。",
            model=model_name,
            thinking=False,
            temperature=0.3,
        )
        return len(resp) > 0
    except Exception:
        return False


# 各节点可选模型 —— **只放「DashScope 原生端点上实测可用」的模型**（2026-09 实测）。
#
# 为什么按节点分组，而不是一个扁平白名单：
#   - `qwen3.8-omni-flash` 是**多模态**模型：走 MultiModalConversation 正常，
#     但当文本模型调 Generation 会 400 InvalidParameter —— 只能出现在 vision 节点。
#   - `gte-rerank-v2` 是重排模型，放到别的节点必然失败。
#   - 类型用错不是"差一点"，是直接报错，所以列表必须按节点收窄。
#
# 维护须知：**不要照抄百炼控制台的模型列表**。控制台会把只在「兼容端点」
# (compatible-mode/v1) 才有的模型也列出来（qwen3.8-flash / kimi-k3 等），
# 而本项目走原生 SDK 端点，调它们只会得到 400 url error。
# 改这份清单前务必用原生端点逐个跑连通性。额度按模型独立计量、会随时间失效 ——
# 2026-09 时 qwen-max / qwen-vl-plus / qwen2.5-* 就已全部欠费或无权。
MODEL_OPTIONS: dict[str, list[str]] = {
    # Query 理解：结构化 JSON 抽取，与判官同用稳定、低成本文本模型
    "query_understand": ["qwen-turbo", "qwen-plus", "deepseek-v4-flash-0731", "deepseek-v4-flash"],
    # 质检：每次提问都调，用便宜档
    "judge": ["qwen-turbo", "qwen-plus", "deepseek-v4-flash-0731", "deepseek-v4-flash"],
    # 主生成：回答质量的主要来源，默认给质量档
    "generate": ["qwen-plus", "qwen-turbo", "deepseek-v4-flash-0731", "deepseek-v4-flash"],
    # 生成后自评：轻量 JSON 核查，同 judge 档位
    "selfcheck": ["qwen-turbo", "qwen-plus", "deepseek-v4-flash-0731", "deepseek-v4-flash"],
    # 视觉：图片转写成文字问题（qwen-vl-* 系已全部欠费，omni 是当前唯一可用）
    "vision": ["qwen3.8-omni-flash"],
    # 精排：宽召回后按相关度重排（gte-rerank 无权限，只有 v2 可用）
    "rerank": ["gte-rerank-v2"],
}


@router.get("/models-options")
async def get_model_options(_: User = Depends(require_admin)):
    """可选模型清单：按节点分组的白名单 + 扁平去重并集（兼容只读 options 的旧前端）。

    by_node 让前端只展示该节点真正能用的模型，避免选到类型不符的（如把 omni
    视觉模型填进 generate）。清单外仍允许自定义输入，但保存前会做连通性测试。
    """
    flat: list[str] = []
    for lst in MODEL_OPTIONS.values():
        for m in lst:
            if m not in flat:
                flat.append(m)
    return {"by_node": MODEL_OPTIONS, "options": flat}


@router.get("/models/{domain}")
async def get_models(domain: str, db: Session = Depends(get_db),
                     _: User = Depends(require_admin)):
    """读各节点生效值 + 来源（db/yaml/default）。"""
    result = []
    # 全部节点都返回：节点若在后台不可见，模型失效时将很难定位与切换。
    # 模型欠费时整条问答直接挂。必须都在。
    for node in ALL_NODES:
        row = db.get(NodeModelSetting, (domain, node))
        result.append({
            "node": node,
            "model_name": resolve_model(domain, node),
            "temperature": row.temperature if row else 0.7,
            "source": resolve_source(domain, node),
        })
    return {"domain": domain, "nodes": result}


@router.put("/models")
async def save_models(body: SaveModelsBody, db: Session = Depends(get_db),
                      admin: User = Depends(require_admin)):
    """批量保存：先做连通性测试，失败不落库。"""
    if not body.domain:
        raise HTTPException(status_code=422, detail="domain 不能为空")
    for item in body.settings:
        if item.node not in ALL_NODES:
            raise HTTPException(status_code=422, detail=f"非法节点名：{item.node}")
        # 连通性测试
        if not _test_model(item.model_name):
            raise HTTPException(status_code=422, detail=f"模型测试失败：{item.model_name}")
        # 落库
        row = db.get(NodeModelSetting, (body.domain, item.node))
        if row is None:
            row = NodeModelSetting(domain=body.domain, node=item.node)
            db.add(row)
        row.model_name = item.model_name
        row.temperature = item.temperature
        row.updated_by = admin.id
        row.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True, "domain": body.domain}


@router.post("/models/test")
async def test_model(body: TestBody, _: User = Depends(require_admin)):
    """单测模型连通性（不写 DB）。"""
    ok = _test_model(body.model_name)
    return {"ok": ok}
