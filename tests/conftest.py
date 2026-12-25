"""Máy chủ Meta giả chạy trên máy, không tốn tiền."""
import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from muse_worker.config import Settings
from muse_worker.jobs import JOB_TYPES
from muse_worker.jobs import video as video_module
from muse_worker.store import JobStore
from muse_worker.worker import Worker

KEY = "khoa-gia"
DROP = "drop"  # nhận việc xong thì cắt kết nối
DROP_UNSEEN = "drop-unseen"  # cắt kết nối, việc không được ghi nhận


class FakeMeta:
    def __init__(self):
        self.calls: list[tuple[str, bytes]] = []
        self.videos: dict[str, dict] = {}
        self.faults: list = []  # lỗi cho các lần gửi kế tiếp: mã HTTP, DROP hoặc DROP_UNSEEN
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, body, **headers):
                content = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name.replace("_", "-"), value)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def do_POST(self):
                content = self.rfile.read(int(self.headers["Content-Length"]))
                assert self.headers["Authorization"] == f"Bearer {KEY}"
                fake.calls.append((self.path, content))
                fault = fake.faults.pop(0) if fake.faults and self.path != "/files" else None
                if isinstance(fault, int):
                    self.reply(fault, {"error": f"lỗi {KEY}"}, Retry_After="1")
                    return
                if fault == DROP_UNSEEN:
                    self.connection.close()
                    return
                answer = fake.answer(self.path, content)
                if fault == DROP:
                    self.connection.close()
                    return
                self.reply(200, answer)

            def do_GET(self):
                if self.path.endswith("/content"):
                    self.reply(200, b"mp4")
                elif self.path.startswith("/videos?"):
                    self.reply(200, {"data": list(fake.videos.values())})
                else:
                    video = fake.videos[self.path.rsplit("/", 1)[-1]]
                    self.reply(200, {**video, "status": "completed"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def paths(self) -> list[str]:
        return [path for path, _ in self.calls]

    def answer(self, path: str, content: bytes) -> dict:
        if path == "/files":
            return {"id": "file-1"}
        if path == "/videos":
            video_id = f"v{len(self.videos)}"
            prompt = json.loads(content)["prompt"]
            self.videos[video_id] = dict(
                id=video_id, status="in_progress", prompt=prompt, created_at=int(time.time())
            )
            return self.videos[video_id]
        if path.startswith("/images"):
            return {"data": [{"b64_json": base64.b64encode(b"anh").decode()}], "output_format": "png"}
        if path == "/asr/transcribe":
            return {"transcript": "xin chào"}
        return {
            "status": "completed",
            "output": [{"content": [{"type": "output_text", "text": "ok"}]}],
            "usage": {"input_tokens": 1000, "output_tokens": 1000},
        }


@pytest.fixture
def meta():
    fake = FakeMeta()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


class Bench:
    """Xếp việc và chạy worker ngay trong bài thử."""

    def __init__(self, meta: FakeMeta, folder):
        self.meta = meta
        self.folder = folder
        self.facebook_url = "http://127.0.0.1:9"  # không bao giờ chạm Facebook thật
        self.settings = self._settings(3.0)
        self.store = JobStore(self.settings.data_dir, 3.0)

    def _settings(self, daily_limit: float) -> Settings:
        return Settings(
            KEY,
            self.meta.url,
            daily_limit,
            self.folder / "kho",
            self.folder / "ket_qua",
            self.facebook_url,
        )

    def add(self, job_type: str, body: dict) -> int:
        body, estimate = JOB_TYPES[job_type].prepare(body, self.folder)
        return self.store.add(job_type, body, estimate)

    def work(self, job_type: str, daily_limit: float = 3.0) -> None:
        settings = self._settings(daily_limit)
        store = JobStore(settings.data_dir, daily_limit)
        assert Worker(JOB_TYPES[job_type], store, settings).run(until_empty=True)

    def do(self, job_type: str, body: dict):
        job_id = self.add(job_type, body)
        self.work(job_type)
        return self.store.get(job_id)


@pytest.fixture
def bench(meta, tmp_path, monkeypatch):
    monkeypatch.setattr(video_module, "POLL_DELAY", 0)
    monkeypatch.setattr(video_module, "RECONCILE_DELAY", 0)
    monkeypatch.setattr("muse_worker.worker.RECONCILE_DELAY", 0)
    return Bench(meta, tmp_path)
