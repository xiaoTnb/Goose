"""DomainSetting 表 — 归属 M6 文档管理（知识库策略）。

存的是「域级策略」，与单个文件无关，所以不写在 documents 行上：

  need_review —— 该领域的上传要不要人工审核
                 True ：上传只登记 + 落盘，审核通过后才解析/分块/向量化入库
                 False：上传即入库（免审域，适合管理员自己直灌的语料）

为什么落 DB 而不是回写 domains/{domain}/config.yaml：
    配置是 YAML，程序化回写会把注释和排版冲掉（管理员手写过的配置全丢），
    而策略是运行期可变的运营开关 —— 放库里改，配置文件保持只读更安全。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.common import Base


class DomainSetting(Base):
    __tablename__ = "domain_settings"

    domain: Mapped[str] = mapped_column(String(32), primary_key=True)
    need_review: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )
