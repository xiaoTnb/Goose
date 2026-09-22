"""解析器 — 归属 M2。各格式 → 纯文本，喂给 chunker。

格式族（后缀 .md/.docx/.pdf）→ 选解析器；
PDF 内部再按内容分：数字 PDF（有文字层）直接提字，
扫描 PDF（每页字数 < 阈值 且 整页满幅图）走渲染 + 视觉模型 OCR。

第三方库 pypdf / python-docx / pymupdf 属 doc 分组，需先 `uv sync --extra doc`；
这里一律惰性 import，避免 md 场景被拖累（doc 依赖不装也可用）。"""
from __future__ import annotations

import base64
from pathlib import Path

from dotenv import load_dotenv

_PROJECT_ROOT = Path(__file__).resolve().parents[3]   # app/ingest/ → app → backend → 仓库根
load_dotenv(_PROJECT_ROOT / ".env")

# 一页有效字数 < 此值 → 可能无可用文字层（结合满幅图判定扫描件）
SCAN_WORD_THRESHOLD = 20


def parse_to_text(file_path: str | Path) -> str:
    """统一入口：任意受支持文件 → 纯文本字符串。"""
    p = Path(file_path)
    ext = p.suffix.lower()
    if ext in (".md", ".txt"):
        return _parse_md(p)
    if ext == ".docx":
        return _parse_docx(p)
    if ext == ".pdf":
        return _parse_pdf(p)
    raise ValueError(f"不支持的文件类型: {ext}")


def _parse_md(p: Path) -> str:
    """md/txt：就是普通文本，直接读出来。"""
    return p.read_text(encoding="utf-8")


def _parse_docx(p: Path) -> str:
    """docx：用 python-docx 取所有段落文本。"""
    from docx import Document  # 惰性：doc 分组

    doc = Document(str(p))
    return "\n".join(par.text for par in doc.paragraphs)


def _parse_pdf(p: Path) -> str:
    """pdf：逐页提取。`_is_likely_scanned` 判为扫描件的页才走 OCR。"""
    import pypdf  # 惰性：doc 分组

    reader = pypdf.PdfReader(str(p))
    pages: list[str] = []
    for i, page in enumerate(reader.pages):
        text = (page.extract_text() or "").strip()
        if _is_likely_scanned(p, i, text):
            text = _ocr_page(p, i)
        pages.append(text)
    return "\n\n".join(pages)


def _is_likely_scanned(pdf_path: Path, page_index: int, text: str) -> bool:
    """扫描件判定（比只数个数更准）。

    数字 PDF 若某页图文并茂，可提取字数本就少，仅按 <阈值 会误判成扫描件
    而跑去 OCR（慢、费钱）。真正扫描件特征 =『几乎没有文字层』+『整页贴一张图』。
    这里用 pymupdf 读页内部结构：页内有正常文字层就直接信；
    仅当 少文字 AND 有一张 ≥85% 满幅图 才判扫描。
    """
    text_len = len(text.replace(" ", ""))
    if text_len >= SCAN_WORD_THRESHOLD:
        return False                       # 有正常文字层，直接信，不做 OCR

    import pymupdf  # 惰性：doc 分组
    with pymupdf.open(str(pdf_path)) as doc:
        page = doc.load_page(page_index)
        area = page.rect.get_area()
        for info in page.get_image_info():
            r = pymupdf.Rect(info["bbox"])
            cover = (r & page.rect).get_area() / area
            if cover >= 0.85:
                return True                # 少文字 + 整页一张图 → 真扫描件
        return False                       # 少文字但非满幅图 → 信任现有文字层


def _ocr_page(pdf_path: Path, page_index: int) -> str:
    """把 PDF 某页渲染成 PNG，交给视觉模型 OCR 认字。"""
    import pymupdf  # 惰性：doc 分组

    with pymupdf.open(str(pdf_path)) as doc:
        page = doc.load_page(page_index)
        pix = page.get_pixmap(dpi=150)          # 渲染分辨率
        png = pix.tobytes("png")
    b64 = base64.b64encode(png).decode("ascii")
    return _ocr_image(b64)


def _ocr_image(base64_png: str) -> str:
    """扫描件认字：把 base64 的 PNG 发给 DashScope 多模态模型 qwen-vl，返回识别文本。

    key 从 .env 读取（本文件顶部已 load_dotenv），dashscope 会自动取环境变量。
    """
    from dashscope import MultiModalConversation  # 惰性：llm 分组

    resp = MultiModalConversation.call(
        model="qwen-vl-plus",  # 识别便宜档；要更准可换 qwen-vl-max
        messages=[
            {
                "role": "user",
                "content": [
                    {"image": f"data:image/png;base64,{base64_png}"},
                    {"text": "请逐字识别图片中的全部文字并原样输出，保留换行。不要加任何解释。"},
                ],
            }
        ],
    )
    if resp.status_code != 200:
        raise RuntimeError(f"OCR 失败：{resp.code} {resp.message}")

    # 兼容新版：content 可能是 str，也可能是 list[{text:...}]
    content = resp.output.choices[0].message.content
    if isinstance(content, str):
        return content
    text_parts = [item.get("text", "") for item in content if isinstance(item, dict)]
    return "\n".join(part for part in text_parts if part)