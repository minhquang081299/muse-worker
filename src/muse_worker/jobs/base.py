"""Khuôn chung của một loại việc. Thêm API mới = viết một lớp con của JobType rồi đăng ký trong __init__.py."""
import json
import os
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..client import MuseClient
from ..errors import InvalidJob, Rejected, Retryable
from ..facebook.client import FacebookPage
from ..media import embed_local_files, resolve_local_files
from ..store import Job


# ---- kết quả của một bước
@dataclass(frozen=True)
class Done:
    files: list[str]
    cost: float | None = None  # None: giữ giá ước tính


@dataclass(frozen=True)
class Failed:
    reason: str
    files: list[str] = field(default_factory=list)
    cost: float = 0


@dataclass(frozen=True)
class Running:
    """Meta đã nhận và đang làm, hỏi lại sau `delay` giây."""

    remote_id: str
    delay: float


@dataclass(frozen=True)
class Pending:
    """Chưa có gì mới, thử lại bước này sau `delay` giây."""

    delay: float
    attempts: int = 0


@dataclass(frozen=True)
class Context:
    client: MuseClient
    result_dir: Path
    known_remote_ids: Callable[[], set[str]]
    open_page: Callable[[int], FacebookPage]

    def save(self, name: str, content: bytes | str) -> str:
        """Ghi qua file tạm, để không bao giờ có file kết quả dở dang."""
        self.result_dir.mkdir(parents=True, exist_ok=True)
        target, partial = self.result_dir / name, self.result_dir / f"{name}.part"
        partial.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        os.replace(partial, target)
        return str(target)

    def save_json(self, name: str, content: dict) -> str:
        return self.save(name, json.dumps(content, ensure_ascii=False, indent=1))


class JobType(ABC):
    name: str
    model: str
    description: str
    max_running = 4  # số việc Meta làm cùng lúc
    can_reconcile = False  # có cách dò trên Meta xem việc đã được nhận chưa

    def prepare(self, body: dict, base_dir: Path) -> tuple[dict, float]:
        """Kiểm tra trước khi xếp hàng. Trả về (body hoàn chỉnh, giá USD tối đa). Sai thì ném InvalidJob."""
        if not isinstance(body, dict):
            raise InvalidJob("nội dung việc phải là một đối tượng JSON")
        body = {"model": self.model, **body}
        resolve_local_files(body, base_dir)
        return body, self.estimate(body)

    @abstractmethod
    def estimate(self, body: dict) -> float:
        """Kiểm tra body, điền giá trị mặc định ảnh hưởng tới giá và trả về giá tối đa."""

    @abstractmethod
    def send(self, job: Job, context: Context) -> Done | Failed | Running:
        """Gửi việc. Được gọi đúng một lần cho mỗi lần trả tiền."""

    def poll(self, job: Job, context: Context) -> Done | Failed | Pending:
        raise NotImplementedError

    def reconcile(self, job: Job, context: Context) -> Running | Pending:
        raise NotImplementedError

    @staticmethod
    def embed(body: dict, context: Context) -> dict:
        """Tải file lên trước khi gửi. Lúc này chưa tạo việc nên mọi lỗi mạng đều gửi lại được."""
        try:
            return embed_local_files(body, context.client)
        except (Retryable, Rejected) as error:
            error.args = (f"tải file lên: {error}",)
            raise
        except OSError as error:
            raise Rejected(f"không đọc được file: {error}") from error


def require_text(body: dict, field_name: str) -> None:
    if not str(body.get(field_name) or "").strip():
        raise InvalidJob(f"thiếu '{field_name}'")


def forbid(body: dict, *names: str) -> None:
    for name in names:
        if body.get(name):
            raise InvalidJob(f"worker không hỗ trợ '{name}'")
