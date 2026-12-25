"""Vòng lặp của một worker: lấy việc, làm một bước, ghi kết quả. Không biết gì về từng API cụ thể."""
import time
import traceback

from .client import MuseClient
from .config import Settings
from .errors import ApiError, Retryable, Uncertain
from .facebook.client import open_page
from .facebook.store import ChannelStore
from .jobs import JobType
from .jobs.base import Context, Done, Failed, Pending, Running
from .service import Service
from .store import Job, JobStore, Status

MAX_SEND_ATTEMPTS = 6
RECONCILE_DELAY = 20


class Worker(Service):
    def __init__(self, job_type: JobType, store: JobStore, settings: Settings):
        super().__init__(job_type.name, store)
        self._type = job_type
        self._settings = settings
        self._client = MuseClient(settings.base_url, settings.api_key)
        self._channels = ChannelStore(settings.data_dir)

    def tick(self) -> bool:
        job = self._store.claim(self._type.name, self._name, self._type.can_reconcile, self._type.max_running)
        if job:
            self._step(job)
        return job is not None

    def is_empty(self) -> bool:
        return not self._store.has_pending(self._type.name)

    def _step(self, job: Job) -> None:
        context = Context(
            client=self._client,
            result_dir=self._settings.result_dir / f"{job.id:05d}_{job.type}",
            known_remote_ids=self._store.known_remote_ids,
            open_page=lambda channel_id: open_page(self._channels, channel_id, self._settings.facebook_url),
        )
        action = {
            Status.SENDING: self._type.send,
            Status.RUNNING: self._type.poll,
            Status.RECONCILING: self._type.reconcile,
        }[job.status]
        try:
            changes = self._after_success(action(job, context))
        except ApiError as error:
            changes = self._after_api_error(job, error)
        except Exception as error:
            traceback.print_exc()
            changes = self._after_bug(job, error)
        self._store.release(job.id, **changes)
        if job.status == Status.SENDING or "status" in changes or changes.get("error"):
            detail = changes.get("error") or changes.get("files") or ""
            self.log(f"#{job.id} {job.status} -> {changes.get('status', job.status)}", detail)

    @staticmethod
    def _after_success(outcome: Done | Failed | Running | Pending) -> dict:
        now = time.time()
        match outcome:
            case Done(files, cost):
                changes = dict(status=Status.DONE, files=files, error=None, finished_at=now)
                return changes if cost is None else {**changes, "cost": cost}
            case Failed(reason, files, cost):
                return dict(status=Status.FAILED, files=files, error=reason, cost=cost, finished_at=now)
            case Running(remote_id, delay):
                return dict(
                    status=Status.RUNNING, remote_id=remote_id, attempts=0, error=None, not_before=now + delay
                )
            case Pending(delay, attempts):
                return dict(attempts=attempts, not_before=now + delay)

    def _after_api_error(self, job: Job, error: ApiError) -> dict:
        now, sending = time.time(), job.status == Status.SENDING
        if isinstance(error, Uncertain):
            # đã dò mà vẫn không biết thì dừng, để người dùng quyết định
            status = Status.RECONCILING if sending and self._type.can_reconcile else Status.UNCERTAIN
            return dict(status=status, attempts=0, not_before=now + RECONCILE_DELAY, error=str(error))
        if isinstance(error, Retryable) and (not sending or job.attempts < MAX_SEND_ATTEMPTS):
            delay = error.retry_after or min(600, 10 * 2 ** min(job.attempts, 6))
            changes = dict(attempts=job.attempts + 1, not_before=now + delay, error=str(error))
            return {**changes, "status": Status.QUEUED, "cost": 0} if sending else changes
        # bị từ chối lúc gửi thì chưa mất tiền; bị từ chối lúc hỏi thăm thì giữ nguyên giá đã ghi
        return dict(status=Status.FAILED, error=str(error), finished_at=now, **({"cost": 0} if sending else {}))

    @staticmethod
    def _after_bug(job: Job, error: Exception) -> dict:
        """Lỗi ngoài dự tính. Nếu xảy ra lúc gửi thì tiền có thể đã mất, nên không gửi lại."""
        message = f"{type(error).__name__}: {error}"
        if job.status == Status.SENDING:
            return dict(status=Status.UNCERTAIN, error=message)
        return dict(attempts=job.attempts + 1, not_before=time.time() + 60, error=message)
