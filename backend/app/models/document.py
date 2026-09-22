"""Document 表 — 归属 M6 文档管理（登记簿）。

Chroma 块 metadata 才是检索的运行时真相（status 审核开关在那里，检索门禁读它）；
本表是 MySQL 登记簿：管理界面列表/筛选/删源文件用，避免每次全量拉 Chroma 元数据。
doc_id 与 Chroma 块 metadata.doc_id 一一对应（pipeline.ingest_document 生成）。
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.common import Base


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    domain: Mapped[str] = mapped_column(String(32), index=True, nullable=False)  # goose / student
    filename: Mapped[str] = mapped_column(String(255), nullable=False)           # 原始文件名（引用来源展示用）
    doc_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)  # Chroma 文档 id
    # 审核状态（维度一）：pending 待审核 / approved 已通过 / rejected 已拒绝。
    # 新流程下「上传 ≠ 入库」——pending 时只是登记 + 落盘，向量库里还没有任何块；
    # 审核通过才真正解析→分块→向量化（见 ingested）。
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    file_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)  # 落盘路径（存量登记的没有）
    # 是否已完成向量化入库。存量行（本次改造前上传的，块已在 Chroma 里）迁移时置 1。
    ingested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # 检索开关（维度二）：已入库的文件是否参与问答检索。
    # 落到底层体现为 Chroma 块 status=approved（参与）/ hidden（不参与）。
    searchable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # 该文件提交时按域级策略快照下来的「是否需要审核」（免审域上传即入库）
    need_review: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    uploader_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)  # 投稿人（管理员自带上传为 NULL）
    uploader_name: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)         # 冗余用户名，列表直接展示不用 join
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)                       # 入库失败原因
    ingested_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)         # 完成入库时间
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
