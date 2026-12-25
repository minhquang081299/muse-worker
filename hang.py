"""Hàng đợi job Muse (SQLite). Trạng thái:
  cho -> gui -> doi -> xong     (doi: Meta đang dựng video, chỉ hỏi thăm, không tốn thêm)
  hong: Meta từ chối | tim: mất mạng lúc gửi video, đang dò trên Meta | nghi_van: không rõ Meta đã nhận chưa, KHÔNG tự gửi lại | huy"""
import json, os, sqlite3, time
from contextlib import contextmanager
from pathlib import Path
import moi_truong
GOC = Path(os.environ.get("MUSE_KHO") or Path(__file__).resolve().parent / "du_lieu").resolve(); TRAN = float(os.environ.get("MUSE_TRAN_NGAY") or 3)     # USD/ngày
KET_QUA = Path(os.environ.get("MUSE_KET_QUA") or GOC / "ket_qua").resolve()
HAN = 120                                                 # worker im quá chừng này giây coi như đã chết

@contextmanager
def mo():
    GOC.mkdir(parents=True, exist_ok=True); c = sqlite3.connect(GOC / "job.db", timeout=30, isolation_level=None); c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("""CREATE TABLE IF NOT EXISTS job(id INTEGER PRIMARY KEY, loai TEXT, tt TEXT DEFAULT 'cho', body TEXT, gia REAL, xa TEXT, kq TEXT, loi TEXT, lan INTEGER DEFAULT 0,
                     tao REAL, gui REAL, xong REAL, lan_sau REAL DEFAULT 0, han REAL DEFAULT 0, tho TEXT)""")
        c.execute("CREATE TABLE IF NOT EXISTS tho(loai TEXT PRIMARY KEY, pid INTEGER, nhip REAL, dung INTEGER DEFAULT 0)")
        c.execute("BEGIN IMMEDIATE"); yield c; c.execute("COMMIT")
    except BaseException:
        if c.in_transaction: c.execute("ROLLBACK")
        raise
    finally: c.close()

def them(loai, body, gia):
    with mo() as c: return c.execute("INSERT INTO job(loai,body,gia,tao) VALUES(?,?,?,?)", (loai, json.dumps(body, ensure_ascii=False), gia, time.time())).lastrowid
def sua(i, **k):
    with mo() as c: c.execute(f"UPDATE job SET {','.join(x + '=?' for x in k)} WHERE id=?", (*k.values(), i))
def doc(i=None):
    with mo() as c: return [dict(r) for r in (c.execute("SELECT * FROM job WHERE id=?", (i,)) if i else c.execute("SELECT * FROM job ORDER BY id"))]
def da_tieu(c):
    n = time.localtime(); dau = time.mktime((n.tm_year, n.tm_mon, n.tm_mday, 0, 0, 0, 0, 0, -1))
    return c.execute("SELECT COALESCE(SUM(gia),0) FROM job WHERE gui>=? AND tt NOT IN('cho','hong','huy')", (dau,)).fetchone()[0]

def nhan(loai, tho, dang_dung=4):
    """Lấy 1 việc, khóa lại cho riêng worker này. Trả về (job, việc) với việc = gui | hoi | tim, hoặc None."""
    t = time.time()
    with mo() as c:
        # worker chết giữa lúc gửi: không biết Meta đã nhận chưa nên không gửi lại
        c.execute("UPDATE job SET tt=CASE loai WHEN 'video' THEN 'tim' ELSE 'nghi_van' END, loi='worker dừng giữa lúc gửi', lan=0, tho=NULL WHERE loai=? AND tt='gui' AND han<?", (loai, t))
        r = c.execute("SELECT * FROM job WHERE loai=? AND tt IN('doi','tim') AND lan_sau<=? AND han<? ORDER BY lan_sau LIMIT 1", (loai, t, t)).fetchone(); viec = r and {"doi": "hoi", "tim": "tim"}[r["tt"]]
        if not r and c.execute("SELECT COUNT(*) FROM job WHERE loai=? AND tt IN('doi','tim','gui')", (loai,)).fetchone()[0] < dang_dung:
            r = c.execute("SELECT * FROM job WHERE loai=? AND tt='cho' AND lan_sau<=? ORDER BY id LIMIT 1", (loai, t)).fetchone(); viec = "gui"
            if r and da_tieu(c) + r["gia"] > TRAN: c.execute("UPDATE job SET lan_sau=?, loi=? WHERE id=?", (t + 600, f"chờ: vượt trần {TRAN:g} USD/ngày", r["id"])); return None
            if r: c.execute("UPDATE job SET tt='gui', gui=?, loi=NULL WHERE id=?", (t, r["id"]))
        if not r: return None
        c.execute("UPDATE job SET han=?, tho=? WHERE id=?", (t + HAN, tho, r["id"])); return dict(c.execute("SELECT * FROM job WHERE id=?", (r["id"],)).fetchone()), viec
