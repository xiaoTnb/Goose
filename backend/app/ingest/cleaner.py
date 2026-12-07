"""入库前的确定性文本清洗与块级去重。

只处理不会改变知识含义的格式噪声；去重使用规范化副本计算键，最终入库正文
仍保留首次出现块的原始写法，避免为了去重而改写专业内容。
"""
from __future__ import annotations

import re
import unicodedata


_INVISIBLE_TRANSLATION = str.maketrans(
    {
        "\ufeff": None,  # BOM / 零宽不换行空格
        "\u200b": None,  # 零宽空格
        "\u200c": None,  # 零宽非连接符
        "\u200d": None,  # 零宽连接符
        "\u2060": None,  # 单词连接符
        "\u00a0": " ",  # 不换行空格
        "\u3000": " ",  # 全角空格
    }
)


def clean_text(text: str) -> tuple[str, dict[str, int]]:
    """清理解析文本中的确定性格式噪声，并返回可观测统计。

    清洗范围刻意保持保守：统一换行，去除常见零宽字符，规范特殊空格，
    删除行尾空白并压缩三个及以上连续空行。不会做纠错、摘要或语义改写。
    """
    input_chars = len(text)
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n")
    cleaned = cleaned.translate(_INVISIBLE_TRANSLATION)
    cleaned = "\n".join(re.sub(r"[ \t]+$", "", line) for line in cleaned.split("\n"))
    cleaned = re.sub(r"\n(?:[ \t]*\n){2,}", "\n\n", cleaned).strip()
    return cleaned, {
        "input_chars": input_chars,
        "cleaned_chars": len(cleaned),
    }


def canonical_content_key(text: str) -> str:
    """生成仅用于精确去重的格式规范化键，不作为入库正文。

    NFKC 可统一全角/半角及兼容字符；空白折叠让换行、空格和制表符差异
    不再制造伪重复。大小写、标点和词序仍保留，因此不会扩展为模糊语义去重。
    """
    key = unicodedata.normalize("NFKC", text.translate(_INVISIBLE_TRANSLATION))
    return re.sub(r"\s+", " ", key).strip()


def deduplicate_chunks(chunks: list[dict]) -> tuple[list[dict], int]:
    """按规范化内容键稳定去重，保留首次出现块及原有顺序。"""
    seen: set[str] = set()
    unique: list[dict] = []
    for chunk in chunks:
        key = canonical_content_key(chunk["text"])
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(chunk)
    return unique, len(chunks) - len(unique)
