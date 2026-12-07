"""M3+ 单元测试 — 混合检索、RRF 与图谱通道（不碰真实向量库）。

运行：cd backend && uv run pytest tests/test_retrievers.py -v
"""
import app.core.retrievers as retrievers
from app.core.retrievers import _tokenize, rrf_fuse, rrf_fuse_many


# ---------------- _tokenize：jieba 分词 + 意义过滤 ----------------

def test_分词_中文切出有意义token():
    tokens = _tokenize("鹅的饲养管理")
    assert len(tokens) > 0
    assert all(t.strip() for t in tokens)


def test_分词_纯数字标点全丢弃():
    """'3 ???' 这类无意义输入不给 BM25 任何 token（防矮子拔将军）。"""
    assert _tokenize("3 ??? 。。。") == []


def test_分词_数字token被过滤_中文保留():
    tokens = _tokenize("饲养3只鹅")
    assert "3" not in tokens
    assert "饲养" in tokens
    assert any("鹅" in t for t in tokens)


def test_分词_统一转小写():
    tokens = _tokenize("Qwen VL")
    assert "qwen" in tokens
    assert all(t == t.lower() for t in tokens)


# ---------------- rrf_fuse：排名融合 ----------------

def test_rrf_双通道命中块排最前():
    a = [{"text": "块A", "score": 0.9}, {"text": "块B", "score": 0.8}]
    b = [{"text": "块C", "score": 1.0}, {"text": "块A", "score": 0.7}]
    r = rrf_fuse(a, b, top_k=3)
    # 块A 两路都命中（a 路 rank0 + b 路 rank1），融合分最高必须排第一
    assert r[0]["text"] == "块A"
    assert r[0]["score"] == round(1 / 61 + 1 / 62, 4)
    scores = {x["text"]: x["score"] for x in r}
    assert scores["块B"] == round(1 / 62, 4)   # 只在 a 路 rank1
    assert scores["块C"] == round(1 / 61, 4)   # 只在 b 路 rank0


def test_rrf_top_k截断():
    a = [{"text": f"块{i}", "score": 1.0} for i in range(5)]
    assert len(rrf_fuse(a, [], top_k=3)) == 3


def test_rrf_一通道为空退化为另一通道():
    a = [{"text": "块A", "score": 0.9}, {"text": "块B", "score": 0.8}]
    r = rrf_fuse(a, [], top_k=5)
    assert [x["text"] for x in r] == ["块A", "块B"]


def test_rrf_同文本块合并不重复():
    a = [{"text": "同一段", "score": 0.9}]
    b = [{"text": "同一段", "score": 0.5}]
    assert len(rrf_fuse(a, b, top_k=5)) == 1


def test_rrf_支持图谱第三通道():
    vector = [{"text": "向量块", "score": 0.8, "channel": "vector"}]
    bm25 = [{"text": "关键词块", "score": 1.0, "channel": "bm25"}]
    graph = [{"text": "图谱事实", "score": 0.9, "channel": "graph"}]
    result = rrf_fuse_many([vector, bm25, graph], top_k=3)
    assert {item["text"] for item in result} == {"向量块", "关键词块", "图谱事实"}
    assert next(item for item in result if item["text"] == "图谱事实")["channels"] == ["graph"]


def test_hybrid_retrieve_调用知识图谱通道(monkeypatch):
    monkeypatch.setattr(
        retrievers,
        "load_domain",
        lambda _domain: {"retrieve": {"min_score": 0.4}},
    )
    monkeypatch.setattr(
        retrievers,
        "retrieve",
        lambda *args, **kwargs: [{"text": "向量块", "title": "v", "source": "v", "score": 0.8}],
    )
    monkeypatch.setattr(
        retrievers,
        "bm25_retrieve",
        lambda *args, **kwargs: [{"text": "关键词块", "title": "b", "source": "b", "score": 1.0}],
    )
    monkeypatch.setattr(
        retrievers,
        "search_graph",
        lambda *args, **kwargs: [{"text": "图谱事实", "title": "g", "source": "g", "score": 0.9, "channel": "graph"}],
    )

    result = retrievers.hybrid_retrieve("查询", domain="demo", top_k=3)

    assert {item["text"] for item in result} == {"向量块", "关键词块", "图谱事实"}
