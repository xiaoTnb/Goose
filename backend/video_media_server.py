"""仅供临时公网隧道使用的签名视频文件服务。"""
from __future__ import annotations

import mimetypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from app.core.signed import verify


UPLOAD_DIR = Path(__file__).resolve().parent / "uploads" / "chat"
URL_PREFIX = "/uploads/chat/"


class VideoHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self._serve_file(include_body=True)

    def do_HEAD(self) -> None:
        self._serve_file(include_body=False)

    def _serve_file(self, include_body: bool) -> None:
        request = urlparse(self.path)
        path_for_signature = unquote(request.path)
        if not path_for_signature.startswith(URL_PREFIX):
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        filename = Path(path_for_signature.removeprefix(URL_PREFIX)).name
        path = UPLOAD_DIR / filename
        token = parse_qs(request.query).get("t", [""])[0]
        if not filename or not verify(path_for_signature, token) or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        size = path.stat().st_size
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(size))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "private, max-age=300")
        self.end_headers()
        if include_body:
            with path.open("rb") as file:
                while chunk := file.read(1024 * 1024):
                    self.wfile.write(chunk)

    def log_message(self, format: str, *args: object) -> None:
        return


if __name__ == "__main__":
    print("Signed video media server listening on http://127.0.0.1:8002")
    ThreadingHTTPServer(("127.0.0.1", 8002), VideoHandler).serve_forever()
