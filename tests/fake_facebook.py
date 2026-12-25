"""Facebook giả chạy trên máy: một trang có mã 100."""
import json
import re
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

PAGE = "100"
USER_TOKEN, PAGE_TOKEN = "ma-nguoi-dung", "ma-trang"


def stamp(minutes_ago: float = 0) -> str:
    return (datetime.now(UTC) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%S+0000")


class FakeFacebook:
    def __init__(self):
        self.calls: list[tuple[str, bytes]] = []
        self.threads: dict[str, list[dict]] = {}
        self.comments: list[dict] = []
        self.faults: list = []  # cho các lệnh POST kế tiếp: (mã HTTP, mã lỗi Facebook) hoặc "drop"
        self._count = 0
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, body):
                content = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def do_GET(self):
                token = self.headers["Authorization"].removeprefix("Bearer ")
                path = urlsplit(self.path).path
                if token not in (USER_TOKEN, PAGE_TOKEN):
                    self.reply(400, {"error": {"code": 190, "message": "token sai"}})
                elif path == f"/{PAGE}":
                    extra = {"access_token": PAGE_TOKEN} if token == USER_TOKEN else {}
                    self.reply(200, {"id": PAGE, "name": "Quán Thử", **extra})
                elif path.endswith("/conversations"):
                    threads = fake.threads.items()
                    data = [{"id": thread, "messages": {"data": messages[::-1]}} for thread, messages in threads]
                    self.reply(200, {"data": data})
                else:
                    self.reply(200, {"data": [{"id": "b1", "message": "Bài mới", "comments": {"data": fake.comments}}]})

            def do_POST(self):
                content = self.rfile.read(int(self.headers["Content-Length"]))
                assert self.headers["Authorization"] == f"Bearer {PAGE_TOKEN}"
                fake.calls.append((self.path, content))
                fault = fake.faults.pop(0) if fake.faults else None
                if fault == "drop":
                    self.connection.close()
                elif fault:
                    self.reply(fault[0], {"error": {"code": fault[1], "message": "lỗi"}})
                else:
                    self.reply(200, fake.answer(self.path, content))

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def paths(self) -> list[str]:
        return [path for path, _ in self.calls]

    def field(self, index: int, name: str) -> str | None:
        """Đọc một trường trong lệnh POST thứ `index`."""
        content = self.calls[index][1].decode("utf-8", "replace")
        if match := re.search(rf'name="{name}"\r\n\r\n(.*?)\r\n', content, re.S):
            return match[1]
        return parse_qs(content).get(name, [None])[0]

    def answer(self, path: str, content: bytes) -> dict:
        self._count += 1
        if path.endswith("/messages"):
            body = json.loads(content)
            self.say(body["recipient"]["id"], body["message"]["text"], by_page=True)
            return {"message_id": f"gui-{self._count}"}
        if path.endswith("/videos"):
            phase = re.search(rb"(?:upload_phase=|name=\"upload_phase\"\r\n\r\n)(\w+)", content)[1]
            if phase == b"start":
                size = int(parse_qs(content.decode())["file_size"][0])
                return {"upload_session_id": "s", "video_id": "v9", "start_offset": "0", "end_offset": str(size)}
            return {"success": True} if phase == b"finish" else {"start_offset": "5", "end_offset": "5"}
        return {"id": f"100_{self._count}"}

    def say(self, person: str, text: str, by_page: bool = False, minutes_ago: float = 0) -> None:
        self._count += 1
        sender = {"id": PAGE, "name": "Quán Thử"} if by_page else {"id": person, "name": f"Khách {person}"}
        message = {"id": f"m{self._count}", "created_time": stamp(minutes_ago), "from": sender, "message": text}
        self.threads.setdefault(f"t{person}", []).append(message)

    def comment(self, person: str, text: str) -> None:
        self._count += 1
        sender = {"id": person, "name": f"Khách {person}"}
        self.comments.append({"id": f"c{self._count}", "created_time": stamp(), "from": sender, "message": text})
