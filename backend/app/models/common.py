"""数据库会话地基 — 归属：管理线（M4）共用地基。

提供：
  Base        ：所有表的父类，建表靠 `Base.metadata.create_all(engine)`
  engine      ：连接池（lazy，真正连库在第一次查询时）
  SessionLocal：会话工厂，每次请求用 get_db 拿一个
  get_db()    ：FastAPI 依赖，yield 一个 session，请求结束自动归还/关闭
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# backend/app/models/common.py → app → backend → 仓库根，读根目录的 .env
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(_PROJECT_ROOT / ".env")

# 拿不到就用本地开发默认值（与 .env.example 一致）
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "mysql+pymysql://root:geoagent_dev@localhost:3306/geoagent?charset=utf8mb4",
)

# pool_pre_ping / pool_recycle：MySQL 超闲置自动断连时，避免拿死连接
engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_recycle=3600)

# autoflush=False：不当场把未提交的改动刷进库，避免查询时"顺手写洞"
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    """FastAPI 依赖：路由参数里写 `db: Session = Depends(get_db)` 就能拿到一个会话。

    yield 之后 finally 保证：无论接口是否抛异常，会话都会关闭，连接回池。
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()