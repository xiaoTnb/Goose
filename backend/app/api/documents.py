"""文档管理 — 上传 / 投稿 / 审核 / 检索开关 / 入库（管理线 + 普通用户投稿）。

本次改造的核心：把「上传」和「入库」拆成两件事。

  ┌─ 维度一：审核（域级策略 + 文件状态）
  │   域级策略 domain_settings.need_review 决定该领域的上传要不要人工审核。
  │     需审（默认）：上传/投稿 → 只登记 + 落盘（status=pending, ingested=False），
  │                   向量库里一条块都没有；管理员点「通过」→ 这时才
  │                   解析→分块→向量化→入库（ingested=True）。
  │     免审：上传 → 直接就着落盘文件入库（status=approved, ingested=True）。
  │   rejected：审核拒绝，不动向量库。
  │
  └─ 维度二：检索开关（文件级）
      documents.searchable —— 已入库的文件是否参与问答检索。
      落到向量库 = Chroma 块 metadata.status：approved（参与）/ hidden（不参与）。
      检索门禁在 core/retrievers.py，只认 approved，所以 hidden 天然搜不到。

权限：
  /upload、/policy、/status、/ingest、/searchable、/preview、DELETE  → admin
  /submit（投稿）、/mine（我的投稿）、/withdraw                     → 任意登录用户

存量兼容：改造前上传的文档块已经在 Chroma 里，迁移把它们标成 ingested=1 +
searchable=1，审核通过时只翻状态、不重复入库。
"""
from __future__ import annotations

import re
from datetime import datetime
from functools import partial
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import get_current_user, require_admin
from app.ingest import pipeline
from app.models.common import get_db
from app.models.document import Document
from app.models.setting import DomainSetting
from app.models.user import User

router = APIRouter(prefix="/api/documents", tags=["文档"])

# 知识库源文件落盘目录：domains/{domain}/knowledge/（项目约定）
_DOMAINS_DIR = Path(__file__).resolve().parents[1] / "domains"
_ALLOWED_SUFFIX = {".md", ".txt", ".docx", ".pdf"}
_MAX_FILE_BYTES = 300 * 1024 * 1024     # 300MB
_STATUSES = ("pending", "approved", "rejected")
_UNSAFE_CHARS = re.compile(r'[\\/:*?"<>|]')

# 入库进行中的真实阶段（documents.py 进程内登记表）：
# {文档行 id: "parse"|"chunk"|"embed"|"write"}，前端轮询 /{row_id}/ingest-stage 用。
# 单进程部署够用；重启即清空，无副作用（进度条本就是一次性的）。
_INGEST_STAGE: dict[int, str] = {}
# 进程内实时进度：页面切换不影响后台任务，回来后可重新接管轮询。
# 不落库是为了不改变当前入库事务；服务重启后以 documents 登记状态为准。
_INGEST_PROGRESS: dict[int, dict] = {}


def _doc_out(d: Document) -> dict:
    """列表/单条响应体。state 是给前端直接用的派生展示态（省得前端自己拼逻辑）。"""
    if d.status == "rejected":
        state = "rejected"                       # 已拒绝
    elif d.status == "pending":
        state = "pending"                        # 待审核（还没入库）
    elif not d.ingested:
        state = "pending_ingest"                 # 已通过但还没入库（异常态，可重试）
    elif d.searchable:
        state = "live"                           # 已入库 · 检索中
    else:
        state = "hidden"                         # 已入库 · 检索已关
    return {
        "id": d.id, "domain": d.domain, "filename": d.filename, "doc_id": d.doc_id,
        "status": d.status, "state": state, "chunk_count": d.chunk_count,
        "ingested": bool(d.ingested), "searchable": bool(d.searchable),
        "need_review": bool(d.need_review),
        "uploader_name": d.uploader_name, "uploader_id": d.uploader_id,
        "error": d.error,
        "ingested_at": d.ingested_at.isoformat() if d.ingested_at else None,
        "created_at": d.created_at.isoformat() if d.created_at else None,
        "ingest_progress": _INGEST_PROGRESS.get(d.id),
    }


def _get_doc(db: Session, row_id: int) -> Document:
    doc = db.get(Document, row_id)
    if not doc:
        raise HTTPException(status_code=404, detail="文档不存在")
    return doc


def _need_review(db: Session, domain: str) -> bool:
    """域级审核策略。没配过 → 默认要审核（安全默认）。"""
    row = db.get(DomainSetting, domain)
    return True if row is None else bool(row.need_review)


