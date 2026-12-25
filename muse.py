"""Worker Muse chạy độc lập. python muse.py <lệnh>
  them <loại> <viec.json> [--xem]   xếp 1 việc vào hàng (--xem: chỉ kiểm tra và báo giá). Nội dung = đúng body của API, file ghi đường dẫn trên máy
  bat [loại...] | tat [loại...]     bật/tắt worker chạy ngầm, mỗi loại một tiến trình (bỏ trống = tất cả)
  chay <loại> [--het]               chạy worker ngay tại đây (--het: hết việc thì thoát)
  xem [mã]                          tình trạng worker, việc và tiền
  lai <mã> [--chac] | huy <mã>      gửi lại việc hỏng (việc 'nghi_van' cần --chac vì có thể trả tiền lần hai) | bỏ việc chưa gửi
Loại: video, anh (tạo; có 'images' là sửa), nghe (giọng nói -> chữ), van_ban, tach (SAM: tách vật thể)
Tiền thật. Trần mặc định 3 USD/ngày, đổi bằng biến MUSE_TRAN_NGAY."""
import json, os, random, signal, subprocess, sys, threading, time, traceback
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", line_buffering=True); sys.path.insert(0, str(Path(__file__).resolve().parent))
import api, hang
A = [x for x in sys.argv[1:] if not x.startswith("--")]; CO = {x for x in sys.argv[1:] if x.startswith("--")}
def khoa():
    try: api.khoa()
    except api.Loi as e: sys.exit(f"DỪNG: {e}")
def song(loai):
    with hang.mo() as c: r = c.execute("SELECT * FROM tho WHERE loai=?", (loai,)).fetchone()
    return dict(r) if r and r["nhip"] > time.time() - 30 else None
def chay(loai):
    pid = random.getrandbits(40); ten = f"{loai}-{pid}"; dang = [None]; nghi = threading.Event(); het = threading.Event()      # mã ngẫu nhiên: trong Docker mọi worker đều là pid 1
    signal.signal(signal.SIGTERM, lambda *_: het.set())          # docker stop: làm nốt việc đang gửi rồi mới thoát
    with hang.mo() as c:
        r = c.execute("SELECT * FROM tho WHERE loai=?", (loai,)).fetchone()
        if r and r["nhip"] > time.time() - 30: sys.exit(f"worker {loai} đang chạy")
        c.execute("REPLACE INTO tho VALUES(?,?,?,0)", (loai, pid, time.time()))
    def nhip():
        while not nghi.wait(5):
            try:
                with hang.mo() as c:
                    c.execute("UPDATE tho SET nhip=? WHERE loai=? AND pid=?", (time.time(), loai, pid))
                    if dang[0]: c.execute("UPDATE job SET han=? WHERE id=? AND tho=?", (time.time() + hang.HAN, dang[0], ten))
            except Exception as e: print("nhịp lỗi:", e)
    threading.Thread(target=nhip, daemon=True).start(); log = lambda *a: print(time.strftime("%d/%m %H:%M:%S"), *a); log("bắt đầu", ten)
    try:
        while True:
            with hang.mo() as c: dung = c.execute("SELECT dung FROM tho WHERE loai=?", (loai,)).fetchone()[0]
            if dung or het.is_set(): break
            v = hang.nhan(loai, ten)
            if not v:
                if "--het" in CO and not any(j["loai"] == loai and j["tt"] in ("cho", "gui", "doi", "tim") and not (j["loi"] or "").startswith("chờ: vượt trần") for j in hang.doc()): break
                time.sleep(1); continue
            j, viec = v; dang[0] = j["id"]; D = hang.KET_QUA / f"{j['id']:05d}_{loai}"
            try: k = api.gui(j, D) if viec == "gui" else api.hoi(j, D) if viec == "hoi" else api.tim(j, D, {x["xa"] for x in hang.doc()})
            except api.Loi as e:
                if e.kieu == "thu_lai" and (j["lan"] < 6 or viec != "gui"): k = dict(tt="cho" if viec == "gui" else j["tt"], lan=j["lan"] + 1, lan_sau=time.time() + (e.cho or min(600, 10 * 2 ** min(j["lan"], 6))), loi=str(e))
                elif e.kieu == "nghi_van": k = dict(tt="tim" if loai == "video" else "nghi_van", lan=0, lan_sau=time.time() + 20, loi=str(e))
                else: k = dict(tt="hong", loi=str(e), xong=time.time())
            except Exception as e:                       # lỗi lạ sau khi gửi: tiền có thể đã mất nên không gửi lại
                traceback.print_exc(); k = dict(tt="nghi_van", loi=f"lỗi khi xử lý: {type(e).__name__}: {e}") if viec == "gui" else dict(lan=j["lan"] + 1, lan_sau=time.time() + 60, loi=f"{type(e).__name__}: {e}")
            hang.sua(j["id"], **k, han=0, tho=None); dang[0] = None
            if viec == "gui" or k.get("tt") or k.get("loi"): log(f"#{j['id']} {viec} ->", k.get("tt", j["tt"]), (k.get("loi") or k.get("kq") or "")[:300])
    finally:
        nghi.set()
        with hang.mo() as c: c.execute("DELETE FROM tho WHERE loai=? AND pid=?", (loai, pid))
        log("đã dừng", ten)
