"""注册 / 登录 / 刷新 / me — 归属：M4 管理线。

依赖已在 M1 装好（pyjwt / passlib）。双 token 不配 Redis：
登出 = 前端删票；真要吊销再在 MySQL 加一张 refresh 表（详见 dev-handbook M4 章）。
"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/api/auth", tags=["认证"])