def _reconcile(db: Session, domain: str) -> None:
    """对账自愈：Chroma 里有、登记簿里没有的文档（脚本直灌的存量）补登记。

    这些块本来就已入库，所以 ingested=True。
    """
    rows = db.execute(select(Document).where(Document.domain == domain)).scalars().all()
    known = {doc.doc_id for doc in rows}

    # MySQL 是登记簿，Chroma 才是检索事实。若进程异常/本地存储被清理，
    # 不能继续把文档显示成"已入库"，否则问答会静默退回联网搜索。
    repaired = False
    for doc in rows:
        if doc.ingested and pipeline.document_chunk_count(doc.doc_id, doc.domain) == 0:
            doc.ingested = False
            doc.chunk_count = 0
            doc.error = "向量库中未找到该文档的知识块，请点击“通过并入库”修复。"
            repaired = True
    if repaired:
        db.commit()

    for c in pipeline.list_documents(domain):
        if c["doc_id"] in known:
            continue
        db.add(Document(domain=domain, filename=c["source"], doc_id=c["doc_id"],
                        status=c["status"], chunk_count=c["chunks"], file_path=None,
                        ingested=True, searchable=(c["status"] == "approved")))
    db.commit()


def _save_upload(raw: bytes, original_name: str, domain: str) -> Path:
    """落盘：uuid 前缀防重名覆盖；引用来源仍用原始文件名。"""
    kdir = _DOMAINS_DIR / domain / "knowledge"
    kdir.mkdir(parents=True, exist_ok=True)
    safe_name = f"{uuid4().hex[:8]}-{_UNSAFE_CHARS.sub('_', original_name)}"
    saved = kdir / safe_name
    saved.write_bytes(raw)
    return saved


async def _read_upload(file: UploadFile) -> tuple[bytes, str]:
    original = Path(file.filename or "doc")
    if original.suffix.lower() not in _ALLOWED_SUFFIX:
        raise HTTPException(status_code=415, detail="只支持 md / txt / docx / pdf")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail="文件为空")
    if len(raw) > _MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="文件超过 300MB 上限")
    return raw, original.name


async def _do_ingest(doc: Document, db: Session, domain: str,
                     *, cached_ocr_only: bool = False) -> Document:
    """真正干活的一步：解析 → 分块 → 向量化 → 写向量库。慢（含 OCR / 远程 embedding）。

    前端在等响应期间轮询 /{row_id}/ingest-stage 点亮真实步骤，返回后拿真实块数落定。
    失败不吞：错误写进 doc.error，状态留在原处，管理员可重试。
    """
    if not doc.file_path:
        raise HTTPException(status_code=422, detail="源文件已丢失（存量登记文档无法重新入库）")
    path = Path(doc.file_path)
    if not path.exists():
        raise HTTPException(status_code=422, detail=f"源文件不存在：{path.name}")
    _INGEST_STAGE[doc.id] = "parse"
    _INGEST_PROGRESS[doc.id] = {"phase": "parse", "unit": "page", "processed": 0, "total": None}
    try:
        def on_progress(progress: dict) -> None:
            _INGEST_PROGRESS[doc.id] = dict(progress)

        result = await run_in_threadpool(
            pipeline.ingest_document, path, domain, doc.filename,
            "approved" if doc.searchable else "hidden", doc.doc_id,
            partial(_INGEST_STAGE.__setitem__, doc.id),
            on_progress,
            cached_ocr_only=cached_ocr_only,
        )
    except ValueError as exc:
        doc.error = str(exc)
        db.commit()
        raise HTTPException(status_code=422, detail=str(exc))
    except ImportError as exc:
        doc.error = f"解析依赖未安装：{exc}"
        db.commit()
        raise HTTPException(status_code=500, detail=f"解析依赖未安装（uv sync --extra doc）：{exc}")
    except Exception as exc:  # 向量化 / 向量库等运行期错误
        doc.error = str(exc)
        db.commit()
        raise HTTPException(status_code=500, detail=f"入库失败：{exc}")
    finally:
        _INGEST_STAGE.pop(doc.id, None)              # 无论成败与否，进度登记都要清
        _INGEST_PROGRESS.pop(doc.id, None)

    doc.ingested = True
    doc.chunk_count = result["chunks"]
    doc.ingested_at = datetime.now()
    doc.error = None
    db.commit()
    db.refresh(doc)
    return doc


@router.get("/{row_id}/ingest-stage")
async def get_ingest_stage(row_id: int, _: User = Depends(require_admin)):
    """入库进度真值：正在进行中的文档返回当前阶段，不在跑则返回空。"""
    return {"stage": _INGEST_STAGE.get(row_id), "progress": _INGEST_PROGRESS.get(row_id)}


