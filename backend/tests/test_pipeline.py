"""M2 集成测试 — pipeline（库里 CRUD + 审核开关 + dedup）。

用 monkeypatch 把真向量化换成假向量，隔离网络、不耗额度，专测 chroma 逻辑。
真实端到端（真 _embed）再另写一个不含此替换的用例（也要有 key，暂不默认跑）。
"""
import random

import pytest

import app.ingest.pipeline as pl


@pytest.fixture(autouse=True)
def fake_embed(monkeypatch):
    """全局替换向量化为假向量（同维随机，保持 chroma 兼容）。"""
    random.seed(7)

    def _fe(texts):
        return [[random.random() for _ in range(8)] for _ in texts]

    monkeypatch.setattr(pl, "_embed", _fe)


@pytest.fixture
def isolated_vector_store(tmp_path, monkeypatch):
    """测试必须使用临时 Chroma 目录，绝不能清理开发者的真实知识库。"""
    monkeypatch.setattr(pl, "_VECTOR_DIR", tmp_path / "chroma")


@pytest.fixture
def sample_md(tmp_path):
    p = tmp_path / "sample.md"
    p.write_text("# 分类一\n\n这是第一类内容。\n\n# 分类二\n\n这是第二类内容。\n", encoding="utf-8")
    return p


@pytest.fixture
def clean_goose_kb(isolated_vector_store):
    """每个用例前后清空 goose_kb，保证互不污染。"""
    client = pl._client()
    try:
        client.delete_collection("goose_kb")
    except Exception:
        pass
    yield
    try:
        client.delete_collection("goose_kb")
    except Exception:
        pass


def test_入库_列表_审核_过滤_全链路(fake_embed, sample_md, clean_goose_kb):
    r = pl.ingest_document(sample_md)
    assert r["chunks"] == 2
    assert len(pl.list_documents()) == 1
    assert len(pl.list_documents(status="pending")) == 1

    pl.review_document(r["doc_id"], "approved")
    assert len(pl.list_documents(status="approved")) == 1
    assert len(pl.list_documents(status="pending")) == 0


@pytest.fixture
def shared_docs(tmp_path):
    """两份不同文档，但含一段完全相同的正文 → 用来验证跨文档撞块的隔离。"""
    a = tmp_path / "a.md"
    a.write_text("# 一节\n\n共享正文段落。\n\n# 甲特有\n\n甲的内容。\n", encoding="utf-8")
    b = tmp_path / "b.md"
    b.write_text("# 另一节\n\n共享正文段落。\n\n# 乙特有\n\n乙的内容。\n", encoding="utf-8")
    return a, b


def test_跨文档共享块_状态互不污染(fake_embed, shared_docs, clean_goose_kb):
    a, b = shared_docs
    ra = pl.ingest_document(a)
    rb = pl.ingest_document(b)
    assert len(pl.list_documents()) == 2          # 方案B：两份都存，不因共享块而互相顶替

    pl.review_document(ra["doc_id"], "approved")
    pl.review_document(rb["doc_id"], "rejected")

    a_status = {m["status"] for m in
                pl._collection("goose", pl._client())
                .get(where={"doc_id": ra["doc_id"]}, include=["metadatas"])["metadatas"]}
    assert a_status == {"approved"}, "A 的块不因 B rejected 被串改"


def test_rejected_不出现在approved(fake_embed, sample_md, clean_goose_kb):
    r = pl.ingest_document(sample_md)
    pl.review_document(r["doc_id"], "rejected")
    assert pl.list_documents(status="approved") == []
    assert len(pl.list_documents(status="rejected")) == 1


def test_review_非法状态报错(fake_embed, sample_md, clean_goose_kb):
    import pytest as _pt
    r = pl.ingest_document(sample_md)
    with _pt.raises(ValueError):
        pl.review_document(r["doc_id"], "bogus")


def test_格式差异重复块_稳定去重并返回统计(fake_embed, tmp_path, clean_goose_kb):
    p = tmp_path / "format-duplicates.md"
    p.write_text(
        "# 第一处\n\nＡ型流感 风险高。\n\n# 第二处\n\nA型流感\t风险高。\n",
        encoding="utf-8",
    )

    result = pl.ingest_document(p)

    assert result["chunks"] == 1
    assert result["cleaning"]["chunks_before_dedup"] == 2
    assert result["cleaning"]["chunks_after_dedup"] == 1
    assert result["cleaning"]["duplicates_removed"] == 1
    preview = pl.get_preview(result["doc_id"])
    assert preview["chunks"][0]["text"] == "Ａ型流感 风险高。"
