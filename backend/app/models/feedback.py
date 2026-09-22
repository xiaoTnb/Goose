"""回答反馈（👍/👎）— 归属 M10 评测闭环。

为什么值得落库：评测集现在全靠手写 20 道题，扩不动。而「用户觉得答得不好」
的那批样本恰恰是最该进评测集的 —— 它们暴露的是真实知识库缺口与检索失败。
本表就是这条闭环的入口：看板挑 👎 → 补进 golden.yaml → 下轮评测看到它是否修好。

表结构：
  message_feedbacks
    id          INT PK AUTOINCREMENT
    message_id  INT NOT NULL   -- 指向 messages.id（被评价的 assistant 消息）
    session_id  VARCHAR(64)    -- 冗余存，便于按会话聚合
    user_id     INT NULL       -- 匿名评价记 NULL
    rating      VARCHAR(8)     -- 'up' | 'down'
    comment     VARCHAR(500) NULL
    created_at  DATETIME
    updated_at  DATETIME       -- 同一人改主意时原地更新，不追加行
"""
from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.common import Base


class MessageFeedback(Base):
    __tablename__ = 'message_feedbacks'

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    message_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    session_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    # 匿名为 NULL。注意：MySQL 里 NULL 不参与唯一约束去重，
    # 所以「同一消息只能有一条评价」靠应用层 upsert 保证，不靠 DB 唯一键。
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)

    rating: Mapped[str] = mapped_column(String(8), nullable=False)
    comment: Mapped[str | None] = mapped_column(String(500), nullable=True)

    created_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
