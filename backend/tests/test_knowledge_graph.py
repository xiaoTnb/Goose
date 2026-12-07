from pathlib import Path

import pytest

from app.core.knowledge_graph import (
    GraphIndex,
    Neo4jGraphStore,
    NetworkXGraphStore,
    _build_store,
    search_graph,
)


@pytest.fixture
def graph_file(tmp_path: Path) -> Path:
    path = tmp_path / "graph.yaml"
    path.write_text(
        """
entities:
  - id: a
    name: 实体甲
    type: subject
    aliases: [甲别名]
  - id: b
    name: 实体乙
    type: object
  - id: c
    name: 实体丙
    type: object
relations:
  - source: a
    target: b
    type: first
    label: 第一关系
    evidence: 甲和乙存在第一关系。
    source_document: sample.md
  - source: b
    target: c
    type: second
    label: 第二关系
    evidence: 乙和丙存在第二关系。
    source_document: sample.md
""".strip(),
        encoding="utf-8",
    )
    return path


def test_实体规范名和别名都能命中(graph_file):
    graph = GraphIndex.from_file(graph_file)
    assert graph.search("实体甲是什么", max_hops=1)[0]["entity"] == "实体甲"
    assert graph.search("甲别名是什么", max_hops=1)[0]["entity"] == "实体甲"


def test_多跳检索按配置扩展(graph_file):
    graph = GraphIndex.from_file(graph_file)
    one_hop = graph.search("实体甲", max_hops=1, top_k=10)
    two_hops = graph.search("实体甲", max_hops=2, top_k=10)
    assert len(one_hop) == 1
    assert len(two_hops) == 2
    assert any("实体丙" in hit["text"] for hit in two_hops)


def test_运行时使用networkx有向图并计算社区(graph_file):
    graph = GraphIndex.from_file(graph_file)
    assert isinstance(graph, NetworkXGraphStore)
    assert graph.graph.is_directed()
    assert set(graph.communities) == {"a", "b", "c"}


def test_不沿入边反向扩展到共享措施关联的其他疾病():
    path = Path(__file__).parents[1] / "app/domains/goose/knowledge/goose_graph.yaml"
    graph = GraphIndex.from_file(path)
    hits = graph.search("鹅副粘病毒病", max_hops=2, top_k=20)
    text = "\n".join(hit["text"] for hit in hits)
    assert "鹅副粘病毒病" in text
    assert "大肠杆菌病" not in text
    assert "浆膜炎" not in text


def test_未知实体返回空(graph_file):
    assert GraphIndex.from_file(graph_file).search("完全无关的问题") == []


def test_关系引用未知实体时拒绝加载(tmp_path):
    path = tmp_path / "broken.yaml"
    path.write_text(
        """
entities:
  - {id: a, name: A, type: subject}
relations:
  - {source: a, target: missing, type: bad, label: bad}
""".strip(),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="未知实体"):
        GraphIndex.from_file(path)


def test_领域图谱关闭时不读取文件(monkeypatch):
    monkeypatch.setattr(
        "app.domains.config.load_domain",
        lambda _domain: {"retrieve": {"knowledge_graph": {"enable": False}}},
    )
    assert search_graph("任意问题", "test") == []


def test_图谱加载失败时安全降级(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "app.domains.config.load_domain",
        lambda _domain: {
            "retrieve": {
                "knowledge_graph": {
                    "enable": True,
                    "provider": "networkx",
                    "data_file": "missing.yaml",
                }
            }
        },
    )
    monkeypatch.setattr(
        "app.core.knowledge_graph.resolve_domain_file",
        lambda *_args: tmp_path / "missing.yaml",
    )
    assert search_graph("任意问题", "test") == []


def test_provider可切换到neo4j适配器(monkeypatch):
    sentinel = object()
    monkeypatch.setattr(
        Neo4jGraphStore,
        "from_config",
        classmethod(lambda _cls, _config, _domain: sentinel),
    )
    assert _build_store("goose", {"provider": "neo4j", "neo4j": {}}) is sentinel
