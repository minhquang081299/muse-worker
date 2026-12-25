"""Các thao tác của giao diện, độc lập với HTTP. Mọi việc đều đi qua hàng đợi, nên trần tiền vẫn có hiệu lực."""
import re
import secrets
from pathlib import Path

from .. import background
from ..config import Settings
from ..errors import InvalidJob
from ..jobs import JOB_TYPES
from ..media import is_local, media_fields
from ..services import SERVICES
from ..store import STATUS_LABELS, Job, JobStore, Status
from .channels import ChannelApi
from .errors import NotFound

MAX_UPLOAD = 200_000_000


class WebApi:
    def __init__(self, settings: Settings, store: JobStore):
        self._settings = settings
        self._store = store
        self.channels = ChannelApi(settings)
        self._uploads = settings.data_dir / "tai_len"
        self._uploads.mkdir(parents=True, exist_ok=True)

    def state(self) -> dict:
        return {
            "workers": {name: self._store.is_alive(name) for name in SERVICES},
            "spent": self._store.spent_today(),
            "limit": self._settings.daily_limit,
            "has_key": bool(self._settings.api_key),
            "can_manage": not self._settings.external_workers,
            "waiting": self.channels.waiting(),
            "jobs": [self._describe(job) for job in reversed(self._store.recent(60))],
        }

    def job(self, job_id: int) -> dict:
        return self._describe(self._get(job_id))

    def estimate(self, request: dict) -> dict:
        return {"estimate": self._prepare(request)[2]}

    def submit(self, request: dict) -> dict:
        job_type, body, estimate = self._prepare(request)
        return self.job(self._store.add(job_type, body, estimate))

    def retry(self, job_id: int, request: dict) -> dict:
        return self._changed(job_id, self._store.retry(job_id, sure=request.get("sure") is True))

    def cancel(self, job_id: int) -> dict:
        return self._changed(job_id, self._store.cancel(job_id))

    def set_workers(self, request: dict) -> dict:
        if self._settings.external_workers:
            raise InvalidJob("worker do Docker quản lý: dùng docker compose up -d hoặc stop")
        names = [name for name in request.get("types") or SERVICES if name in SERVICES]
        if request.get("on") is True:
            self._settings.require_key()
            background.start(self._store, names, self._settings.data_dir / "log")
        else:
            background.stop(self._store, names)
        return self.state()

    def new_upload(self, name: str) -> Path:
        """Chỗ lưu file người dùng chọn. Tên do máy chủ đặt, chỉ giữ lại phần đuôi."""
        suffix = Path(name).suffix.lower()
        if not re.fullmatch(r"\.[a-z0-9]{1,5}", suffix):
            raise InvalidJob("file phải có đuôi, ví dụ .png")
        return self._uploads / f"{secrets.token_hex(8)}{suffix}"

    def result_file(self, job_id: int, number: int) -> Path:
        files = self._get(job_id).files
        if not 0 <= number < len(files) or not Path(files[number]).is_file():
            raise NotFound
        return Path(files[number])

    # ----

    def _get(self, job_id: int) -> Job:
        job = self._store.get(job_id)
        if job is None:
            raise NotFound
        return job

    def _prepare(self, request: dict) -> tuple[str, dict, float]:
        job_type, body = request.get("type"), request.get("body")
        if job_type not in JOB_TYPES or not isinstance(body, dict):
            raise InvalidJob("yêu cầu không hợp lệ")
        self._only_uploads(body)
        source = body.pop("from_job", None)  # đăng file kết quả của một việc khác
        if isinstance(source, list) and len(source) == 2 and all(type(number) is int for number in source):
            body["file"] = str(self.result_file(*source))
        return job_type, *JOB_TYPES[job_type].prepare(body, self._uploads)

    def _only_uploads(self, body: dict) -> None:
        """Trang web chỉ được dùng file đã tải lên, không đọc được file khác trên máy."""
        paths = [node[name] for node, name in media_fields(body) if is_local(node[name])]
        paths += [body[name] for name in ("audio", "file") if isinstance(body.get(name), str)]
        if any((self._uploads / path).resolve().parent != self._uploads.resolve() for path in paths):
            raise InvalidJob("chỉ dùng được file đã chọn trên giao diện")

    def _changed(self, job_id: int, result: tuple[Status | None, bool]) -> dict:
        old, changed = result
        if old is None:
            raise NotFound
        if not changed:
            raise InvalidJob(f"việc đang ở trạng thái '{STATUS_LABELS[old]}', không làm được")
        return self.job(job_id)

    @staticmethod
    def _describe(job: Job) -> dict:
        return {
            "id": job.id,
            "type": job.type,
            "status": job.status,
            "label": STATUS_LABELS[job.status],
            "title": _title(job),
            "price": job.cost if job.sent_at else job.estimate,
            "error": job.error,
            "files": [Path(file).name for file in job.files],
            "created_at": job.created_at,
        }


def _title(job: Job) -> str:
    """Câu người dùng đã viết, để nhận ra việc trong danh sách."""
    content = job.body.get("prompt") or job.body.get("message") or job.body.get("input") or ""
    if isinstance(content, list):
        content = content[-1].get("content", "") if isinstance(content[-1], dict) else ""
    if isinstance(content, list):
        content = " ".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return str(content).strip()[:200]
