"""ChatAsset 表 — 聊天图片/附件的持久化记录（M5 问答线）。

多模态输入（图片/附件）随消息落库：文件本体存 backend/uploads/chat/，
本表只存关联（哪条消息、什么类型、可访问的 URL）。历史回看 / 重新生成时
靠它把图片找回来——否则切换会话图片就丢了。
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.common import Base


class ChatAsset(Base):
    __tablename__ = "chat_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("messages.id"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(8), nullable=False)    # image / file
    filename: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)  # 附件原名（图片为生成名）
    url: Mapped[str] = mapped_column(String(255), nullable=False)   # /uploads/chat/xxx（浏览器可访问）
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
