"""Message 表 — 归属 M5 问答线（自己建这个文件）。

存每个会话的问答消息，持久化到 MySQL。结构发管理线读（历史/统计 SQL 只读它）。
role: user | assistant（提问|回答）。assistant 的 content 存答案，
sources 存该回答对应的引用来源 JSON（引擎 done 事件带回），便于前端回看。
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.common import Base


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    # 会话归属（M6 隐私）：登录用户的消息记其 id，匿名为 NULL。
    # 同一会话所有消息 user_id 一致（登录认领接口会把本浏览器匿名会话整体划归本人）。
    user_id: Mapped[Optional[int]] = mapped_column(Integer, index=True, nullable=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)      # user / assistant
    domain: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)  # 提问所在域（goose/student），看板按域筛
    msg_type: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)  # chat / clarify（缺省视为 chat）
    content: Mapped[str] = mapped_column(Text, nullable=False)         # 提问 或 答案文本
    sources: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # assistant 的来源 JSON
    thinking: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # 思考步骤 JSON [{label,detail}]，回看用
    selfcheck: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # 生成后自评 JSON（supported/confidence/missing/note）
    elapsed_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )