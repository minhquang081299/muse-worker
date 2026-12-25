"""Khung của một tiến trình chạy ngầm: mỗi tên chỉ một tiến trình, có nhịp tim, dừng êm."""
import random
import signal
import threading
import time
import traceback

from .store import JobStore

HEARTBEAT = 5


class Service:
    def __init__(self, name: str, store: JobStore):
        self.service_name = name
        self._store = store
        self._name = f"{name}-{random.getrandbits(40)}"  # trong Docker mọi tiến trình đều là pid 1
        self._stop = threading.Event()
        self._finished = threading.Event()

    def tick(self) -> bool:
        """Làm một bước. Trả về False khi không có gì để làm."""
        raise NotImplementedError

    def is_empty(self) -> bool:
        """Đã hết việc chưa, dùng khi chạy với --het."""
        raise NotImplementedError

    def run(self, until_empty: bool = False) -> bool:
        """Chạy tới khi được yêu cầu dừng. False nếu đã có tiến trình cùng tên."""
        if not self._store.register(self.service_name, self._name):
            return False
        signal.signal(signal.SIGTERM, lambda *_: self._stop.set())  # docker stop: làm nốt bước đang dở
        threading.Thread(target=self._keep_beating, daemon=True).start()
        self.log("bắt đầu", self._name)
        try:
            while not self._should_stop():
                if self.tick():
                    continue
                if until_empty and self.is_empty():
                    break
                self._stop.wait(1)
        finally:
            self._finished.set()
            self._store.unregister(self.service_name, self._name)
            self.log("đã dừng", self._name)
        return True

    def _should_stop(self) -> bool:
        return self._stop.is_set() or self._store.stop_requested(self.service_name, self._name)

    def _keep_beating(self) -> None:
        while not self._finished.wait(HEARTBEAT):
            try:
                self._store.beat(self.service_name, self._name)
            except Exception:
                traceback.print_exc()

    @staticmethod
    def log(*parts) -> None:
        print(time.strftime("%d/%m %H:%M:%S"), *parts, flush=True)
