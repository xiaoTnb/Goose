"""会话列表 / 回看 / 认领 — 归属：M4 管理线（只读问答线建的 Message 表）。

Message 表结构由问答线 M5 建（session_id/role/content/sources/created_at）。
这里提供：
  GET  /api/history/sessions        会话列表（按身份过滤，见下方隔离规则）
  POST /api/history/claim           登录时认领本浏览器的匿名会话
  GET  /api/history?session_id=..   取单会话历史（归属校验在 chat.py /history）

会话隔离（M6 隐私）：
  - 会话 owner = 最早一条消息的 user_id（NULL = 匿名会话）
  - 登录用户：只列出自己名下的会话
  - 未登录用户：前端传本地保存的会话 id 列表（?ids=），只返回其中匿名的
    （防误看不防恶意——无认证的 ids 过滤挡不住故意构造的 id，校园单机可接受）
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.api.auth import get_current_user_optional
from app.core.chat_assets import purge_session_assets
from app.models.common import get_db
from app.models.feedback import MessageFeedback
from app.models.message import Message
from app.models.session_meta import SessionMeta
from app.models.user import User

router = APIRouter(prefix="/api/history", tags=["历史"])


@router.get("/sessions")
async def list_sessions(
    ids: str = Query("", description="未登录时传本浏览器会话 id 列表（逗号分隔）"),
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user_optional),
):
    """列出当前身份可见的会话。每个会话：id、名称、最后活跃时间、消息数。

    名称取该会话第一条 user 消息的前 20 字。
    """
    # 未登录侧的本地会话名单：逗号分隔 → 集合（精确匹配，防 s-1 误配 s-12）
    id_set = {s.strip() for s in (ids or "").split(",") if s.strip()}

    # 聚合出每个 session 的最小 id（首条）与最大 id（最新）
    rows = db.execute(
        select(
            Message.session_id,
            func.min(Message.id).label("first_id"),
            func.max(Message.id).label("last_id"),
            func.max(Message.created_at).label("last_at"),
            func.count(Message.id).label("msg_count"),
        )
        .group_by(Message.session_id)
        .order_by(func.max(Message.id).desc())
    ).all()

    # 用户改过的标题（session_metas）。量级小，一次全捞比按需查省往返。
    meta_titles = {
        sid: t for sid, t in db.execute(
            select(SessionMeta.session_id, SessionMeta.title)
        ).all() if t
    }

    # 逐会话判定归属 + 取首条消息内容（会话量级为校园单机，量小可接受）
    sessions = []
    for session_id, first_id, _last_id, last_at, msg_count in rows:
        first = db.execute(
            select(Message.user_id, Message.content)
            .where(Message.id == first_id)
        ).first()
        if first is None:
            continue
        owner = first[0]
        if user is not None:
            # 登录：只看自己名下（匿名会话需先经 claim 认领）
            if owner != user.id:
                continue
        else:
            # 未登录：只看匿名会话，且必须在本浏览器 ids 名单里
            if owner is not None:
                continue
            if session_id not in id_set:
                continue
        # 标题优先级：用户改过的名字 > 首条 user 消息前 20 字
        title = meta_titles.get(session_id)
        if not title:
            title = (first[1] or "").strip().replace("\n", " ")
            title = title[:20] or "新会话"
        sessions.append({
            "session_id": session_id,
            "title": title,
            "created_at": last_at.isoformat() if last_at else None,
            "msg_count": msg_count,
        })
    return {"sessions": sessions}


class ClaimBody(BaseModel):
    session_ids: list[str] = Field(default_factory=list, description="本浏览器匿名会话 id 列表")


@router.post("/claim")
async def claim_sessions(body: ClaimBody,
                         db: Session = Depends(get_db),
                         user: User = Depends(get_current_user_optional)):
    """登录瞬间认领：把本浏览器的匿名会话整体划归登录者名下。

    只动 owner 为 NULL 的会话（别人的/已认领的不碰）；混合会话中的 NULL 条
    一并归入名下，保持同一会话归属一致。重复认领幂等。
    """
    if not user:
        raise HTTPException(status_code=401, detail="未登录")
    if not body.session_ids:
        return {"claimed": 0}
    # 只认领确实存在的匿名会话，避免 UPDATE 空跑
    anon = db.execute(
        select(Message.session_id)
        .where(Message.session_id.in_(body.session_ids), Message.user_id.is_(None))
        .group_by(Message.session_id)
    ).scalars().all()
    if not anon:
        return {"claimed": 0}
    db.execute(
        update(Message)
        .where(Message.session_id.in_(list(anon)))
        .values(user_id=user.id)
    )
    db.commit()
    return {"claimed": len(anon)}


# ---------------- 会话管理（重命名 / 删除） ----------------

class RenameBody(BaseModel):
    title: str = Field(..., min_length=1, max_length=40, description="新标题")


def _owns_session(db: Session, session_id: str, user: User | None) -> bool:
    """该会话是否归当前身份所有 —— 与 list_sessions 用同一套归属规则。

    会话 owner = 最早一条消息的 user_id（NULL = 匿名会话）。
    登录：必须是自己名下；未登录：只能是匿名会话。
    （与列表一致：防误看不防恶意，校园单机可接受）
    """
    first = db.execute(
        select(Message.user_id)
        .where(Message.session_id == session_id)
        .order_by(Message.id.asc())
        .limit(1)
    ).first()
    if first is None:
        return False
    owner = first[0]
    if user is not None:
        return owner == user.id
    return owner is None


@router.patch("/sessions/{session_id}")
async def rename_session(
    session_id: str,
    body: RenameBody,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user_optional),
):
    """给会话取个自定义名字。

    标题不落在 messages 上（那会让每条消息都冗余存一份），而是单开 session_metas。
    """
    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="标题不能为空")
    if not _owns_session(db, session_id, user):
        raise HTTPException(status_code=404, detail="会话不存在或不属于你")

    row = db.get(SessionMeta, session_id)
    if row is None:
        row = SessionMeta(session_id=session_id)
        db.add(row)
    row.title = title[:40]
    row.user_id = user.id if user else None
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True, "session_id": session_id, "title": row.title}


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user_optional),
):
    """整会话删除：消息 + 自定义标题 + 该会话下的反馈一起清掉。

    与 chat.py 的 /messages（回滚到某条）区分：那个是"重新生成"用的截断，
    这个是用户手动清理，删完会话不再出现在列表里。
    """
    if not _owns_session(db, session_id, user):
        raise HTTPException(status_code=404, detail="会话不存在或不属于你")

    # chat_assets 必须先清：message_id → messages.id 的外键没有 ON DELETE CASCADE，
    # 漏清会让下面的 DELETE messages 撞 MySQL 1451（父行被引用）→ 接口 500。
    # 顺带把落盘的图片文件删掉，别让 uploads/chat 只增不减。
    assets = purge_session_assets(db, session_id)
    n = db.execute(delete(Message).where(Message.session_id == session_id)).rowcount
    db.execute(delete(SessionMeta).where(SessionMeta.session_id == session_id))
    db.execute(delete(MessageFeedback).where(MessageFeedback.session_id == session_id))
    db.commit()
    return {"ok": True, "session_id": session_id, "deleted_messages": n,
            "deleted_assets": assets}


# ---------------- 回答反馈（👍/👎）----------------

class FeedbackBody(BaseModel):
    message_id: int = Field(..., description="被评价的 assistant 消息 id")
    session_id: str = Field("", description="会话 id（可空，后端按消息回填）")
    rating: str = Field(..., pattern="^(up|down)$", description="up=有帮助 / down=没帮助")
    comment: str = Field("", max_length=500, description="可选文字补充")


@router.post("/feedback")
async def save_feedback(
    body: FeedbackBody,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user_optional),
):
    """记录/更新对某条回答的评价（同一人对同一条消息只保留一条，改主意即覆盖）。

    为什么不用 DB 唯一键去重：匿名的 user_id 是 NULL，而 MySQL 的 NULL 不参与
    唯一约束，同一消息会插出多行。所以去重放应用层做。
    """
    msg = db.get(Message, body.message_id)
    if msg is None:
        raise HTTPException(status_code=404, detail="消息不存在")
    if msg.role != "assistant":
        raise HTTPException(status_code=422, detail="只能评价回答，不能评价提问")

    q = select(MessageFeedback).where(MessageFeedback.message_id == body.message_id)
    q = q.where(MessageFeedback.user_id == user.id) if user else q.where(MessageFeedback.user_id.is_(None))
    row = db.execute(q).scalars().first()

    now = datetime.now(timezone.utc)
    if row is None:
        row = MessageFeedback(message_id=body.message_id, created_at=now)
        db.add(row)
    row.session_id = body.session_id or msg.session_id
    row.user_id = user.id if user else None
    row.rating = body.rating
    row.comment = (body.comment or "").strip() or None
    row.updated_at = now
    db.commit()
    return {"ok": True, "message_id": row.message_id, "rating": row.rating}
