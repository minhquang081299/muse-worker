"""Chạy lệnh thật bằng tiến trình riêng."""
import json
import os
import subprocess
import sys
import time

import pytest
from conftest import DROP, KEY


@pytest.fixture
def command(meta, tmp_path):
    # .env trong thư mục đang đứng phải được đọc
    (tmp_path / ".env").write_text(f'MODEL_API_KEY="{KEY}"\nMUSE_URL={meta.url}\nMUSE_TRAN_NGAY=\n', encoding="utf-8")
    (tmp_path / "v.json").write_text(json.dumps({"prompt": "p"}), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("MUSE_") and k != "MODEL_API_KEY"}

    def run(*args):
        result = subprocess.run(
            [sys.executable, "-m", "muse_worker", *args],
            cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        return result.stdout + result.stderr

    yield run
    run("tat")


def test_background_worker(command):
    assert "chưa xếp hàng" in command("them", "anh", "v.json", "--xem")
    assert "anh đã bật" in command("bat", "anh")
    assert "đang chạy sẵn" in command("bat", "anh")
    assert "đã xếp việc #1" in command("them", "anh", "v.json")
    deadline = time.time() + 20
    while "xong" not in command("xem") and time.time() < deadline:
        time.sleep(0.3)
    assert "1.png" in command("xem", "1")
    assert "anh đã tắt" in command("tat", "anh")


def test_uncertain_needs_confirmation(command, meta):
    meta.faults = [DROP]
    command("them", "anh", "v.json")
    command("chay", "anh", "--het")
    assert "--chac" in command("lai", "1")
    assert "xong" in command("lai", "1", "--chac")
    assert "xong" in command("huy", "1")
    assert "không có việc này" in command("huy", "9")
    assert "không có loại" in command("bat", "la")
