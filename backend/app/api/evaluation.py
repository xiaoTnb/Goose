"""评测报告 — 归属：M6+评测（管理线）。

黄金集跑分的入口与结果查询：
  POST /api/eval/run           起一次评测（admin，后台线程跑，立即返回 run_id）
  GET  /api/eval/runs          历次评测列表（趋势图数据源）
  GET  /api/eval/runs/latest   最近一次评测（看板默认展示）
  GET  /api/eval/runs/{id}     某次评测的逐题明细

跑分是同步阻塞的（每题多次 LLM 调用，20 题约几分钟），所以放后台线程跑，
前端轮询 runs/latest 的 status/progress。同一时刻只允许一个评测在跑（模块锁）。
"""
from __future__ import annotations

import threading
import traceback
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import require_admin
from app.core import eval as evalcore
from app.models.common import SessionLocal, get_db
from app.models.evaluation import EvaluationDetail, EvaluationRun
from app.models.user import User

router = APIRouter(prefix="/api/eval", tags=["评测"])

# 同一时刻只跑一个评测（跑分重、烧 token，防误点连发）
_run_lock = threading.Lock()


class RunBody(BaseModel):
    domain: str = Field("goose", description="领域名")


def _run_out(r: EvaluationRun) -> dict:
    return {
        "id": r.id,
        "domain": r.domain,
        "status": r.status,
        "error": r.error,
        "progress": r.progress,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        "total": r.total,
        "kb_question_total": r.kb_question_total,
        "hit_rate_at_5": r.hit_rate_at_5,
        "mrr": r.mrr,
        "refusal_accuracy": r.refusal_accuracy,
        "kw_hit_rate": r.kw_hit_rate,
        "answer_score": r.answer_score,
        "answer_pass_rate": r.answer_pass_rate,
        "support_rate": r.support_rate,
        "avg_confidence": r.avg_confidence,
        "selfcheck_parse_error_rate": r.selfcheck_parse_error_rate,
        "avg_elapsed_ms": r.avg_elapsed_ms,
        "by_type": r.by_type,
        "loop_dist": r.loop_dist,
    }


def _worker(run_id: int, domain: str) -> None:
    """后台线程：逐题跑分 → 每题落明细 → 全部完成后聚合写总指标。

    线程内自建 DB 会话（不复用请求的会话，请求早就结束了）。
    任何异常都把 run 标 failed 并记原因，不让前端轮询卡死在 running。
    """
    db = SessionLocal()
    try:
        items = evalcore.load_evalset()
        total = len(items)
        results: list[dict] = []
        for i, item in enumerate(items):
            try:
                r = evalcore.run_one(domain, item)
            except Exception as e:                 # 单题挂了不拖垮整场：记 0 分继续
                r = {
                    "id": item["id"], "type": item["type"], "question": item["question"],
                    "answer": f"（评测异常：{e}）", "sources": [],
                    "hit_at_5": False, "first_relevant_rank": 0,
                    "refused": False, "refused_ok": None,
                    "kw_matched": [], "kw_hit": None,
                    "answer_score": None, "answer_missing": [], "answer_forbidden": [],
                    "judge": {}, "selfcheck": {},
                    "attempts": 0, "elapsed_ms": 0,
                }
            results.append(r)
            db.add(EvaluationDetail(
                run_id=run_id, qid=r["id"], type=r["type"], question=r["question"],
                expect_answer_contains=item.get("expect_answer_contains") or [],
                expect_source_keywords=item.get("expect_source_keywords") or [],
                answer=r["answer"], sources=r["sources"], judge=r["judge"],
                selfcheck=r.get("selfcheck") or None,
                hit_at_5=int(r["hit_at_5"]), first_relevant_rank=r["first_relevant_rank"],
                refused=int(r["refused"]),
                refused_ok=None if r["refused_ok"] is None else int(r["refused_ok"]),
                kw_matched=r["kw_matched"],
                kw_hit=None if r["kw_hit"] is None else int(r["kw_hit"]),
                answer_score=r.get("answer_score"),
                answer_missing=r.get("answer_missing") or [],
                answer_forbidden=r.get("answer_forbidden") or [],
                attempts=r["attempts"], elapsed_ms=r["elapsed_ms"],
            ))
            # 进度实时落库（前端轮询能看到 "8/20"）
            run = db.get(EvaluationRun, run_id)
            if run:
                run.progress = f"{i + 1}/{total}"
            db.commit()

        agg = evalcore.aggregate(results)
        run = db.get(EvaluationRun, run_id)
        if run:
            run.status = "done"
            run.finished_at = datetime.now()
            run.total = agg["total"]
            run.kb_question_total = agg.get("kb_question_total")
            run.hit_rate_at_5 = agg["hit_rate_at_5"]
            run.mrr = agg["mrr"]
            run.refusal_accuracy = agg["refusal_accuracy"]
            run.kw_hit_rate = agg["kw_hit_rate"]
            run.answer_score = agg.get("answer_score")
            run.answer_pass_rate = agg.get("answer_pass_rate")
            run.support_rate = agg.get("support_rate")
            run.avg_confidence = agg.get("avg_confidence")
            run.selfcheck_parse_error_rate = agg.get("selfcheck_parse_error_rate")
            run.avg_elapsed_ms = agg["avg_elapsed_ms"]
            run.by_type = agg["by_type"]
            run.loop_dist = agg["loop_dist"]
        db.commit()
    except Exception as e:
        db.rollback()
        run = db.get(EvaluationRun, run_id)
        if run:
            run.status = "failed"
            run.error = f"{e}\n{traceback.format_exc()}"[:2000]
            run.finished_at = datetime.now()
            db.commit()
    finally:
        db.close()
        _run_lock.release()


