"""Bật worker thành tiến trình ngầm khi chạy không có Docker."""
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from .store import JobStore


def spawn(job_type: str, log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-m", "muse_worker", "chay", job_type]
    with (log_dir / f"{job_type}.log").open("a", encoding="utf-8") as log:
        options = dict(stdin=subprocess.DEVNULL, stdout=log, stderr=log, env={**os.environ, "PYTHONUTF8": "1"})
        if os.name != "nt":
            subprocess.Popen(command, start_new_session=True, **options)
            return
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        try:  # tách khỏi cửa sổ đang mở, nếu Windows cho phép
            subprocess.Popen(command, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **options)
        except OSError:
            subprocess.Popen(command, creationflags=flags, **options)


def start(store: JobStore, names: list[str], log_dir: Path) -> None:
    for name in names:
        if not store.is_alive(name):
            spawn(name, log_dir)
    wait_until(lambda: all(map(store.is_alive, names)), 15)


def stop(store: JobStore, names: list[str]) -> None:
    for name in names:
        store.request_stop(name)
    wait_until(lambda: not any(map(store.is_alive, names)), 20)


def wait_until(condition: Callable[[], bool], seconds: float) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if condition():
            return True
        time.sleep(0.3)
    return condition()
