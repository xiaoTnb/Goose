"""节点编排的纯逻辑测试。"""


def test_看图后的理解节点不覆盖视觉检索词(monkeypatch):
    from app.core import nodes

    monkeypatch.setattr(
        nodes,
        "call_llm",
        lambda **_: (_ for _ in ()).throw(AssertionError("看图轮不应再次调用理解模型")),
    )

    result = nodes.contextualize({
        "vision_used": True,
        "domain": "goose",
        "history": [{"q": "上一轮", "a": "上一答"}],
        "query": "这只鹅有病吗",
        "active_query": "鹅瘫卧、头颈低垂，询问是否有病",
    })

    assert result == {}
