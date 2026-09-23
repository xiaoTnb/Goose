"""聊天图片/附件的清理 — 归属：M5 问答线。

为什么单独成模块：`chat_assets.message_id → messages.id` 的外键**没有 ON DELETE
CASCADE**，凡是删 messages 的路径都必须先清 chat_assets，否则 MySQL 抛 1451
（Cannot delete or update a parent row）→ 接口直接 500。

用到它的有两处，且必须保持一致：
  - api/history.py  delete_session   整会话删除
  - api/chat.py     delete_messages  会话回滚（前端"重新生成"）
放 core 层是为了避免 api 之间互相 import（api 循环引用很容易踩坑）。

core 铁律：不 import fastapi —— 这里只有 SQLAlchemy 与文件系统操作。
"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.chat_asset import ChatAsset
from app.models.message import Message

# backend/app/core/chat_assets.py → core → app → backend → backend/uploads
_UPLOADS_DIR = Path(__file__).resolve().parents[2] / "uploads"


def uploads_path(url: str) -> str:
    """去掉签名 query（?t=...），还原成内部路径。前端回传的 URL 可能带签。"""
    return str(url or "").split("?", 1)[0]


def purge_session_assets(db: Session, session_id: str, after_id: int | None = None) -> int:
    """删除某个会话关联的聊天图片/附件记录，并把落盘文件一并清掉。

    after_id 为 None：清整个会话（删除会话）；
    after_id 为 int ：只清 id > after_id 的消息（回滚截断）。

    返回清掉的记录数。只做 DB 变更、**不 commit**，由调用方统一提交，
    保证"清资产 + 删消息"在同一个事务里，不会出现清了一半的中间态。
    """
    cond = [Message.session_id == session_id]
    if after_id is not None:
        cond.append(Message.id > after_id)

    rows = db.execute(
        select(ChatAsset).where(
            ChatAsset.message_id.in_(select(Message.id).where(*cond))
        )
    ).scalars().all()
    if not rows:
        return 0

    # 先删文件再删记录：中途异常时记录还在，下次删除还能重试清文件；
    # 反过来则会留下永远没人认领的孤儿文件。
    for asset in rows:
        rel = uploads_path(asset.url)
        if not rel.startswith("/uploads/"):
            continue                        # 外部 URL / data URL：没有本地文件
        path = _UPLOADS_DIR / rel[len("/uploads/"):]
        try:
            if path.is_file():
                path.unlink()
        except OSError:
            pass                            # 文件被占用/无权限不该挡住删会话

    db.execute(delete(ChatAsset).where(ChatAsset.id.in_([a.id for a in rows])))
    return len(rows)
