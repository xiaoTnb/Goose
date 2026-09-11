"""JWT 签发与校验 — 归属 M4。require_login / require_admin 全队共用。
D2 交付，问答线要套在 chat.py 上。
"""
from __future__ import annotations

from fastapi import Depends

# 示例：登录成功签发 access(2h)+refresh(7d)，带 role。令牌从 Authorization 头或 ?token= 取。
require_login = None  # type: ignore   ← M4 实现成 FastAPI 依赖
require_admin = None  # type: ignore   ← M4 实现