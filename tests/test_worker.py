"""Worker Muse với máy chủ Meta giả trên máy: không tốn tiền."""
import base64, json, os, subprocess, sys, threading, time, wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import pytest
M = Path(__file__).parents[1] / "muse.py"

@pytest.fixture
def meta(tmp_path):
    S = dict(goi=[], video={}, hong=[])
    class X(BaseHTTPRequestHandler):
        def log_message(s, *a): pass
        def tra(s, ma, d, **h):
            b = d if isinstance(d, bytes) else json.dumps(d).encode(); s.send_response(ma); [s.send_header(k.replace("_", "-"), v) for k, v in h.items()]; s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
        def do_POST(s):
            b = s.rfile.read(int(s.headers["Content-Length"])); p = s.path; S["goi"].append((p, b, s.headers["Authorization"])); h = S["hong"].pop(0) if S["hong"] and p != "/files" else None
            if h and h != "rot": return s.tra(h, {"error": {"code": "x"}}, Retry_After="1")
            if p == "/videos": i = f"v{len(S['video'])}"; S["video"][i] = dict(id=i, status="in_progress", prompt=json.loads(b)["prompt"], created_at=int(time.time()))
            if h == "rot": s.connection.close(); return
            if p == "/videos": s.tra(200, S["video"][i])
            elif p == "/files": s.tra(200, {"id": "file-1"})
            elif p.startswith("/images"): s.tra(200, {"data": [{"b64_json": base64.b64encode(b"anh").decode()}], "output_format": "png"})
            elif p == "/asr/transcribe": s.tra(200, {"transcript": "xin chào"})
            else: s.tra(200, {"status": "completed", "output": [{"content": [{"type": "output_text", "text": "ok"}]}], "usage": {"input_tokens": 10, "output_tokens": 5}})
        def do_GET(s):
            if s.path.endswith("/content"): return s.tra(200, b"mp4")
            if s.path.startswith("/videos?"): return s.tra(200, {"data": list(S["video"].values())})
            v = S["video"][s.path.split("/")[-1]]; v["status"] = "completed"; s.tra(200, v)
    h = ThreadingHTTPServer(("127.0.0.1", 0), X); threading.Thread(target=h.serve_forever, daemon=True).start()
    env = {**os.environ, "MUSE_URL": f"http://127.0.0.1:{h.server_port}", "MUSE_KHO": str(tmp_path / "kho"), "MODEL_API_KEY": "LLM_gia", "PYTHONUTF8": "1", "MUSE_BO_QUA_ENV": "1"}
    def lenh(*a, **e): r = subprocess.run([sys.executable, str(M), *map(str, a)], env={**env, **e}, capture_output=True, text=True, encoding="utf-8", timeout=90); return r.stdout + r.stderr
    def them(loai, d, *a): f = tmp_path / "v.json"; f.write_text(json.dumps(d), encoding="utf-8"); return lenh("them", loai, f, *a)
    def job():
        import sqlite3; c = sqlite3.connect(tmp_path / "kho/job.db"); c.row_factory = sqlite3.Row; r = [dict(x) for x in c.execute("SELECT * FROM job ORDER BY id")]; c.close(); return r
    S.update(lenh=lenh, them=them, job=job, tmp=tmp_path, env=env); yield S; h.shutdown()

def test_du_nam_loai(meta):
    (meta["tmp"] / "a.png").write_bytes(b"png")
    with wave.open(str(meta["tmp"] / "a.wav"), "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\0" * 32000)
    anh = {"image_url": "a.png"}; nd = [{"role": "user", "content": [{"type": "input_text", "text": "kính"}, {"type": "input_image", **anh}]}]
    for l, d in dict(video={"prompt": "p", "reference_images": [anh]}, anh={"prompt": "p", "images": [anh]}, nghe={"audio": "a.wav"}, van_ban={"input": "chào"}, tach={"input": nd}).items():
        assert "đã xếp" in meta["them"](l, d); meta["lenh"]("chay", l, "--het")
    J = meta["job"](); assert [j["tt"] for j in J] == ["xong"] * 5, J
    assert all(Path(f).is_file() for j in J for f in json.loads(j["kq"])); assert [p for p, *_ in meta["goi"]] == ["/videos", "/images/edits", "/asr/transcribe", "/responses", "/responses"]
    assert json.loads(meta["goi"][0][1])["reference_images"][0]["image_url"].startswith("data:image/png;base64,"); assert J[0]["gia"] == pytest.approx(.64)

def test_rot_mang_khong_tra_tien_hai_lan(meta):
    meta["hong"][:] = ["rot"]; meta["them"]("video", {"prompt": "p"}); meta["lenh"]("chay", "video", "--het")
    assert meta["job"]()[0]["tt"] == "xong" and len(meta["video"]) == 1          # dò ra video đã tạo, không gửi lại
    meta["hong"][:] = ["rot"]; meta["them"]("anh", {"prompt": "p"}); meta["lenh"]("chay", "anh", "--het"); assert meta["job"]()[1]["tt"] == "nghi_van"
    n = len(meta["goi"]); assert "--chac" in meta["lenh"]("lai", 2); meta["lenh"]("chay", "anh", "--het"); assert len(meta["goi"]) == n

def test_qua_tai_thi_gui_lai_con_tu_choi_thi_thoi(meta):
    meta["hong"][:] = [429, 503]; meta["them"]("anh", {"prompt": "p"}); meta["lenh"]("chay", "anh", "--het"); assert meta["job"]()[0]["tt"] == "xong" and len(meta["goi"]) == 3
    meta["hong"][:] = [400]; meta["them"]("anh", {"prompt": "p"}); meta["lenh"]("chay", "anh", "--het"); assert meta["job"]()[1]["tt"] == "hong" and len(meta["goi"]) == 4

def test_tran_tien_va_kiem_tra(meta):
    assert "KHÔNG NHẬN" in meta["them"]("video", {"prompt": "p", "duration": 3}); assert "KHÔNG NHẬN" in meta["them"]("anh", {"prompt": "p", "images": [{"image_url": "mat.png"}]})
    meta["them"]("video", {"prompt": "p"}); meta["lenh"]("chay", "video", "--het", MUSE_TRAN_NGAY="0.5"); assert meta["job"]()[0]["tt"] == "cho" and not meta["goi"]

def test_bat_tat_va_tu_song_lai(meta):
    assert "đã bật" in meta["lenh"]("bat", "anh"); assert "đang chạy sẵn" in meta["lenh"]("bat", "anh"); meta["them"]("anh", {"prompt": "p"}); t = time.time()
    while meta["job"]()[0]["tt"] != "xong" and time.time() < t + 20: time.sleep(.3)
    assert meta["job"]()[0]["tt"] == "xong"; assert "đã tắt" in meta["lenh"]("tat", "anh")
    import sqlite3; c = sqlite3.connect(meta["tmp"] / "kho/job.db"); c.execute("UPDATE job SET tt='gui', han=0"); c.commit(); c.close()          # như thể worker chết lúc đang gửi
    n = len(meta["goi"]); meta["lenh"]("chay", "anh", "--het"); assert meta["job"]()[0]["tt"] == "nghi_van" and len(meta["goi"]) == n
