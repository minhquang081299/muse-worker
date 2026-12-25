"""Muse Video 2: việc duy nhất chạy bất đồng bộ, gửi xong phải hỏi thăm rồi tải về."""
import json
import math
from pathlib import Path

from ..errors import InvalidJob, Uncertain
from ..media import duration_seconds, is_local
from ..store import Job
from .base import Context, Done, Failed, JobType, Pending, Running, require_text

PRICE_PER_SECOND = 0.08
MIN_SECONDS, MAX_SECONDS = 4, 30
UNKNOWN_INPUT_SECONDS = 65  # video đầu vào không đo được: tính theo mức dài nhất Meta nhận
POLL_DELAY = 15
RECONCILE_DELAY = 20
RECONCILE_ATTEMPTS = 3
CLOCK_SKEW = 60


class VideoJob(JobType):
    name = "video"
    model = "muse-video-2.0"
    description = "tạo video"
    can_reconcile = True

    def estimate(self, body: dict) -> float:
        require_text(body, "prompt")
        seconds = body.setdefault("duration", 8)  # Meta mặc định 10 giây; ghi rõ để biết giá
        if seconds != "auto" and not (type(seconds) is int and MIN_SECONDS <= seconds <= MAX_SECONDS):
            raise InvalidJob(f"duration phải là số nguyên {MIN_SECONDS}-{MAX_SECONDS} hoặc 'auto'")
        output = MAX_SECONDS if seconds == "auto" else seconds
        return (output + self._input_seconds(body)) * PRICE_PER_SECOND

    @staticmethod
    def _input_seconds(body: dict) -> float:
        """Video đầu vào cũng bị tính tiền theo giây."""
        videos = [*body.get("reference_videos", []), *filter(None, [body.get("previous_video")])]
        paths = [video.get("video_url", "") for video in videos]
        if any(not path or not is_local(path) for path in paths):
            return UNKNOWN_INPUT_SECONDS
        return sum(math.ceil(duration_seconds(Path(path))) for path in paths)

    def send(self, job: Job, context: Context) -> Running:
        body = self.embed(job.body, context)
        return Running(context.client.create("/videos", json=body).json()["id"], POLL_DELAY)

    def poll(self, job: Job, context: Context) -> Done | Failed | Pending:
        video = context.client.get(f"/videos/{job.remote_id}").json()
        if video["status"] in ("queued", "in_progress"):
            return Pending(POLL_DELAY)
        if video["status"] != "completed":
            return Failed(json.dumps(video.get("error"), ensure_ascii=False))
        content = context.client.get(f"/videos/{job.remote_id}/content", timeout=300).content
        return Done([context.save("video.mp4", content), context.save_json("tra_ve.json", video)])

    def reconcile(self, job: Job, context: Context) -> Running | Pending:
        """Mất mạng lúc gửi: tìm trên Meta video có cùng lời lệnh, tạo sau lúc gửi, chưa thuộc việc nào."""
        videos = context.client.get("/videos", params={"limit": 50}).json()["data"]
        known = context.known_remote_ids()
        matches = [
            video["id"]
            for video in videos
            if video.get("prompt") == job.body["prompt"]
            and video.get("created_at", 0) >= job.sent_at - CLOCK_SKEW
            and video["id"] not in known
        ]
        if len(matches) == 1:
            return Running(matches[0], 0)
        if not matches and job.attempts < RECONCILE_ATTEMPTS:
            return Pending(RECONCILE_DELAY, job.attempts + 1)
        raise Uncertain(f"mất mạng lúc gửi, dò thấy {len(matches)} video khớp; xem trên trang Meta trước khi gửi lại")
