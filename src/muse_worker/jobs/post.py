"""Đăng chữ, ảnh hoặc video lên một kênh Facebook. Không tốn tiền Muse."""
from pathlib import Path

from ..errors import InvalidJob, Rejected
from ..facebook.client import IMAGE_SUFFIXES, VIDEO_SUFFIXES
from ..media import resolve_file
from ..store import Job
from .base import Context, Done, JobType

MAX_IMAGE_BYTES = 4_000_000


class PostJob(JobType):
    name = "dang"
    model = ""
    description = "đăng bài lên kênh Facebook"
    max_running = 1

    def prepare(self, body: dict, base_dir: Path) -> tuple[dict, float]:
        if not isinstance(body, dict) or type(body.get("channel")) is not int:
            raise InvalidJob("thiếu 'channel' (mã kênh, xem ở mục Kênh)")
        message, file = str(body.get("message") or "").strip(), body.get("file")
        if not message and not file:
            raise InvalidJob("bài phải có nội dung hoặc file")
        if file:
            path = resolve_file(str(file), base_dir)
            if path.suffix.lower() not in IMAGE_SUFFIXES + VIDEO_SUFFIXES:
                raise InvalidJob("chỉ đăng được ảnh PNG, JPG hoặc video MP4, MOV")
            if path.suffix.lower() in IMAGE_SUFFIXES and path.stat().st_size > MAX_IMAGE_BYTES:
                raise InvalidJob("ảnh quá 4 MB, Facebook không nhận")
            file = str(path)
        # không ghi rõ công khai thì để ẩn
        fields = {"channel": body["channel"], "message": message, "file": file, "public": body.get("public") is True}
        return fields, 0.0

    def estimate(self, body: dict) -> float:
        return 0.0

    def send(self, job: Job, context: Context) -> Done:
        page = context.open_page(job.body["channel"])
        message, public = job.body["message"], job.body["public"]
        if not job.body["file"]:
            post_id = page.post_text(message, public)
        else:
            path = Path(job.body["file"])
            if not path.is_file():
                raise Rejected(f"không còn file {path}")
            post = page.post_image if path.suffix.lower() in IMAGE_SUFFIXES else page.post_video
            post_id = post(path, message, public)
        link = f"https://www.facebook.com/{post_id}"
        return Done([context.save_json("bai_dang.json", {"id": post_id, "link": link, "public": public})], 0)
