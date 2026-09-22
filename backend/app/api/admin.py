"""数据看板统计 — 归属：M6 数据看板。登录即可看（统计是聚合数据，不涉敏感内容）。

两块（按域筛选，默认 goose）：
  GET /api/admin/stats/unanswered  未解答清单：拒答轮（"知识库中暂无…"）+ clarify 反问轮，
                                   按问题聚合频次 —— 知识库缺什么、哪里表述含糊，一目了然
  GET /api/admin/stats/citations   引用频次：assistant 消息 sources JSON 聚合出被引文档排行
                                   （回答级计数：同一条回答引同一文档只记 1 次）

权限口径：**admin-only**。看板是运营视角的聚合数据（未解答清单 + 引用排行），
归管理员掌握检索质量闭环；普通用户侧改为「我的投稿」跟踪自己的上传。
"""
from __future__ import annotations

import json
import re
from collections import defaultdict

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.auth import require_admin
from app.models.common import get_db
from app.models.feedback import MessageFeedback
from app.models.message import Message
from app.models.user import User

router = APIRouter(prefix="/api/admin", tags=["统计"])

# 用户消息的多模态标记前缀（与 chat._tag_content 对应），统计问题时剥掉
_TAG_RE = re.compile(r"^(\[图片×\d+\]\s*)?(\[附件：[^]]*\]\s*)*")


@router.get("/stats/unanswered")
async def unanswered(domain: str = Query("goose"), db: Session = Depends(get_db),
                     _: User = Depends(require_admin)):
    """未解答清单。取问题方式：每条命中 assistant 消息往前找同会话最近一条 user 消息。"""
    q = (
        select(Message)
        .where(
            Message.role == "assistant",
            or_(Message.msg_type == "clarify", Message.content.like("知识库中暂无%")),
        )
        .order_by(Message.id.asc())
    )
    if domain:
        q = q.where(Message.domain == domain)
    rows = db.execute(q).scalars().all()
    if not rows:
        return {"domain": domain, "items": []}

    # 一次捞齐相关会话的 user 消息，Python 侧配对（校园级数据量，可接受）
    sids = {r.session_id for r in rows}
    users = db.execute(
        select(Message.id, Message.session_id, Message.content)
        .where(Message.role == "user", Message.session_id.in_(sids))
        .order_by(Message.id.asc())
    ).all()
    by_session: dict[str, list] = defaultdict(list)
    for u in users:
        by_session[u.session_id].append(u)

    agg: dict[tuple, dict] = {}
    for r in rows:
        # 同会话里 id 小于本条的最大一条 user 消息 = 这一轮的问题（两列表都按 id 升序）
        qmsg = None
        for u in by_session.get(r.session_id, []):
            if u.id < r.id:
                qmsg = u
            else:
                break
        question = _TAG_RE.sub("", qmsg.content if qmsg else "").strip() or "（未记录问题）"
        kind = "clarify" if r.msg_type == "clarify" else "refusal"
        item = agg.setdefault(
            (question, kind),
            {"question": question, "type": kind, "count": 0, "last_at": ""},
        )
        item["count"] += 1
        at = r.created_at.isoformat() if r.created_at else ""
        if at > item["last_at"]:
            item["last_at"] = at
    items = sorted(agg.values(), key=lambda x: -x["count"])
    return {"domain": domain, "items": items}


@router.get("/stats/citations")
async def citations(domain: str = Query("goose"), db: Session = Depends(get_db),
                    _: User = Depends(require_admin)):
    """引用频次排行。sources 是 JSON 文本列，聚合只能在 Python 侧做。"""
    q = select(Message.sources).where(
        Message.role == "assistant", Message.sources.is_not(None)
    )
    if domain:
        q = q.where(Message.domain == domain)
    rows = db.execute(q).scalars().all()

    counter: dict[str, int] = {}
    for s in rows:
        try:
            arr = json.loads(s)
        except json.JSONDecodeError:
            continue
        seen = set()  # 同一条回答引同一文档只记 1 次（回答级引用）
        for item in arr:
            name = (item or {}).get("source") or "（未知来源）"
            if name not in seen:
                counter[name] = counter.get(name, 0) + 1
                seen.add(name)
    items = [{"source": k, "count": v} for k, v in sorted(counter.items(), key=lambda x: -x[1])]
    return {"domain": domain, "items": items}


@router.get("/stats/feedback")
async def feedback_stats(
    domain: str = Query("goose"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """回答反馈概览：👍/👎 分布 + 最近被踩的回答（连问题一起给出）。

    这一块是**评测集的素材来源**：被踩的回答暴露的是真实的知识库缺口或检索失败，
    正是最该补进 golden.yaml 的样本。看板挑出来 → 补题 → 下轮评测看是否修好。
    """
    base = select(func.count(MessageFeedback.id))
    if domain:
        base = base.where(MessageFeedback.session_id.in_(
            select(Message.session_id).where(Message.domain == domain)
        ))
    total = db.execute(base).scalar() or 0
    up = db.execute(base.where(MessageFeedback.rating == "up")).scalar() or 0

    rows = db.execute(
        select(MessageFeedback, Message)
        .join(Message, Message.id == MessageFeedback.message_id)
        .where(MessageFeedback.rating == "down")
        .order_by(MessageFeedback.id.desc())
        .limit(limit)
    ).all()

    recent = []
    for fb, msg in rows:
        # 往前找同会话最近一条 user 消息 = 被踩回答对应的问题
        qrow = db.execute(
            select(Message.content)
            .where(Message.session_id == msg.session_id,
                   Message.role == "user",
                   Message.id < msg.id)
            .order_by(Message.id.desc())
            .limit(1)
        ).first()
        question = _TAG_RE.sub("", (qrow[0] if qrow else "") or "").strip()
        recent.append({
            "message_id": fb.message_id,
            "session_id": fb.session_id,
            "question": question[:120],
            "answer": (msg.content or "")[:200],
            "comment": fb.comment or "",
            "at": fb.updated_at.isoformat() if fb.updated_at else None,
        })

    return {
        "total": total,
        "up": up,
        "down": total - up,
        "up_rate": round(up / total, 4) if total else None,
        "recent_down": recent,
    }
