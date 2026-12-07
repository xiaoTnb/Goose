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


def test_query理解输出规范化问题与结构化病例(monkeypatch):
    from app.core import nodes

    captured = {}

    def fake_call_llm(**kwargs):
        captured.update(kwargs)
        return '''```json
        {
          "active_query": "25日龄雏鹅腹泻且死亡率上升，应排查哪些疫病并如何送检？",
          "query_profile": {
            "intent": "disease_diagnosis",
            "species": "鹅",
            "age": "25日龄",
            "symptoms": ["腹泻"],
            "mortality": "死亡率上升",
            "risk_factors": ["未完成免疫"],
            "missing_critical_fields": ["具体死亡率"]
          }
        }
        ```'''

    monkeypatch.setattr(nodes, "call_llm", fake_call_llm)
    monkeypatch.setattr(nodes, "resolve_model", lambda *_: "qwen-turbo")

    result = nodes.query_understand({
        "domain": "goose",
        "query": "它拉稀了，咋送检？",
        "active_query": "图片显示一只雏鹅泄殖腔周围有稀便，用户询问如何送检",
        "history": [{"q": "这批鹅25日龄，还没打完疫苗", "a": "请继续观察"}],
    })

    assert result["query_understood"] is True
    assert result["query_profile"]["symptoms"] == ["腹泻"]
    assert result["query_profile"]["age"] == "25日龄"
    assert "如何送检" in result["active_query"]
    assert "泄殖腔周围有稀便" in captured["user"]
    assert "还没打完疫苗" in captured["user"]


def test_query理解非法JSON时安全退回当前问法(monkeypatch):
    from app.core import nodes

    monkeypatch.setattr(nodes, "call_llm", lambda **_: "这不是JSON")
    monkeypatch.setattr(nodes, "resolve_model", lambda *_: "qwen-turbo")

    result = nodes.query_understand({
        "domain": "goose",
        "query": "原始问题",
        "active_query": "图片转写后的检索问题",
        "history": [],
    })

    assert result["active_query"] == "图片转写后的检索问题"
    assert result["query_profile"] == {}
    assert result["query_understood"] is False
    assert result["query_understand_error"]


def test_query理解模型失败不阻断主流程(monkeypatch):
    from app.core import nodes

    def fail(**_):
        raise RuntimeError("模型暂时不可用")

    monkeypatch.setattr(nodes, "call_llm", fail)
    monkeypatch.setattr(nodes, "resolve_model", lambda *_: "qwen-turbo")

    result = nodes.query_understand({
        "domain": "goose",
        "query": "小鹅拉稀怎么办",
        "active_query": "小鹅拉稀怎么办",
        "history": [],
    })

    assert result["active_query"] == "小鹅拉稀怎么办"
    assert result["query_understood"] is False
    assert "模型暂时不可用" in result["query_understand_error"]
