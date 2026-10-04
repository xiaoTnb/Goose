"""M2 单元测试 — parser（md 路径不依赖第三方库）。

pdf/docx 走真三方库，可在装了 doc 分组后另加用例；这里先测 md/txt。
"""
from app.ingest.parser import parse_to_text


def test_解析md为纯文本(tmp_path):
    p = tmp_path / "a.md"
    p.write_text("# 标题\n正文一行", encoding="utf-8")
    assert parse_to_text(p) == "# 标题\n正文一行"


def test_不支持扩展名报错(tmp_path):
    p = tmp_path / "a.exe"
    p.write_text("假", encoding="utf-8")
    try:
        parse_to_text(p)
        assert False, "应抛 ValueError"
    except ValueError:
        pass


def _mk_pdf(tmp_path, name, full_image):
    """造一张 PDF：full_image=True 时塞满整页一张灰布（模拟扫描页）。"""
    import pymupdf
    p = tmp_path / name
    doc = pymupdf.open()
    pg = doc.new_page()
    if full_image:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pg.rect.irect)
        pix.clear_with(200)
        pg.insert_image(pg.rect, pixmap=pix)
    doc.save(str(p))
    doc.close()
    return p


def _mk_margin_scan_pdf(tmp_path, name):
    """造一页四周留白的扫描 PDF，图片覆盖约 74% 页面。"""
    import pymupdf
    p = tmp_path / name
    doc = pymupdf.open()
    page = doc.new_page()
    pix = pymupdf.Pixmap(pymupdf.csRGB, page.rect.irect)
    pix.clear_with(200)
    margin = 40
    image_rect = page.rect + (margin, margin, -margin, -margin)
    page.insert_image(image_rect, pixmap=pix)
    doc.save(str(p))
    doc.close()
    return p


def test_扫描判断_双特征齐全才判真(tmp_path):
    """B 的核心修法：少字 + 满幅图 双特征齐全才算扫描。
    数字PDF里"少字但插图只占局部" → 不误判（堵住图文混排误判）。"""
    from app.ingest.parser import _is_likely_scanned

    scan = _mk_pdf(tmp_path, "scan.pdf", full_image=True)      # 满幅图页
    textpdf = _mk_pdf(tmp_path, "text.pdf", full_image=False)  # 无图页

    short = "水位饲料"                 # 去空格 < 20 字，过不了第一道字数检查
    long = "本文含正常文字层，内容足够多。" * 8   # 明确 > 20 字

    assert _is_likely_scanned(scan, 0, short) is True     # 少字+满幅图 → 真扫描件
    assert _is_likely_scanned(scan, 0, long) is False     # 字多 → 直接信，不看作图
    assert _is_likely_scanned(textpdf, 0, short) is False # 少字+无满幅图 → 非扫描件


def test_扫描判断_允许带页边留白的扫描件(tmp_path):
    from app.ingest.parser import _is_likely_scanned

    scan = _mk_margin_scan_pdf(tmp_path, "margin-scan.pdf")
    assert _is_likely_scanned(scan, 0, "水位饲料") is True


def test_ocr断点缓存_成功页重试时不再调用模型(tmp_path, monkeypatch):
    """OCR 已成功的页写入本地断点，后续重试直接复用，节省调用额度。"""
    from app.ingest import parser

    monkeypatch.setattr(parser, "_OCR_CACHE_ROOT", tmp_path / "ocr_cache")
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"same-pdf-content")
    cache_dir = parser._ocr_cache_dir(pdf)
    calls = []

    def fake_ocr(image):
        calls.append(image)
        return "第 1 页文本"

    monkeypatch.setattr(parser, "_ocr_image", fake_ocr)
    assert parser._ocr_and_cache_page(cache_dir, 0, "image-data") == "第 1 页文本"
    assert parser._read_cached_ocr_page(cache_dir, 0) == "第 1 页文本"
    assert calls == ["image-data"]


def test_ocr使用纯文本识别任务(monkeypatch):
    from types import SimpleNamespace
    from app.ingest import parser
    from dashscope import MultiModalConversation

    captured = {}

    def fake_call(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            status_code=200,
            output=SimpleNamespace(
                choices=[SimpleNamespace(
                    message=SimpleNamespace(content=[{"text": "正常识别的正文"}])
                )]
            ),
        )

    monkeypatch.setattr(MultiModalConversation, "call", fake_call)
    assert parser._ocr_image("image-data") == "正常识别的正文"
    assert captured["ocr_options"] == {"task": "text_recognition"}
    assert captured["messages"][0]["content"] == [
        {"image": "data:image/png;base64,image-data"}
    ]


def test_仅用缓存入库时不再调用ocr(tmp_path, monkeypatch):
    from app.ingest import parser

    monkeypatch.setattr(parser, "_OCR_CACHE_ROOT", tmp_path / "ocr_cache")
    pdf = _mk_pdf(tmp_path, "cached-scan.pdf", full_image=True)
    cache_dir = parser._ocr_cache_dir(pdf)
    monkeypatch.setattr(parser, "_ocr_image", lambda _: "已缓存的正文")
    parser._ocr_and_cache_page(cache_dir, 0, "image-data")
    monkeypatch.setattr(parser, "_ocr_image", lambda _: (_ for _ in ()).throw(AssertionError("不应调用 OCR")))

    assert parser.parse_to_text(pdf, cached_ocr_only=True) == "已缓存的正文"
