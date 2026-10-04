"""AI 调用参数的本地单元测试（不发起真实模型请求）。"""
from base64 import b64encode
from pathlib import Path
from urllib.parse import unquote, urlparse

from app.core.llm import _materialize_image_url


def test_base64图片转为SDK本地文件路径(tmp_path):
    raw = b"test-image-bytes"
    data_url = f"data:image/jpeg;base64,{b64encode(raw).decode()}"

    uri = _materialize_image_url(data_url, tmp_path, 0)

    parsed = urlparse(uri)
    assert parsed.scheme == "file"
    path = Path(unquote(parsed.path).lstrip("/"))
    assert path.read_bytes() == raw


def test公网图片地址不做本地转换(tmp_path):
    url = "https://example.test/image.jpg"
    assert _materialize_image_url(url, tmp_path, 0) == url
