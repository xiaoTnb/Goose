"""解析器 — 归属 M2。各格式读成纯文本。chunker.py 为纯 Python 不依赖第三方库。

pdf: 每页提取字数 < 20 → 判定扫描件 → PyMuPDF 渲染 + qwen-vl 提字。
"""
from __future__ import annotations


def parse_to_text(file_path: str) -> str:
    raise NotImplementedError("M2 实现")