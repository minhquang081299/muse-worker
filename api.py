"""Các API của Muse: chuẩn bị nội dung, tính giá, gửi, lưu kết quả. Tài liệu: https://dev.meta.ai/docs (đọc 25/12/2026)."""
import base64, json, math, mimetypes, os, subprocess, time
from pathlib import Path
import requests
import moi_truong
URL = os.environ.get("MUSE_URL") or "https://api.meta.ai/v1"
MODEL = {"video": "muse-video-2.0", "anh": "muse-image-2.0", "nghe": "muse-voice-transcribe-1.0", "van_ban": "muse-spark-1.3", "tach": "sam-3.1"}
GIA_CHU = {"muse-wonder-1.0": (4, 20), "muse-spark-1.3": (1.25, 4.25), "muse-spark-1.2": (1.25, 4.25), "muse-spark-1.1": (1.25, 4.25), "muse-ember-1.1": (.07, .35), "muse-ember-1.0": (.3, 1.5)}      # USD / 1 triệu token (vào, ra)
class Loi(Exception):
    """kieu: thu_lai (chắc chắn chưa nhận, gửi lại được) | hong | nghi_van (có thể Meta đã nhận)"""
    def __init__(s, kieu, chu, cho=None): super().__init__(chu); s.kieu, s.cho = kieu, cho

