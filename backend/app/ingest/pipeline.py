"""资料加工流水线 — 归属 M2。交付给 M4 的四个函数在这。

链路：parser 解析 → chunker 切块 → 向量化 → upsert 进 ChromaDB({domain}_kb)。
M2 只碰 ChromaDB（本地文件持久化到 store/），MySQL 的 Document 登记簿
由 M4 建；文档元数据（含 status 审核开关）存在块 metadata 里，由本模块读写。
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from pathlib import Path

import chromadb
from dotenv import load_dotenv

from app.domains.config import load_domain
from app.ingest import chunker, cleaner, parser

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_VECTOR_DIR = _PROJECT_ROOT / "store"             # ChromaDB 本地持久化目录

# 仓库根 .env（DASHSCOPE_API_KEY 等）。_embed 走 dashscope 原生 API 需要 key，
# 这里自加载，保证入库脚本独立运行也能拿到 key（与 llm.py 同口径）。
load_dotenv(Path(__file__).resolve().parents[3] / ".env")

EMBED_MODEL = "text-embedding-v3"                 # DashScope 文本向量模型
_EMBED_BATCH = 10                                 # 该模型单次调用的输入上限（超量分批）


def _client() -> chromadb.ClientAPI:
    return chromadb.PersistentClient(path=str(_VECTOR_DIR))


def _collection(domain: str, client) -> chromadb.Collection:
    """按领域拿集合，名字取自 config.yaml 的 collection，没有就建。"""
    cfg = load_domain(domain)
    return client.get_or_create_collection(
        cfg["collection"],
        metadata={"hnsw:space": "cosine"},   # 余弦距离：适合文本语义相似度
    )


def _embed(texts: list[str]) -> list[list[float]]:
    """文本 → 向量。text-embedding-v3 单次上限 10 条，超量分批调用。

    别在循环里一条一条调（慢+烧钱），也别一次性全塞（会超 batch 上限报
    InvalidParameter）。按 10 条一批切，结果按原顺序拼回。
    """
    import dashscope  # 惰性：llm 分组

    vectors: list[list[float]] = []
    for i in range(0, len(texts), _EMBED_BATCH):
        batch = texts[i:i + _EMBED_BATCH]
        resp = dashscope.TextEmbedding.call(model=EMBED_MODEL, input=batch)
        if resp.status_code != 200:
            raise RuntimeError(f"向量化失败：{resp.code} {resp.message}")
        vectors.extend(item["embedding"] for item in resp.output["embeddings"])
    return vectors


def ingest_document(file_path: str | Path, domain: str = "goose",
                    source_name: str | None = None,
                    status: str = "pending",
                    doc_id: str | None = None,
                    on_stage=None,
                    on_progress=None,
                    cached_ocr_only: bool = False) -> dict:
    """解析→切块→向量化→入库。成功返回 {doc_id, chunks, source}。

    source_name：引用来源展示名（M6 上传时传原始文件名，落盘文件带 uuid 前缀防重名）。
    status：块入库时的检索状态。审核通过后才入库的传 "approved"（检索立即可见）；
            走「先入库后审核」旧路径的传默认 "pending"（对引擎暂时藏起来）。
    doc_id：调用方指定的文档 id（M6 在登记阶段就生成，审核通过时才入库，
            两边必须用同一个 id 才能对上登记簿）。不传则现场生成。
    on_stage：可选回调 fn(stage)，进入每个阶段时上报真实进度
              （parse / chunk / embed / write），供管理端轮询展示。
    on_progress：可选回调 fn(progress)，上报页数/知识块/向量批次进度。
    cached_ocr_only：只用本地已有的 OCR 页缓存，不再调用远程 OCR。
    """
    def _stage(name: str) -> None:
        if on_stage:
            try:
                on_stage(name)
            except Exception:
                pass                      # 进度上报失败不能拖垮入库

    source = source_name or Path(file_path).name
    _stage("parse")
    raw_text = parser.parse_to_text(
        file_path, cached_ocr_only=cached_ocr_only, on_progress=on_progress,
    )  # ① 解析
    text, cleaning_stats = cleaner.clean_text(raw_text)   # ② 确定性清洗（不改写语义）

    _stage("chunk")
    cfg = load_domain(domain)                       # 切块参数同样来自 config
    c = cfg["chunk"]
    chunks = chunker.chunk_text(text, max_chars=c["max_chars"], overlap=c["overlap"])  # ③ 切块
    chunks_before_dedup = len(chunks)
    # ④ 去重：用格式规范化副本比对，识别全/半角、零宽字符和空白差异；
    #    实际入库仍保留首次出现块的原文及顺序，不做高风险的模糊语义去重。
    chunks, duplicates_removed = cleaner.deduplicate_chunks(chunks)
    if not chunks:
        raise ValueError("文档没有可入库的正文内容（可能全是标题或空文）")

    if on_progress:
        try:
            on_progress({"phase": "chunk", "unit": "chunk", "processed": len(chunks),
                         "total": len(chunks)})
        except Exception:
            pass

    doc_id = doc_id or uuid.uuid4().hex              # 每次入库一个独立 doc_id
    created_at = datetime.now(timezone.utc).isoformat()

    ids, docs, metas = [], [], []
    for c in chunks:
        # id = md5(doc_id + 内容)：掺入文档身份 → 每文档块唯一，跨文档状态隔离。
        # 代价：不同文档含完全相同文本会各存一份（放弃"跨文档去重/重传覆盖"）。
        ids.append(hashlib.md5(f"{doc_id}:{c['text']}".encode("utf-8")).hexdigest())
        docs.append(c["text"])
        metas.append({
            "title": c["title"],
            "doc_id": doc_id,
            "source": source,
            "ocr_used": False,                       # 扫描件跟踪后续可导通，先固定 False
            "status": status,                        # 检索门禁读它（approved 才可见）
            "created_at": created_at,
        })

    _stage("embed")
    vectors = _embed(docs)                           # ⑤ 向量化
    if on_progress:
        try:
            on_progress({"phase": "embed", "unit": "chunk", "processed": len(docs),
                         "total": len(docs)})
        except Exception:
            pass
    _stage("write")
    _collection(domain, _client()).upsert(
        ids=ids, documents=docs, embeddings=vectors, metadatas=metas,
    )
    return {
        "doc_id": doc_id,
        "chunks": len(chunks),
        "source": source,
        "cleaning": {
            **cleaning_stats,
            "chunks_before_dedup": chunks_before_dedup,
            "chunks_after_dedup": len(chunks),
            "duplicates_removed": duplicates_removed,
        },
    }


def list_documents(domain: str = "goose", status: str | None = None) -> list:
    """按 doc_id 聚合返回文档列表，可按 status 过滤（pending/approved/rejected）。"""
    metas = _collection(domain, _client()).get(include=["metadatas"])["metadatas"]
    docs: dict[str, dict] = {}
    for m in metas:
        did = m["doc_id"]
        if did not in docs:
            docs[did] = {
                "doc_id": did, "source": m["source"],
                "status": m["status"], "chunks": 0, "created_at": m["created_at"],
            }
        docs[did]["chunks"] += 1
    result = list(docs.values())
    if status:
        result = [d for d in result if d["status"] == status]
    return sorted(result, key=lambda d: d["created_at"], reverse=True)


def document_chunk_count(doc_id: str, domain: str = "goose") -> int:
    """返回某登记文档在向量库中的真实块数，用于与 MySQL 状态对账。"""
    return len(_collection(domain, _client()).get(where={"doc_id": doc_id})["ids"])


def get_preview(doc_id: str, domain: str = "goose") -> dict:
    """取某文档的所有块，用于预览。"""
    col = _collection(domain, _client())
    got = col.get(where={"doc_id": doc_id}, include=["documents", "metadatas"])
    items = [
        {"title": got["metadatas"][i]["title"], "text": got["documents"][i]}
        for i in range(len(got["ids"]))
    ]
    return {"doc_id": doc_id, "chunks": items}


def set_chunk_status(doc_id: str, status: str, domain: str = "goose") -> dict:
    """把某 doc 的所有块 status 改掉（可翻案）。检索门禁只认 approved。

    status 取值：
      approved —— 审核通过且参与检索（引擎可见）
      rejected —— 审核拒绝（引擎不可见）
      hidden   —— 审核通过但管理员关了检索开关（引擎不可见，块仍留在库里）
      pending  —— 待审核、未入库（正常流程不会用到，留给旧路径兜底）
    """
    if status not in ("approved", "rejected", "hidden", "pending"):
        raise ValueError("status 只能是 approved / rejected / hidden / pending")
    col = _collection(domain, _client())
    ids = col.get(where={"doc_id": doc_id})["ids"]
    if not ids:
        raise KeyError(f"找不到 doc_id={doc_id}")
    metas = col.get(ids=ids, include=["metadatas"])["metadatas"]
    for m in metas:
        m["status"] = status
    col.update(ids=ids, metadatas=metas)
    return {"doc_id": doc_id, "status": status, "chunks": len(ids)}


def review_document(doc_id: str, status: str, domain: str = "goose") -> dict:
    """兼容旧签名的审核入口（等价 set_chunk_status）。"""
    return set_chunk_status(doc_id, status, domain)


def delete_document(doc_id: str, domain: str = "goose") -> dict:
    """删除：把某 doc 的所有块从向量库清掉（MySQL 登记行/源文件由调用方管理）。"""
    col = _collection(domain, _client())
    ids = col.get(where={"doc_id": doc_id})["ids"]
    if ids:
        col.delete(ids=ids)
    return {"doc_id": doc_id, "deleted": len(ids)}
