"""Giao diện web: đi qua hàng đợi, và không cho trang khác tiêu tiền hay đọc file trên máy."""
import json
import threading
from http.client import HTTPConnection

import pytest

from muse_worker.jobs import JOB_TYPES
from muse_worker.web.api import WebApi
from muse_worker.web.server import create_server

OWN = {"X-Muse-Worker": "1"}


@pytest.fixture
def web(bench):
    server = create_server(WebApi(bench.settings, bench.store), "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def request(method, path, body=None, headers=OWN):
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=10)
        content = json.dumps(body) if isinstance(body, dict | list) else body
        connection.request(method, path, content, headers)
        response = connection.getresponse()
        raw = response.read()
        connection.close()
        is_json = response.headers["Content-Type"].startswith("application/json")
        return response.status, json.loads(raw) if is_json else raw

    yield request
    server.shutdown()
    server.server_close()


def test_page_covers_every_job_type(web):
    status, script = web("GET", "/app.js")
    assert status == 200 and web("GET", "/")[0] == 200 and web("GET", "/style.css")[0] == 200
    assert all(f"  {name}: {{" in script.decode() for name in JOB_TYPES)


def test_chat_message(web, bench, meta):
    history = [{"role": "user", "content": "một"}, {"role": "assistant", "content": "hai"}]
    body = {"input": [*history, {"role": "user", "content": "ba"}]}
    assert web("POST", "/api/estimate", {"type": "van_ban", "body": body})[1]["estimate"] > 0
    assert web("GET", "/api/state")[1]["jobs"] == []  # xem giá không xếp việc
    status, job = web("POST", "/api/jobs", {"type": "van_ban", "body": body})
    assert (status, job["status"], job["title"]) == (200, "queued", "ba")
    bench.work("van_ban")
    assert json.loads(meta.calls[0][1])["input"] == body["input"]
    assert web("GET", f"/api/jobs/{job['id']}")[1]["status"] == "done"
    assert web("GET", f"/api/jobs/{job['id']}/files/0") == (200, b"ok")
    assert web("GET", f"/api/jobs/{job['id']}/files/9")[0] == 404


def test_uploaded_image_and_range(web, bench, meta):
    path = web("POST", "/api/uploads?name=../../a.PNG", b"png")[1]["path"]
    assert path.endswith(".png") and "/" not in path
    web("POST", "/api/jobs", {"type": "anh", "body": {"prompt": "p", "images": [{"image_url": path}]}})
    bench.work("anh")
    assert meta.paths == ["/images/edits"]
    assert web("GET", "/api/jobs/1/files/0", headers={"Range": "bytes=1-"}) == (206, b"nh")


def test_cancel_and_retry(web):
    web("POST", "/api/jobs", {"type": "anh", "body": {"prompt": "p"}})
    assert web("POST", "/api/jobs/1/cancel", {})[1]["status"] == "cancelled"
    assert web("POST", "/api/jobs/1/cancel", {})[0] == 400
    assert web("POST", "/api/jobs/1/retry", {})[1]["status"] == "queued"
    assert web("POST", "/api/jobs/9/retry", {})[0] == 404


@pytest.mark.parametrize("headers", [{}, {**OWN, "Host": "ke-xau.example"}])
def test_other_sites_are_refused(web, bench, headers):
    assert web("POST", "/api/jobs", {"type": "anh", "body": {"prompt": "p"}}, headers)[0] == 403
    assert not bench.store.recent()


def test_files_outside_uploads_are_refused(web, bench):
    (bench.folder / "mat.png").write_bytes(b"png")
    for path in (str(bench.folder / "mat.png"), "../../mat.png"):
        body = {"prompt": "p", "images": [{"image_url": path}]}
        assert web("POST", "/api/jobs", {"type": "anh", "body": body})[0] == 400
        assert web("POST", "/api/jobs", {"type": "nghe", "body": {"audio": path}})[0] == 400


def test_job_result_can_be_posted(web, bench):
    web("POST", "/api/jobs", {"type": "anh", "body": {"prompt": "p"}})
    bench.work("anh")
    body = {"channel": 1, "message": "Chào", "from_job": [1, 0]}
    status, job = web("POST", "/api/jobs", {"type": "dang", "body": body})
    assert status == 200 and bench.store.get(job["id"]).body["file"].endswith("1.png")
    assert web("POST", "/api/jobs", {"type": "dang", "body": {**body, "from_job": [1, 9]}})[0] == 404
    assert web("GET", "/api/channels")[1] == {"channels": []} and web("GET", "/api/replies")[1] == {"replies": []}
    assert web("GET", "/lib.js")[0] == 200 and web("GET", "/channels.js")[0] == 200


def test_key_is_never_sent_to_the_page(web, bench):
    state = web("GET", "/api/state")[1]
    assert state["has_key"] is True
    assert bench.settings.api_key not in json.dumps(state)