def khoa():
    k = os.environ.get("MODEL_API_KEY")
    if not k and os.name == "nt":
        import winreg
        try: k = winreg.QueryValueEx(winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment"), "MODEL_API_KEY")[0]
        except OSError: pass
    if not k: raise Loi("hong", "chưa có MODEL_API_KEY, chép .env.example thành .env rồi điền khóa")
    return k.strip()
def goi(cach, duong, ton_tien=False, cho=300, **k):
    key = khoa()
    try: r = requests.request(cach, URL + duong, headers={"Authorization": f"Bearer {key}", **k.pop("headers", {})}, timeout=(20, cho), **k)
    except requests.ConnectTimeout as e: raise Loi("thu_lai", "không nối được tới Meta") from e
    except requests.RequestException as e: raise Loi("nghi_van" if ton_tien else "thu_lai", f"mất mạng: {type(e).__name__}") from e
    if r.status_code < 400: return r
    chu = f"Meta trả {r.status_code}: {r.text[:500]}".replace(key, "***"); ra = r.headers.get("Retry-After", "")
    if r.status_code in (429, 503): raise Loi("thu_lai", chu, float(ra) if ra.isdigit() else None)
    if r.status_code >= 500: raise Loi("nghi_van" if ton_tien else "thu_lai", chu)
    raise Loi("hong", chu)

# ---- file trên máy: viết đường dẫn vào image_url / audio_url / video_url, worker tự đổi
def _tung(x):
    if isinstance(x, dict):
        for k, v in list(x.items()):
            if k in ("image_url", "audio_url", "video_url") and isinstance(v, str): yield x, k
            else: yield from _tung(v)
    elif isinstance(x, list):
        for v in x: yield from _tung(v)
tren_may = lambda v: not v.startswith(("http://", "https://", "data:"))
def do_dai(f, muc="format=duration"):
    r = subprocess.run(["ffprobe", "-v", "error", *(["-select_streams", "v:0", "-count_packets"] if "packets" in muc else []), "-show_entries", muc, "-of", "csv=p=0", str(f)], capture_output=True, text=True)
    try: return float(r.stdout.strip().strip(","))
    except ValueError: raise ValueError(f"không đo được độ dài của {f}")
def tai_len(f):                                          # file tự xóa trên Meta sau 1 ngày
    f = Path(f)
    with open(f, "rb") as h: return goi("POST", "/files", data={"purpose": "user_data", "expires_after[anchor]": "created_at", "expires_after[seconds]": "86400"}, files={"file": (f.name, h, mimetypes.guess_type(f.name)[0] or "application/octet-stream")}).json()["id"]
def goi_file(body):
    body = json.loads(json.dumps(body))
    for d, k in list(_tung(body)):
        if not tren_may(d[k]): continue
        f = Path(d[k])
        if k == "video_url" or f.stat().st_size > 4e6: del d[k]; d["file_id"] = tai_len(f)
        else: d[k] = f"data:{mimetypes.guess_type(f.name)[0]};base64," + base64.b64encode(f.read_bytes()).decode()
    return body

def chuan(loai, body, goc="."):
    """Kiểm tra trước khi xếp hàng, đổi đường dẫn thành tuyệt đối. Trả về (body, giá USD ước tính)."""
    if loai not in MODEL: raise ValueError(f"loại phải là {', '.join(MODEL)}")
    body = {"model": MODEL[loai], **body}; P = []
    for d, k in list(_tung(body)) + ([(body, "audio")] if loai == "nghe" else []):
        if k == "audio" and not body.get("audio"): raise ValueError("thiếu 'audio' (file WAV hoặc OGG trên máy)")
        if k == "audio" or tren_may(d[k]):
            f = (Path(goc) / d[k]).resolve(); d[k] = str(f)
            if not f.is_file(): raise ValueError(f"không có file {f}")
            P.append((k, f))
    if loai == "video":
        if not body.get("prompt"): raise ValueError("thiếu 'prompt'")
        body.setdefault("duration", 8); s = body["duration"]                 # Meta mặc định 10 giây; ghi rõ để biết giá
        if s != "auto" and not (isinstance(s, int) and 4 <= s <= 30): raise ValueError("duration phải là số nguyên 4-30 hoặc 'auto'")
        V = body.get("reference_videos", []) + ([body["previous_video"]] if body.get("previous_video") else [])
        if len(V) > sum(k == "video_url" for k, _ in P): vao = 65.
        else: vao = sum(math.ceil(do_dai(f)) for k, f in P if k == "video_url")
        return body, ((30 if s == "auto" else s) + vao) * .08
    if loai == "anh":
        if not str(body.get("prompt", "")).strip(): raise ValueError("thiếu 'prompt'")
        if body.get("stream"): raise ValueError("worker không dùng stream")
        n = body.setdefault("n", 1); body.setdefault("output_format", "png")
        if not (isinstance(n, int) and 1 <= n <= 10): raise ValueError("n phải từ 1 đến 10")
        return body, n * .01
    if loai == "nghe":
        f = P[-1][1]; s = do_dai(f)
        if s > 600: raise ValueError("Meta chỉ nhận tối đa 10 phút một file, hãy cắt nhỏ")
        if f.stat().st_size > 32e6: raise ValueError("file quá 32 MB")
        body.setdefault("audioEncoding", "WAV" if f.suffix.lower() == ".wav" else "OGG_OPUS"); return body, s / 3600 * .18
    if not body.get("input"): raise ValueError("thiếu 'input'")
    if body.get("stream") or body.get("background"): raise ValueError("worker không dùng stream/background")
    body.setdefault("store", False)
    if loai == "van_ban":
        body.setdefault("max_output_tokens", 8000)
        if body["model"] not in GIA_CHU: raise ValueError(f"model phải là {', '.join(GIA_CHU)}")
        a, b = GIA_CHU[body["model"]]; return body, (len(json.dumps(body, ensure_ascii=False)) * a + body["max_output_tokens"] * b) / 1e6       # tính dư: mỗi chữ cái 1 token
    V = [d for d, k in _tung(body) if k == "video_url"]
    if any(not tren_may(d["video_url"]) for d in V): raise ValueError("tách video: dùng file trên máy để biết giá trước")
    return body, sum(max(50, do_dai(d["video_url"], "stream=nb_read_packets")) for d in V) * .0002 if V else .0025

# ---- mỗi loại: gửi và lưu. Trả về dict sẽ ghi vào job
def luu(thu_muc, ten, du_lieu):
    thu_muc.mkdir(parents=True, exist_ok=True); f = thu_muc / ten; t = thu_muc / (ten + ".part"); t.write_bytes(du_lieu if isinstance(du_lieu, bytes) else du_lieu.encode("utf-8")); os.replace(t, f); return str(f)
xong = lambda F, **k: dict(tt="xong", kq=json.dumps(F, ensure_ascii=False), xong=time.time(), loi=None, **k)
def gui(j, D):
    L, body = j["loai"], json.loads(j["body"])
    if L == "nghe":
        f = Path(body.pop("audio"))
        r = goi("POST", "/asr/transcribe", True, files=[("request", (None, json.dumps(body), "application/json")), ("audio", (f.name, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "audio/wav"))]).json()
        return xong([luu(D, "loi.txt", r["transcript"]), luu(D, "tra_ve.json", json.dumps(r, ensure_ascii=False, indent=1))])
    try: b = goi_file(body)
    except Loi as e: raise Loi("hong" if e.kieu == "hong" else "thu_lai", f"tải file lên: {e}", e.cho) from e              # chưa gửi việc nên gửi lại an toàn
    if L == "video": return dict(tt="doi", xa=goi("POST", "/videos", True, json=b).json()["id"], lan=0, lan_sau=time.time() + 15)
    if L == "anh":
        r = goi("POST", "/images/edits" if b.get("images") else "/images/generations", True, json=b).json(); F = []
        for n, x in enumerate(r["data"], 1): F.append(luu(D, f"{n}.{r.get('output_format') or b['output_format']}", base64.b64decode(x["b64_json"]) if x.get("b64_json") else requests.get(x["url"], timeout=120).content))
        return xong(F, gia=len(F) * .01) if F else dict(tt="hong", loi="Meta không trả ảnh nào (có thể bị bộ lọc chặn)", xong=time.time())
    r = goi("POST", "/responses", True, json=b).json(); chu = "".join(c.get("text", "") for o in r.get("output", []) for c in o.get("content") or [] if c.get("type") == "output_text")
    F = [luu(D, "mat_na.txt" if L == "tach" else "tra_loi.txt", chu), luu(D, "tra_ve.json", json.dumps(r, ensure_ascii=False, indent=1))]; u = r.get("usage") or {}; k = {}
    if L == "van_ban" and "input_tokens" in u: a, c = GIA_CHU[b["model"]]; k["gia"] = (u["input_tokens"] * a + u.get("output_tokens", 0) * c) / 1e6
    if r.get("status") != "completed": return {**xong(F, **k), "tt": "hong", "loi": f"trạng thái {r.get('status')}: {r.get('error') or r.get('incomplete_details')}"}
    return xong(F, **k)
def hoi(j, D):                                           # video: hỏi thăm rồi tải về
    r = goi("GET", f"/videos/{j['xa']}", cho=60).json()
    if r["status"] in ("queued", "in_progress"): return dict(lan=0, lan_sau=time.time() + 15)
    if r["status"] != "completed": return dict(tt="hong", loi=json.dumps(r.get("error"), ensure_ascii=False), xong=time.time())
    return xong([luu(D, "video.mp4", goi("GET", f"/videos/{j['xa']}/content").content), luu(D, "tra_ve.json", json.dumps(r, ensure_ascii=False, indent=1))])
def tim(j, D, da_co):                                    # mất mạng lúc gửi: dò xem Meta đã tạo video chưa
    p = json.loads(j["body"])["prompt"]; R = [v["id"] for v in goi("GET", "/videos", cho=60, params={"limit": 50}).json()["data"] if v.get("prompt") == p and v.get("created_at", 0) >= j["gui"] - 60 and v["id"] not in da_co]
    if len(R) == 1: return dict(tt="doi", xa=R[0], lan=0, lan_sau=0, loi=None)
    if j["lan"] < 3 and not R: return dict(lan=j["lan"] + 1, lan_sau=time.time() + 20)
    return dict(tt="nghi_van", loi=f"mất mạng lúc gửi, dò thấy {len(R)} video khớp; xem trên trang Meta trước khi gửi lại")
