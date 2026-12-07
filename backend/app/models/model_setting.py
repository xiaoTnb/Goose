"""节点模型设置 — M9。每个领域每个节点的模型/温度可独立配置，支持运行期切换。

表结构：
  node_model_settings (domain, node) PK
    model_name        VARCHAR(64) NOT NULL
    temperature       FLOAT     DEFAULT 0.7
    updated_by        INT       NULL      -- user_id（admin）
    updated_at        DATETIME  NULL

节点枚举：query_understand | judge | generate | selfcheck | vision | rerank
域枚举：goose | student（从 config.yaml 读取）
"""
from datetime import datetime
from sqlalchemy import Column, String, Float, Integer, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from app.models.common import Base


class NodeModelSetting(Base):
    __tablename__ = 'node_model_settings'

    domain: Mapped[str] = mapped_column(String(32), primary_key=True)
    node: Mapped[str] = mapped_column(String(32), primary_key=True)

    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    temperature: Mapped[float] = mapped_column(Float, default=0.7)

    updated_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
