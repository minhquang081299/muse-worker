"""Đọc file .env cạnh mã nguồn. Biến đã có sẵn trong hệ thống được ưu tiên hơn."""
import os
from pathlib import Path
F = Path(__file__).resolve().parent / ".env"
if F.is_file() and not os.environ.get("MUSE_BO_QUA_ENV"):
    for d in F.read_text(encoding="utf-8-sig").splitlines():
        k, dau, v = d.strip().partition("="); v = v.strip().strip("\"'")
        if dau and v and not k.startswith("#"): os.environ.setdefault(k.strip(), v)
