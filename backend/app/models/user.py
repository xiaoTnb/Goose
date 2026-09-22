"""User 表 — 归属 M6 认证（管理线）。

免登录对话 + 管理员登录：普通问答不需要账号，只有知识库管理 / 数据看板要登录。
role: user | admin —— 开放注册，首个注册用户自动 admin（免预置种子账号），
其余注册的都是 user。会话存前端本地，不绑账号。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.common import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(128), nullable=False)   # bcrypt，永不存明文
    role: Mapped[str] = mapped_column(String(16), default="user", nullable=False)  # user / admin
    # 禁用开关：登录拦截 + 已发出去的票在 get_current_user 处也拦（不用等票过期）
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
