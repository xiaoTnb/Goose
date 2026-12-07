"""M2 单元测试 — chunker（纯函数，无任何依赖）。

运行：cd backend && uv run pytest tests/ -v
"""
from app.ingest.chunker import chunk_text


def test_简单标题区块():
    """标题 + 正文（单换行）→ 一块，title/text 分离。"""
    r = chunk_text("# 第一章 鹅的迁徙\n鹅每年秋天会向南迁徙，通常会排成 V 字形队列。")
    assert len(r) == 1
    assert r[0]["title"] == "第一章 鹅的迁徙"
    assert "鹅每年秋天" in r[0]["text"]


def test_空行分节_并切出多个标题():
    """多个 # 标题，每节独立，互不串正文。"""
    text = "# 甲\n\n正文甲\n\n# 乙\n\n正文乙\n"
    r = chunk_text(text)
    assert [c["title"] for c in r] == ["甲", "乙"]
    assert "正文乙" in r[1]["text"] and "正文甲" not in r[1]["text"]


def test_超长段落按句切块_且块间有重叠():
    para = "句子一。" * 300   # 900 字 > 600
    r = chunk_text(para, max_chars=600, overlap=80)
    assert len(r) >= 2
    # 相邻块有 overlap：后一块开头应含前一块结尾的尾字
    assert r[0]["text"][-80:] in r[1]["text"]


def test_全部是标题_返回空():
    assert chunk_text("# 只有标题\n# 没有正文\n") == []


def test_段落聚合后严格不超过上限():
    """保留重叠时也不能把 550 字的新段撑成 600 字以上。"""
    text = "甲" * 100 + "\n\n" + "乙" * 550
    r = chunk_text(text, max_chars=600, overlap=80)
    assert [len(c["text"]) for c in r] == [100, 600]
    assert all(len(c["text"]) <= 600 for c in r)


def test_超长段落不会重复输出之前的正文():
    short = "前文。" * 20
    long = "长句。" * 300
    r = chunk_text(short + "\n\n" + long, max_chars=600, overlap=80)
    assert sum(c["text"] == short for c in r) == 1
    assert all(len(c["text"]) <= 600 for c in r)


def test_识别常见纯文本章节标题():
    text = "1.1.2 面向领域的语义分块策略\n正文内容。\n\n第二章 疫病知识库\n另一段正文。"
    r = chunk_text(text)
    assert [c["title"] for c in r] == ["1.1.2 面向领域的语义分块策略", "第二章 疫病知识库"]


def test_非法分块参数会被拒绝():
    import pytest

    with pytest.raises(ValueError):
        chunk_text("正文", max_chars=0, overlap=0)
    with pytest.raises(ValueError):
        chunk_text("正文", max_chars=100, overlap=100)
