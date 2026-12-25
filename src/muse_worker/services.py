"""Danh sách các tiến trình chạy ngầm: mỗi loại việc một worker, cộng tiến trình trả lời khách."""
from .config import Settings
from .facebook import replier
from .jobs import JOB_TYPES
from .service import Service
from .store import JobStore
from .worker import Worker

SERVICES = (*JOB_TYPES, replier.NAME)


def create(name: str, store: JobStore, settings: Settings) -> Service:
    if name == replier.NAME:
        return replier.Replier(store, settings)
    return Worker(JOB_TYPES[name], store, settings)
