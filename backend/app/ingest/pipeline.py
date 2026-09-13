"""资料加工流水线 — 归属 M2。交付给 M4 的四个函数在这。

链路：parser 解析 → chunker 切块 → 向量化 → upsert 进 ChromaDB({domain}_kb)。
M2 只碰 ChromaDB（本地文件持久化到 data/vector/），MySQL 的 Document 登记簿
由 M4 建；文档元数据（含 status 审核开关）存在块 metadata 里，由本模块读写。
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from pathlib import Path

import chromadb

from app.domains.config import load_domain
from app.ingest import chunker, parser

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_VECTOR_DIR = _PROJECT_ROOT / "data" / "vector"   # ChromaDB 本地持久化目录

EMBED_MODEL = "text-embedding-v3"                 # DashScope 文本向量模型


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
    """文本 → 向量。每批调一次模型，别在循环里一个一个调（慢+烧钱）。"""
    import dashscope  # 惰性：llm 分组

    resp = dashscope.TextEmbedding.call(model=EMBED_MODEL, input=texts)
    if resp.status_code != 200:
        raise RuntimeError(f"向量化失败：{resp.code} {resp.message}")
    return [item["embedding"] for item in resp.output["embeddings"]]


def ingest_document(file_path: str | Path, domain: str = "goose") -> dict:
    """解析→切块→向量化→入库。成功返回 {doc_id, chunks, source}。"""
    source = Path(file_path).name
    text = parser.parse_to_text(file_path)          # ① 解析

    cfg = load_domain(domain)                       # 切块参数同样来自 config
    c = cfg["chunk"]
    chunks = chunker.chunk_text(text, max_chars=c["max_chars"], overlap=c["overlap"])  # ② 切块
    if not chunks:
        raise ValueError("文档没有可入库的正文内容（可能全是标题或空文）")

    doc_id = uuid.uuid4().hex                        # 每次上传给一个新 doc_id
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
            "status": "pending",                     # 新入库默认待审核（对引擎藏起来）
            "created_at": created_at,
        })

    vectors = _embed(docs)                           # ③ 向量化
    _collection(domain, _client()).upsert(
        ids=ids, documents=docs, embeddings=vectors, metadatas=metas,
    )
    return {"doc_id": doc_id, "chunks": len(chunks), "source": source}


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


def get_preview(doc_id: str, domain: str = "goose") -> dict:
    """取某文档的所有块，用于预览。"""
    col = _collection(domain, _client())
    got = col.get(where={"doc_id": doc_id}, include=["documents", "metadatas"])
    items = [
        {"title": got["metadatas"][i]["title"], "text": got["documents"][i]}
        for i in range(len(got["ids"]))
    ]
    return {"doc_id": doc_id, "chunks": items}


def review_document(doc_id: str, status: str, domain: str = "goose") -> dict:
    """审核：把某 doc 的所有块 status 改为 approved/rejected。可翻案。"""
    if status not in ("approved", "rejected"):
        raise ValueError("status 只能是 approved 或 rejected")
    col = _collection(domain, _client())
    ids = col.get(where={"doc_id": doc_id})["ids"]
    if not ids:
        raise KeyError(f"找不到 doc_id={doc_id}")
    metas = col.get(ids=ids, include=["metadatas"])["metadatas"]
    for m in metas:
        m["status"] = status
    col.update(ids=ids, metadatas=metas)
    return {"doc_id": doc_id, "status": status, "chunks": len(ids)}