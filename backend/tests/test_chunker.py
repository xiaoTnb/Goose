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