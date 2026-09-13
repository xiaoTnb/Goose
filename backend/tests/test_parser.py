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