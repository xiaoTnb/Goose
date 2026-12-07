"""确定性文本清洗与稳定去重测试。"""
from app.ingest.cleaner import canonical_content_key, clean_text, deduplicate_chunks


def test_clean_text_清理不可见字符和多余空行但不改写正文():
    raw = "\ufeff鹅病\u200b防控\r\n第一行　内容   \r\n\r\n \r\n第二行"
    cleaned, stats = clean_text(raw)

    assert cleaned == "鹅病防控\n第一行 内容\n\n第二行"
    assert stats["input_chars"] == len(raw)
    assert stats["cleaned_chars"] == len(cleaned)


def test_canonical_key_只消除格式差异():
    assert canonical_content_key("Ａ型流感\n风险 高") == canonical_content_key("A型流感 风险\t高")
    assert canonical_content_key("A型流感风险高") != canonical_content_key("A型流感风险低")


def test_deduplicate_chunks_保留首次出现的原文与顺序():
    chunks = [
        {"title": "首次", "text": "Ａ型流感\n风险 高"},
        {"title": "其他", "text": "鹅副黏病毒"},
        {"title": "重复", "text": "A型流感 风险\t高"},
    ]

    unique, removed = deduplicate_chunks(chunks)

    assert unique == chunks[:2]
    assert removed == 1
