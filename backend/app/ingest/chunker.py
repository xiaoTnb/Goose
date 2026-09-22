"""切块器 — 归属 M2。纯 Python 纯函数：文本 -> 块列表，不碰 DB。

标题分节 + 段落贪心聚合，≤600 字/相邻 80 字重叠。
注意：标题按"行"判（# 开头），不是按段落 —— 标题后紧跟正文是常见写法，
按段落判会把正文并进标题导致整块丢失。
"""
from __future__ import annotations

MAX_CHARS = 600
OVERLAP = 80


def _is_heading(line: str) -> bool:
    """一行是不是 markdown 标题：以 # 开头。"""
    return line.startswith("#")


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

    分隔符优先级：。！？\n .（中文句读优先），靠前命中即胜出，优先级压过距离。
    """
    pieces, start, n = [], 0, len(para)
    while start < n:
        end = min(start + max_chars, n)
        cut = end
        window = para[start:end]
        for marker in ("。", "！", "？", "\n", "."):
            idx = window.rfind(marker)
            if idx != -1 and idx > max_chars // 2:
                cut = start + idx + 1
                break
        piece = para[start:cut]
        if piece:
            pieces.append(piece)
        start = max(cut - overlap, start) if cut - overlap > start else cut
    return pieces


def chunk_text(text: str, max_chars: int = MAX_CHARS, overlap: int = OVERLAP) -> list[dict]:
    """把纯文本切成 [{"title", "text"}] 块列表。

    标题行（# 开头）切换 title；空行结束一个段落；正文贪心聚合进当前块。
    """
    chunks: list[dict] = []
    title = ""     # 当前所属章节
    buf = ""       # 当前输出块的累积正文
    para: list[str] = []  # 正在累积的一段

    def flush_chunk():
        nonlocal buf
        if buf.strip():
            # 无 # 标题（docx 纯文本）时 title 为空，用块首句作题兜底，
            # 保证每块都有可读标题，检索展示/来源引用不至于空白。
            block_title = title or _first_sentence(buf)
            chunks.append({"title": block_title, "text": buf.strip()})

    def emit_paragraph():
        """把挂起的 para 合并进 buf；buf 装不下就先切块，再留 overlap 尾巴。"""
        nonlocal para, buf
        paragraph = "\n".join(para).strip()
        para = []
        if not paragraph:
            return
        if len(paragraph) > max_chars:          # 单段超长：单独拆成多块
            flush_chunk()
            for sub in _split_long(paragraph, max_chars, overlap):
                # 子块 title 同样兜底：有章节用章节，没有用该子块首句
                block_title = title or _first_sentence(sub)
                chunks.append({"title": block_title, "text": sub})
            return
        if len(buf) + len(paragraph) + 1 > max_chars:
            flush_chunk()
            buf = buf[-overlap:]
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