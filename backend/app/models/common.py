"""数据库表定义 — 归属：管理线 base+User/Session/Document；问答线 Message(自己建文件)。

common.py 提供 Base 和 SessionLocal；D2 由管理线在 main.py lifespan 里 create_all。
"""
from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass