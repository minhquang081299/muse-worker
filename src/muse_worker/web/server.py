"""Máy chủ HTTP của giao diện: nhận yêu cầu, gọi WebApi, trả JSON hoặc file.

Giao diện tiêu được tiền thật mà không có mật khẩu, nên chỉ nhận yêu cầu từ chính trang này trên máy này:
kiểm tra Host (chống DNS rebinding) và bắt buộc header riêng khi POST (trang web khác không gửi kèm được).
"""
import json
import re
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from ..errors import ConfigError, InvalidJob
from .api import MAX_UPLOAD, WebApi
from .errors import NotFound

LOCAL_HOSTS = ("127.0.0.1", "localhost")
REQUIRED_HEADER = "X-Muse-Worker"
MAX_JSON = 2_000_000
CHUNK = 1 << 16
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/lib.js": ("lib.js", "text/javascript; charset=utf-8"),
    "/channels.js": ("channels.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
RESULT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".mp4": "video/mp4",
    ".txt": "text/plain; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'",
}


class Refused(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class Handler(BaseHTTPRequestHandler):
    api: WebApi
    timeout = 60

    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        self._guard(self._get)

    def do_POST(self) -> None:
        self._guard(self._post)

    def _guard(self, action) -> None:
        try:
            host = urlsplit("//" + self.headers.get("Host", "")).hostname
            if host not in LOCAL_HOSTS:
                raise Refused(403, "chỉ mở được bằng địa chỉ 127.0.0.1 hoặc localhost")
            action(urlsplit(self.path))
        except Refused as error:
            self._json(error.status, {"error": str(error)})
        except NotFound:
            self._json(404, {"error": "không tìm thấy"})
        except (InvalidJob, ConfigError) as error:
            self._json(400, {"error": str(error)})
        except ConnectionError:
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self._json(500, {"error": "lỗi trong máy chủ giao diện, xem log"})

    def _get(self, url) -> None:
        if url.path in STATIC:
            name, content_type = STATIC[url.path]
            self._send(200, content_type, resources.files(__package__).joinpath("static", name).read_bytes())
        elif url.path == "/api/state":
            self._json(200, self.api.state())
        elif url.path == "/api/channels":
            self._json(200, {"channels": self.api.channels.all()})
        elif url.path == "/api/replies":
            self._json(200, {"replies": self.api.channels.replies()})
        elif match := re.fullmatch(r"/api/jobs/(\d{1,15})", url.path):
            self._json(200, self.api.job(int(match[1])))
        elif match := re.fullmatch(r"/api/jobs/(\d{1,15})/files/(\d{1,3})", url.path):
            self._file(self.api.result_file(int(match[1]), int(match[2])))
        else:
            raise NotFound

    def _post(self, url) -> None:
        if self.headers.get(REQUIRED_HEADER) != "1":
            raise Refused(403, "yêu cầu không đến từ giao diện này")
        if url.path == "/api/uploads":
            self._json(200, self._upload(parse_qs(url.query).get("name", [""])[0]))
            return
        body = self._read_json()
        if url.path == "/api/estimate":
            self._json(200, self.api.estimate(body))
        elif url.path == "/api/jobs":
            self._json(200, self.api.submit(body))
        elif url.path == "/api/workers":
            self._json(200, self.api.set_workers(body))
        elif url.path == "/api/channels":
            self._json(200, {"channels": self.api.channels.save(body)})
        elif match := re.fullmatch(r"/api/channels/(\d{1,15})/delete", url.path):
            self._json(200, {"channels": self.api.channels.delete(int(match[1]))})
        elif match := re.fullmatch(r"/api/replies/(\d{1,15})/(send|skip)", url.path):
            reply_id, channels = int(match[1]), self.api.channels
            self._json(200, channels.send(reply_id, body) if match[2] == "send" else channels.skip(reply_id))
        elif match := re.fullmatch(r"/api/jobs/(\d{1,15})/(retry|cancel)", url.path):
            job_id = int(match[1])
            self._json(200, self.api.retry(job_id, body) if match[2] == "retry" else self.api.cancel(job_id))
        else:
            raise NotFound

    # ---- đọc

    def _length(self, limit: int) -> int:
        value = self.headers.get("Content-Length", "")
        if not value.isdigit():
            raise Refused(411, "thiếu độ dài nội dung")
        if int(value) > limit:
            raise Refused(413, f"quá lớn, tối đa {limit // 1_000_000} MB")
        return int(value)

    def _read_json(self) -> dict:
        try:
            body = json.loads(self.rfile.read(self._length(MAX_JSON)))
        except ValueError as error:
            raise Refused(400, "JSON sai") from error
        if not isinstance(body, dict):
            raise Refused(400, "JSON phải là một đối tượng")
        return body

    def _upload(self, name: str) -> dict:
        remaining = self._length(MAX_UPLOAD)
        target = self.api.new_upload(name)
        try:
            with target.open("wb") as output:
                while remaining:
                    chunk = self.rfile.read(min(CHUNK, remaining))
                    if not chunk:
                        raise ConnectionError("tải lên dở dang")
                    output.write(chunk)
                    remaining -= len(chunk)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return {"path": target.name}

    # ---- trả

    def _json(self, status: int, body: dict) -> None:
        if status >= 400:
            self.close_connection = True  # có thể còn nội dung chưa đọc
        self._send(status, "application/json; charset=utf-8", json.dumps(body, ensure_ascii=False).encode())

    def _send(self, status: int, content_type: str, content: bytes) -> None:
        self._headers(status, content_type, len(content))
        self.wfile.write(content)

    def _headers(self, status: int, content_type: str, length: int, **extra: str) -> None:
        self.send_response(status)
        fields = {"Content-Type": content_type, "Content-Length": str(length), **SECURITY_HEADERS, **extra}
        for name, value in fields.items():
            self.send_header(name, value)
        self.end_headers()

    def _file(self, path: Path) -> None:
        """Trả file kết quả, có hỗ trợ Range để tua được video."""
        size = path.stat().st_size
        content_type = RESULT_TYPES.get(path.suffix.lower(), "application/octet-stream")
        match = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        start, end = 0, size - 1
        if match and int(match[1]) < size:
            start, end = int(match[1]), min(int(match[2] or size - 1), size - 1)
            content_range = {"Content-Range": f"bytes {start}-{end}/{size}"}
            self._headers(206, content_type, end - start + 1, **content_range)
        else:
            self._headers(200, content_type, size, **{"Accept-Ranges": "bytes"})
        remaining = end - start + 1
        with path.open("rb") as source:
            source.seek(start)
            while remaining > 0 and (chunk := source.read(min(CHUNK, remaining))):
                self.wfile.write(chunk)
                remaining -= len(chunk)


def create_server(api: WebApi, host: str, port: int) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"api": api})
    return ThreadingHTTPServer((host, port), handler)
