"""图表统计数据包 — 归属：M4 管理线。

一个接口 /api/admin/stats 返回全部图表数据（SQL GROUP BY 聚合，别捞全表进 Python）。
```
{ total_qa, hit_rate, avg_elapsed_ms, qa_trend:[{date,count}], doc_status:{approved,pending,rejected} }
```
没数据的那天返回空数组占位，前端画图才不崩。
"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/api/admin", tags=["统计"])