"""Message 表 — 归属 M5 问答线（自己建这个文件）。

结构 D2 发管理线读（历史/统计 SQL 只读它）。建议含：id/session_id/user_id/
role(提问|回答)/content/elapsed_ms/hit/created_at。
"""
from __future__ import annotations

from sqlalchemy.orm import Mapped, mapped_column

from app.models.common import Base


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    # TODO M5: 补全字段并按此结构发群