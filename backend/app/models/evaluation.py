"""评测报告表 — 归属 M6+评测。
两张表：
  evaluation_runs   一次跑分（一次点击"运行评测"）
  evaluation_details 这一次的每题明细
跑分结果要落库是为了：(a)看板展示历次对比趋势；(b)将来阈值异常告警；(c)做事后回查。
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.common import Base


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    domain: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    progress: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)  # "8/20"，前端轮询展示
    started_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    total: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    kb_question_total: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    hit_rate_at_5: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mrr: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    refusal_accuracy: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    kw_hit_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    answer_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    answer_pass_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    support_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # 生成后自评的支持率
    avg_confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # 自评平均置信度
    selfcheck_parse_error_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    avg_elapsed_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    by_type: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    loop_dist: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)


class EvaluationDetail(Base):
    __tablename__ = "evaluation_details"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("evaluation_runs.id"), index=True, nullable=False
    )
    qid: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False)

    question: Mapped[str] = mapped_column(Text, nullable=False)
    expect_answer_contains: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    expect_source_keywords: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)

    answer: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sources: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    judge: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    selfcheck: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)  # 生成后自评结果

    hit_at_5: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    first_relevant_rank: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    refused: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    refused_ok: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    kw_matched: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    kw_hit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    answer_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    answer_missing: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    answer_forbidden: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    attempts: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    elapsed_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
