"""资料加工流水线 — 归属 M2。交付给 M4 的四个函数就在这里。
契约：CONTRACT §5（OCR 后台任务）、§3.1（入库格式）。
"""
from __future__ import annotations


def ingest_document(file_path: str, domain: str) -> dict:
    """解析→切块→向量化→入库。成功返回 doc_id。"""
    raise NotImplementedError("M2 实现")


def list_documents(status: str | None = None) -> list:
    raise NotImplementedError("M2 实现")


def get_preview(doc_id: str) -> dict:
    """OCR 文档带 ocr_used 标记。"""
    raise NotImplementedError("M2 实现")


def review_document(doc_id: str, status: str) -> dict:
    """status: approved | rejected。"""
    raise NotImplementedError("M2 实现")