def chinh():
    if not A: sys.exit(__doc__)
    L = A[0]; ds = A[1:] or list(api.MODEL)
    if L in ("bat", "tat", "chay") and (x := set(ds) - set(api.MODEL)): sys.exit(f"không có loại {x}")
    if L == "them":
        f = Path(A[2])
        try: b, gia = api.chuan(A[1], json.loads(f.read_text(encoding="utf-8-sig")), f.parent)
        except ValueError as e: sys.exit(f"KHÔNG NHẬN: {e}")
        if "--xem" in CO: print(f"hợp lệ, tối đa khoảng {gia:.4f} USD; chưa xếp hàng")
        else: print(f"đã xếp việc #{hang.them(A[1], b, gia)}, tối đa khoảng {gia:.4f} USD" + ("" if song(A[1]) else f"; worker {A[1]} đang TẮT, bật bằng: muse.py bat {A[1]}"))
    elif L == "chay": khoa(); chay(ds[0])
    elif L == "bat":
        (hang.GOC / "log").mkdir(parents=True, exist_ok=True); khoa()
        for x in ds:
            if song(x): print(x, "đang chạy sẵn"); continue
            lenh = [sys.executable, str(Path(__file__).resolve()), "chay", x]; o = open(hang.GOC / "log" / f"{x}.log", "a", encoding="utf-8"); k = dict(stdin=subprocess.DEVNULL, stdout=o, stderr=o, close_fds=True)
            if os.name == "nt":
                try: subprocess.Popen(lenh, creationflags=0x08000000 | 0x200 | 0x01000000, **k)       # chạy ngầm, sống cả khi đóng cửa sổ này
                except OSError: subprocess.Popen(lenh, creationflags=0x08000000 | 0x200, **k)
            else: subprocess.Popen(lenh, start_new_session=True, **k)
        t = time.time()
        while time.time() < t + 15 and not all(song(x) for x in ds): time.sleep(.3)
        for x in ds: print(x, "đã bật" if song(x) else f"KHÔNG BẬT ĐƯỢC, xem {hang.GOC / 'log' / (x + '.log')}")
    elif L == "tat":
        with hang.mo() as c: c.executemany("UPDATE tho SET dung=1 WHERE loai=?", [(x,) for x in ds])
        t = time.time()
        while time.time() < t + 20 and any(song(x) for x in ds): time.sleep(.3)
        for x in ds: print(x, "đang làm nốt việc rồi tắt" if song(x) else "đã tắt")
    elif L == "xem":
        if len(A) > 1:
            for j in hang.doc(int(A[1])): print("\n".join(f"{k}: {v}" for k, v in j.items() if v not in (None, "")))
            return
        print("worker:", ", ".join(f"{x} {'BẬT' if song(x) else 'tắt'}" for x in api.MODEL))
        with hang.mo() as c: print(f"hôm nay: {hang.da_tieu(c):.3f} / {hang.TRAN:g} USD (ước tính)")
        for j in hang.doc()[-30:]: print(f"#{j['id']} {j['loai']:8} {j['tt']:9} {j['gia']:.4f} USD  {(j['loi'] or j['kq'] or '')[:160]}")
    elif L in ("lai", "huy"):
        with hang.mo() as c:                              # kiểm tra và đổi trong một lượt, worker không chen vào giữa
            j = c.execute("SELECT * FROM job WHERE id=?", (int(A[1]),)).fetchone()
            if not j: sys.exit("không có việc này")
            duoc = ("cho",) if L == "huy" else ("hong", "huy") + (("nghi_van",) if "--chac" in CO else ())
            if j["tt"] not in duoc: sys.exit(f"việc đang ở '{j['tt']}', không {L} được" + (" (có thể đã trả tiền; chắc chắn thì thêm --chac)" if j["tt"] == "nghi_van" else ""))
            c.execute("UPDATE job SET tt=?, lan=0, lan_sau=0, loi=NULL, xa=NULL WHERE id=?", ("huy" if L == "huy" else "cho", j["id"]))
        print("xong")
    else: sys.exit(__doc__)
if __name__ == "__main__": chinh()
