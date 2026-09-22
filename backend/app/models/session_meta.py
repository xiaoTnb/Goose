"""会话元信息 — 归属 M4 管理线。

为什么单独建表：会话标题原本是从「该会话第一条 user 消息的前 20 字」派生的，
没有地方存用户自己改的名字。给 messages 加列会让每条消息都冗余存一份标题，
所以单开一张按 session_id 唯一的元信息表。

表结构：
  session_metas
    session_id  VARCHAR(64) PK
    title       VARCHAR(128) NULL   -- 用户改过的名字；NULL = 仍用派生标题
    user_id     INT NULL            -- 写入者（admin/用户），匿名记 NULL
    updated_at  DATETIME NULL
"""
from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.common import Base


class SessionMeta(Base):
    __tablename__ = 'session_metas'

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)

    # 用户自定义标题。为空时前端/后端回落到「首条 user 消息前 20 字」
    title: Mapped[str | None] = mapped_column(String(128), nullable=True)

    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