@router.post("/run")
async def start_run(body: RunBody, db: Session = Depends(get_db),
                    _: User = Depends(require_admin)):
    """起一次评测。已有评测在跑 → 409（防误点连发烧 token）。"""
    if not _run_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="已有评测正在运行，请等它跑完")
    try:
        evalcore.load_evalset()          # 题库读不了（文件缺失/格式错）就别起线程
    except Exception as e:
        _run_lock.release()
        raise HTTPException(status_code=500, detail=f"黄金题库读取失败：{e}")

    run = EvaluationRun(domain=body.domain, status="running", progress="0/0")
    db.add(run)
    db.commit()
    db.refresh(run)
    threading.Thread(target=_worker, args=(run.id, body.domain), daemon=True).start()
    return {"run_id": run.id, "status": "running"}


@router.get("/runs")
async def list_runs(domain: str = "goose", limit: int = 20,
                    db: Session = Depends(get_db),
                    _: User = Depends(require_admin)):
    """历次评测（倒序），趋势图数据源。指标与题目内容均收归管理员。"""
    rows = db.execute(
        select(EvaluationRun)
        .where(EvaluationRun.domain == domain)
        .order_by(EvaluationRun.id.desc())
        .limit(limit)
    ).scalars().all()
    return {"runs": [_run_out(r) for r in rows]}


@router.get("/runs/latest")
async def latest_run(domain: str = "goose", db: Session = Depends(get_db),
                     _: User = Depends(require_admin)):
    """最近一次评测（含 running 的——前端靠它轮询进度）。没有则 run=null。"""
    row = db.execute(
        select(EvaluationRun)
        .where(EvaluationRun.domain == domain)
        .order_by(EvaluationRun.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    return {"run": _run_out(row) if row else None}


@router.get("/runs/{run_id}")
async def run_detail(run_id: int, db: Session = Depends(get_db),
                     _: User = Depends(require_admin)):
    """某次评测的逐题明细（含答案全文、来源、判分）。"""
    run = db.get(EvaluationRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="评测记录不存在")
    details = db.execute(
        select(EvaluationDetail)
        .where(EvaluationDetail.run_id == run_id)
        .order_by(EvaluationDetail.qid.asc())
    ).scalars().all()
    return {
        "run": _run_out(run),
        "details": [
            {
                "qid": d.qid, "type": d.type, "question": d.question,
                "answer": d.answer, "sources": d.sources or [], "judge": d.judge or {},
                "selfcheck": d.selfcheck or {},
                "hit_at_5": bool(d.hit_at_5), "first_relevant_rank": d.first_relevant_rank,
                "refused": bool(d.refused),
                "refused_ok": None if d.refused_ok is None else bool(d.refused_ok),
                "kw_matched": d.kw_matched or [],
                "kw_hit": None if d.kw_hit is None else bool(d.kw_hit),
                "answer_score": d.answer_score,
                "answer_missing": d.answer_missing or [],
                "answer_forbidden": d.answer_forbidden or [],
                "attempts": d.attempts, "elapsed_ms": d.elapsed_ms,
            }
            for d in details
        ],
    }
