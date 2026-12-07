"""切块器 — 归属 M2。纯 Python 纯函数：文本 -> 块列表，不碰 DB。

标题分节 + 段落贪心聚合，≤600 字/相邻块最多 80 字重叠。
注意：标题按"行"识别，支持 Markdown 标题与常见纯文本章节标记；
标题后紧跟正文时也会先切换知识单元归属，不会把正文并入标题。
"""
from __future__ import annotations

import re

MAX_CHARS = 600
OVERLAP = 80

_TEXT_HEADING_RE = re.compile(
    r"^(?:"
    r"第[0-9一二三四五六七八九十百]+[章节篇部]\s*\S+"
    r"|[0-9]+(?:\.[0-9]+){1,3}\s+\S+"
    r"|[一二三四五六七八九十]+、\s*\S+"
    r")$"
)


def _is_heading(line: str) -> bool:
    """识别 Markdown 标题及常见的纯文本章节标记。

    纯文本标题采用保守规则：行长不超过 80 字，且不能以句末标点结束，
    避免把普通正文中的编号或枚举误判为标题。
    """
    stripped = line.strip()
    if stripped.startswith("#"):
        return True
    if not stripped or len(stripped) > 80:
        return False
    if stripped.endswith(("。", "！", "？", "；", ".", "!", "?", ";")):
        return False
    return bool(_TEXT_HEADING_RE.fullmatch(stripped))


def _first_sentence(text: str, max_len: int = 20) -> str:
    """从文本里取第一句作块标题兜底（无 # 标题时用）。

    优先取第一个句读分隔符（。！？换行）之前的短句；找不到就整体截断。
    docx 纯文本转换后没有 # 章节，靠这里给每块一个可读标题，方便检索展示。
    """
    for marker in ("。", "！", "？", "\n"):
        idx = text.find(marker)
        if idx != -1:
            seg = text[: idx + 1].strip()
            return seg[:max_len]
    return text[:max_len].strip()


def _split_long(para: str, max_chars: int, overlap: int) -> list[str]:
    """把超过 max_chars 的段落尽量在句子边界打断成多块，块间 overlap 字重叠。

    在候选窗口后半段寻找距离上限最近的句读边界；找不到时按字符上限切分。
    """
    pieces, start, n = [], 0, len(para)
    while start < n:
        end = min(start + max_chars, n)
        cut = end
        window = para[start:end]
        boundary = max(window.rfind(marker) for marker in ("。", "！", "？", "\n", ".", "!", "?"))
        if boundary != -1 and boundary > len(window) // 2:
            cut = start + boundary + 1
        piece = para[start:cut]
        if piece:
            pieces.append(piece)
        next_start = cut - overlap
        start = next_start if next_start > start else cut
    return pieces


def chunk_text(text: str, max_chars: int = MAX_CHARS, overlap: int = OVERLAP) -> list[dict]:
    """把纯文本切成 [{"title", "text"}] 块列表。

    标题行切换 title；空行结束一个段落；正文贪心聚合进当前块。
    """
    if max_chars <= 0:
        raise ValueError("max_chars 必须大于 0")
    if overlap < 0 or overlap >= max_chars:
        raise ValueError("overlap 必须满足 0 <= overlap < max_chars")

    chunks: list[dict] = []
    title = ""     # 当前所属章节
    buf = ""       # 当前输出块的累积正文
    para: list[str] = []  # 正在累积的一段

    def flush_chunk():
        nonlocal buf
        if buf.strip():
            # 无可识别标题时 title 为空，用块首句作标题兜底，
            # 保证每块都有可读标题，检索展示/来源引用不至于空白。
            block_title = title or _first_sentence(buf)
            chunks.append({"title": block_title, "text": buf.strip()})
        buf = ""

    def emit_paragraph():
        """把挂起的 para 合并进 buf；buf 装不下就先切块，再留 overlap 尾巴。"""
        nonlocal para, buf
        paragraph = "\n".join(para).strip()
        para = []
        if not paragraph:
            return
        if len(paragraph) > max_chars:          # 单段超长：单独拆成多块
            previous_tail = buf[-overlap:] if buf and overlap else ""
            flush_chunk()
            long_text = previous_tail + ("\n" if previous_tail else "") + paragraph
            sub_chunks = _split_long(long_text, max_chars, overlap)
            # 最后一块暂存在 buf 中，使后续段落仍能与它连续聚合；其余块立即输出。
            for sub in sub_chunks[:-1]:
                # 子块 title 同样兜底：有章节用章节，没有用该子块首句
                block_title = title or _first_sentence(sub)
                chunks.append({"title": block_title, "text": sub})
            buf = sub_chunks[-1] if sub_chunks else ""
            return
        if len(buf) + len(paragraph) + 1 > max_chars:
            previous_tail = buf[-overlap:] if overlap else ""
            flush_chunk()
            # 新段本身可能已接近 max_chars，此时只保留能够容纳的重叠尾部，
            # 从而严格保证输出块不超过 max_chars。
            separator_len = 1 if previous_tail else 0
            carry_len = min(len(previous_tail), max(0, max_chars - len(paragraph) - separator_len))
            buf = previous_tail[-carry_len:] if carry_len else ""
        buf += ("\n" if buf else "") + paragraph

    for raw in text.splitlines():
        line = raw.strip()
        if _is_heading(line):
            emit_paragraph()
            flush_chunk()        # 新标题 = 另一节，先收尾上一节
            buf = ""             # 新节从空开始，避免上一节正文被续接进来
            title = line.lstrip("#").strip()
            continue
        if line == "":            # 空行 = 段落结束
            emit_paragraph()
            continue
        para.append(line)         # 普通行累积进当前段

    emit_paragraph()
    flush_chunk()
    return chunks