# ============ 域级策略（审核开关）============

class PolicyBody(BaseModel):
    domain: str
    need_review: bool


@router.get("/policy")
async def get_policy(domain: str = "goose", db: Session = Depends(get_db),
                     _: User = Depends(require_admin)):
    """读域级策略：该领域的上传要不要审核。"""
    return {"domain": domain, "need_review": _need_review(db, domain)}


@router.put("/policy")
async def set_policy(body: PolicyBody, db: Session = Depends(get_db),
                     _: User = Depends(require_admin)):
    """改域级策略。开启审核 → 之后的上传只登记，通过后才向量化入库。"""
    row = db.get(DomainSetting, body.domain)
    if row is None:
        row = DomainSetting(domain=body.domain, need_review=body.need_review)
        db.add(row)
    else:
        row.need_review = body.need_review
    db.commit()
    return {"domain": body.domain, "need_review": body.need_review}


# ============ 列表 / 投稿 ============

@router.get("")
async def list_docs(domain: str = "goose", status: str = "",
                    db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """文档列表（管理视图主数据）。先对账补登记存量，再按域/状态过滤。"""
    _reconcile(db, domain)
    q = select(Document).where(Document.domain == domain).order_by(Document.id.desc())
    if status:
        if status not in _STATUSES:
            raise HTTPException(status_code=422, detail="status 只能是 pending/approved/rejected")
        q = q.where(Document.status == status)
    rows = db.execute(q).scalars().all()
    return {"domain": domain, "need_review": _need_review(db, domain),
            "documents": [_doc_out(d) for d in rows]}


@router.get("/mine")
async def my_submissions(db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    """我的投稿：普通用户跟踪自己上传的资料走到哪一步了（待审 / 已入库 / 被拒）。"""
    rows = db.execute(
        select(Document).where(Document.uploader_id == user.id).order_by(Document.id.desc())
    ).scalars().all()
    return {"documents": [_doc_out(d) for d in rows]}


@router.post("/submit")
async def submit(file: UploadFile = File(...), domain: str = Form("goose"),
                 db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """用户投稿：落盘 + 登记，**不入库**（等管理员审核）。

    普通用户投稿永远是「待审核」——免审域是给管理员自灌语料用的便利，
    不适用于外部来源的内容（UGC 必须先过审）。
    """
    raw, name = await _read_upload(file)
    saved = _save_upload(raw, name, domain)
    doc = Document(
        domain=domain, filename=name, doc_id=uuid4().hex,
        status="pending", chunk_count=0, file_path=str(saved),
        ingested=False, searchable=True, need_review=True,
        uploader_id=user.id, uploader_name=user.username,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return _doc_out(doc)


@router.post("/{row_id}/withdraw")
async def withdraw(row_id: int, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    """投稿人撤回自己还没被审的资料（已入库的不许自己删，要走管理员）。"""
    doc = _get_doc(db, row_id)
    if doc.uploader_id != user.id:
        raise HTTPException(status_code=403, detail="只能撤回自己投稿的资料")
    if doc.ingested or doc.status != "pending":
        raise HTTPException(status_code=400, detail="已进入审核流程的投稿不能自行撤回，请联系管理员")
    if doc.file_path:
        Path(doc.file_path).unlink(missing_ok=True)
    db.delete(doc)
    db.commit()
    return {"deleted": row_id}


@router.post("/upload")
async def upload(file: UploadFile = File(...), domain: str = Form("goose"),
                 db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """管理员上传：按域级策略决定「先审核」还是「直接入库」。

    需审域 → 只登记 + 落盘（向量库无块），点通过才入库；
    免审域 → 落盘后立刻解析/分块/向量化（status=approved，检索立即可见）。
    """
    raw, name = await _read_upload(file)
    saved = _save_upload(raw, name, domain)
    need_review = _need_review(db, domain)

    doc = Document(
        domain=domain, filename=name, doc_id=uuid4().hex,
        status="pending", chunk_count=0, file_path=str(saved),
        ingested=False, searchable=True, need_review=need_review,
        uploader_id=None, uploader_name=None,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    if not need_review:
        doc.status = "approved"
        db.commit()
        doc = await _do_ingest(doc, db, domain)
    return _doc_out(doc)


# ============ 审核 / 入库 / 检索开关 ============

class StatusBody(BaseModel):
    status: str


@router.put("/{row_id}/status")
async def review(row_id: int, body: StatusBody,
                 db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """审核。

    approved：需要审核的流程在这里才真正入库（解析→分块→向量化）；
              已入库的（免审域 / 存量 / 翻案）只翻状态。
    rejected：藏起来（已入库的把块标 rejected，没入库的什么都不用做）。可翻案。
    """
    if body.status not in ("approved", "rejected"):
        raise HTTPException(status_code=422, detail="status 只能是 approved 或 rejected")
    doc = _get_doc(db, row_id)

    if body.status == "rejected":
        doc.status = "rejected"
        db.commit()
        if doc.ingested:
            await run_in_threadpool(pipeline.set_chunk_status, doc.doc_id, "rejected", doc.domain)
        db.refresh(doc)
        return _doc_out(doc)

    # approved
    if not doc.ingested:
        doc.status = "approved"
        db.commit()
        doc = await _do_ingest(doc, db, doc.domain)
    else:
        await run_in_threadpool(
            pipeline.set_chunk_status, doc.doc_id,
            "approved" if doc.searchable else "hidden", doc.domain,
        )
        doc.status = "approved"
        db.commit()
        db.refresh(doc)
    return _doc_out(doc)


@router.post("/{row_id}/ingest")
async def reingest(row_id: int, db: Session = Depends(get_db),
                   _: User = Depends(require_admin)):
    """（重）入库：给入库失败的文档一个重试入口，不重复写块（同 doc_id upsert）。"""
    doc = _get_doc(db, row_id)
    if doc.ingested:
        if pipeline.document_chunk_count(doc.doc_id, doc.domain) > 0:
            raise HTTPException(status_code=400, detail="该文档已入库，如需刷新请先删除后重传")
        doc.ingested = False
        doc.chunk_count = 0
        doc.error = "检测到向量缺失，正在重新入库。"
        db.commit()
    doc = await _do_ingest(doc, db, doc.domain)
    doc.status = "approved"
    db.commit()
    db.refresh(doc)
    return _doc_out(doc)


@router.post("/{row_id}/ingest-cached")
async def ingest_cached_ocr(row_id: int, db: Session = Depends(get_db),
                            _: User = Depends(require_admin)):
    """仅用已有 OCR 缓存入库，不重试失败页的远程识别。"""
    doc = _get_doc(db, row_id)
    if doc.ingested and pipeline.document_chunk_count(doc.doc_id, doc.domain) > 0:
        raise HTTPException(status_code=400, detail="该文档已入库，不能重复写入")
    if doc.ingested:
        doc.ingested = False
        doc.chunk_count = 0
        db.commit()
    doc.status = "approved"
    db.commit()
    doc = await _do_ingest(doc, db, doc.domain, cached_ocr_only=True)
    return _doc_out(doc)


class SearchableBody(BaseModel):
    searchable: bool


@router.put("/{row_id}/searchable")
async def set_searchable(row_id: int, body: SearchableBody,
                         db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """检索开关：入库后单独控制是否被问答检索（不影响审核状态，块仍留在库里）。"""
    doc = _get_doc(db, row_id)
    if not doc.ingested:
        raise HTTPException(status_code=400, detail="该文档还没入库，先通过审核完成入库")
    await run_in_threadpool(
        pipeline.set_chunk_status, doc.doc_id,
        "approved" if body.searchable else "hidden", doc.domain,
    )
    doc.searchable = body.searchable
    db.commit()
    db.refresh(doc)
    return _doc_out(doc)


@router.get("/{row_id}/preview")
async def preview(row_id: int, db: Session = Depends(get_db),
                  _: User = Depends(require_admin)):
    """预览：拉该文档全部块（标题 + 正文）。没入库的文档没有块，前端提示先审核。"""
    doc = _get_doc(db, row_id)
    if not doc.ingested:
        return {"id": doc.id, "filename": doc.filename, "status": doc.status,
                "ingested": False, "doc_id": doc.doc_id, "chunks": []}
    data = pipeline.get_preview(doc.doc_id, doc.domain)
    data["id"] = doc.id
    data["filename"] = doc.filename
    data["status"] = doc.status
    data["ingested"] = True
    return data


@router.delete("/{row_id}")
async def remove(row_id: int, db: Session = Depends(get_db),
                 _: User = Depends(require_admin)):
    """删除：Chroma 全部块 + 登记簿行 + 源文件（我们上传落盘的才删，存量的 file_path 为空）。"""
    doc = _get_doc(db, row_id)
    if doc.ingested:
        pipeline.delete_document(doc.doc_id, doc.domain)
    if doc.file_path:
        Path(doc.file_path).unlink(missing_ok=True)
    db.delete(doc)
    db.commit()
    return {"deleted": row_id}
