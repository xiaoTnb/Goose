"""解析器 — 归属 M2。各格式 → 纯文本，喂给 chunker。

格式族（后缀 .md/.docx/.pdf）→ 选解析器；
PDF 内部再按内容分：数字 PDF（有文字层）直接提字，
扫描 PDF（每页字数 < 阈值 且 整页满幅图）走渲染 + 视觉模型 OCR。

第三方库 pypdf / python-docx / pymupdf 属 doc 分组，需先 `uv sync --extra doc`；
这里一律惰性 import，避免 md 场景被拖累（doc 依赖不装也可用）。"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

_PROJECT_ROOT = Path(__file__).resolve().parents[3]   # app/ingest/ → app → backend → 仓库根
load_dotenv(_PROJECT_ROOT / ".env")

# 一页有效字数 < 此值 → 可能无可用文字层（结合满幅图判定扫描件）
SCAN_WORD_THRESHOLD = 20
# 扫描书页通常会留白，页面图片未必铺满整个 PDF 页面。覆盖 70% 即按扫描件处理；
# 仍须同时满足“几乎无文字层”，避免普通图文页被误送 OCR。
SCAN_IMAGE_COVER_THRESHOLD = 0.70

# 扫描页的远程 OCR 是网络 I/O；适度并发可缩短大文档处理时间，同时避免瞬间
# 提交过多图片占用内存或触发服务端限流。可通过环境变量按机器/额度下调。
OCR_CONCURRENCY = max(1, min(int(os.getenv("OCR_CONCURRENCY", "6")), 12))
OCR_CACHE_VERSION = "qwen-vl-ocr-text-recognition-dpi150-v2"
_OCR_CACHE_ROOT = _PROJECT_ROOT / "store" / "ocr_cache"


def parse_to_text(file_path: str | Path, *, cached_ocr_only: bool = False,
                  on_progress=None) -> str:
    """统一入口：任意受支持文件 → 纯文本字符串。

    cached_ocr_only 用于网络/OCR 故障后的部分入库：只读取已经成功落盘的
    OCR 页面缓存，不再发起任何新的 OCR 请求。
    """
    p = Path(file_path)
    ext = p.suffix.lower()
    if ext in (".md", ".txt"):
        return _parse_md(p)
    if ext == ".docx":
        return _parse_docx(p)
    if ext == ".pdf":
        return _parse_pdf(p, cached_ocr_only=cached_ocr_only, on_progress=on_progress)
    raise ValueError(f"不支持的文件类型: {ext}")


def _parse_md(p: Path) -> str:
    """md/txt：就是普通文本，直接读出来。"""
    return p.read_text(encoding="utf-8")


def _parse_docx(p: Path) -> str:
    """docx：用 python-docx 取所有段落文本。"""
    from docx import Document  # 惰性：doc 分组

    doc = Document(str(p))
    return "\n".join(par.text for par in doc.paragraphs)


def _parse_pdf(p: Path, *, cached_ocr_only: bool = False, on_progress=None) -> str:
    """PDF 优先提取文字层，仅把确认是扫描件的页并发交给 OCR。

    cached_ocr_only 为真时，未命中缓存的扫描页留空，适合将已成功识别的
    页面先入库，避免重试时重复扣除 OCR 额度。
    """
    import pypdf  # 惰性：doc 分组
    import pymupdf  # 惰性：doc 分组

    reader = pypdf.PdfReader(str(p))
    pages = [""] * len(reader.pages)
    total_pages = len(reader.pages)
    processed_pages = 0

    def report() -> None:
        if on_progress:
            try:
                on_progress({"phase": "parse", "unit": "page", "processed": processed_pages,
                             "total": total_pages})
            except Exception:
                pass
    pending: dict[int, Future[str]] = {}
    cache_dir = _ocr_cache_dir(p)

    with pymupdf.open(str(p)) as pdf, ThreadPoolExecutor(
        max_workers=OCR_CONCURRENCY,
        thread_name_prefix="document-ocr",
    ) as executor:
        for page_index, page in enumerate(reader.pages):
            text = (page.extract_text() or "").strip()
            if not _is_likely_scanned(pdf, page_index, text, pymupdf):
                pages[page_index] = text
                processed_pages += 1
                report()
                continue

            cached = _read_cached_ocr_page(cache_dir, page_index)
            if cached is not None:
                pages[page_index] = cached
                processed_pages += 1
                report()
                continue

            if cached_ocr_only:
                continue

            # 主线程只负责渲染；网络 OCR 放到固定数量的工作线程并行执行。
            pending[page_index] = executor.submit(
                _ocr_and_cache_page,
                cache_dir,
                page_index,
                _render_page_base64(pdf, page_index),
            )
            if len(pending) >= OCR_CONCURRENCY:
                _collect_first_ocr_result(pending, pages)
                processed_pages += 1
                report()

        while pending:
            _collect_first_ocr_result(pending, pages)
            processed_pages += 1
            report()
    return "\n\n".join(pages)


def _is_likely_scanned(pdf, page_index: int, text: str, pymupdf=None) -> bool:
    """扫描件判定（比只数个数更准）。

    数字 PDF 若某页图文并茂，可提取字数本就少，仅按 <阈值 会误判成扫描件
    而跑去 OCR（慢、费钱）。真正扫描件特征 =『几乎没有文字层』+『整页贴一张图』。
    这里用 pymupdf 读页内部结构：页内有正常文字层就直接信；
    仅当 少文字 AND 有一张覆盖 ≥70% 页面的图 才判扫描。
    """
    text_len = len(text.replace(" ", ""))
    if text_len >= SCAN_WORD_THRESHOLD:
        return False                       # 有正常文字层，直接信，不做 OCR

    if pymupdf is None:
        import pymupdf as fitz  # 兼容独立调用与既有测试

        with fitz.open(str(pdf)) as document:
            return _is_likely_scanned(document, page_index, text, fitz)

    page = pdf.load_page(page_index)
    area = page.rect.get_area()
    for info in page.get_image_info():
        rect = pymupdf.Rect(info["bbox"])
        cover = (rect & page.rect).get_area() / area
        if cover >= SCAN_IMAGE_COVER_THRESHOLD:
            return True                    # 少文字 + 整页一张图 → 真扫描件
    return False                           # 少文字但非满幅图 → 信任现有文字层


def _render_page_base64(pdf, page_index: int) -> str:
    """渲染单页；PDF 句柄由调用方复用，避免每页反复打开整个文件。"""
    page = pdf.load_page(page_index)
    png = page.get_pixmap(dpi=150).tobytes("png")
    return base64.b64encode(png).decode("ascii")


def _ocr_cache_dir(pdf_path: Path) -> Path:
    """用源文件内容和 OCR 配置隔离缓存，文件更新或换模型时不会误复用。"""
    digest = hashlib.sha256()
    with pdf_path.open("rb") as source:
        while block := source.read(1024 * 1024):
            digest.update(block)
    cache_key = hashlib.sha256(
        f"{OCR_CACHE_VERSION}:{digest.hexdigest()}".encode("utf-8")
    ).hexdigest()
    return _OCR_CACHE_ROOT / cache_key


def _ocr_cache_file(cache_dir: Path, page_index: int) -> Path:
    return cache_dir / f"page-{page_index + 1:04d}.json"


def _read_cached_ocr_page(cache_dir: Path, page_index: int) -> str | None:
    """缓存损坏时当作未处理页重试，不能阻塞整份文档。"""
    cache_file = _ocr_cache_file(cache_dir, page_index)
    try:
        payload = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    if payload.get("version") != OCR_CACHE_VERSION or payload.get("page") != page_index:
        return None
    text = payload.get("text")
    return text if isinstance(text, str) else None


def _ocr_and_cache_page(cache_dir: Path, page_index: int, base64_png: str) -> str:
    """仅在 OCR 调用成功后原子写入该页断点，失败页下次会单独重试。"""
    text = _ocr_image(base64_png)
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = _ocr_cache_file(cache_dir, page_index)
    temp_file = cache_file.with_suffix(
        f".{os.getpid()}.{threading.get_ident()}.tmp"
    )
    try:
        temp_file.write_text(
            json.dumps(
                {"version": OCR_CACHE_VERSION, "page": page_index, "text": text},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        temp_file.replace(cache_file)
    finally:
        temp_file.unlink(missing_ok=True)
    return text


def _collect_first_ocr_result(pending: dict[int, Future[str]], pages: list[str]) -> None:
    """按页序回收一个 OCR 结果，保留原始 PDF 的文本顺序。"""
    page_index = next(iter(pending))
    future = pending.pop(page_index)
    try:
        pages[page_index] = future.result()
    except Exception as exc:
        raise RuntimeError(f"第 {page_index + 1} 页 OCR 失败：{exc}") from exc


def _ocr_image(base64_png: str) -> str:
    """扫描件认字：调用 DashScope 的纯文本 OCR 任务，返回识别文本。

    key 从 .env 读取（本文件顶部已 load_dotenv），dashscope 会自动取环境变量。
    """
    from dashscope import MultiModalConversation  # 惰性：llm 分组

    resp = MultiModalConversation.call(
        model="qwen-vl-ocr",   # 专用 OCR：比通用 qwen-vl-plus 更适合扫描文档且单价更低
        messages=[
            {
                "role": "user",
                "content": [
                    {"image": f"data:image/png;base64,{base64_png}"},
                ],
            }
        ],
        # 必须明确指定普通文字识别。未指定任务时模型可能返回位置坐标，
        # 坐标被当作正文入库后会污染检索与预览。
        ocr_options={"task": "text_recognition"},
    )
    if resp.status_code != 200:
        raise RuntimeError(f"OCR 失败：{resp.code} {resp.message}")

    # 兼容新版：content 可能是 str，也可能是 list[{text:...}]
    content = resp.output.choices[0].message.content
    if isinstance(content, str):
        return content
    text_parts = [item.get("text", "") for item in content if isinstance(item, dict)]
    return "\n".join(part for part in text_parts if part)
