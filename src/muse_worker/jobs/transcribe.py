"""Muse Voice Transcribe: file tiếng thành chữ."""
import json
import mimetypes
from pathlib import Path

from ..errors import InvalidJob
from ..media import duration_seconds, resolve_file
from ..store import Job
from .base import Context, Done, JobType, require_text

PRICE_PER_HOUR = 0.18
MAX_SECONDS = 600
MAX_BYTES = 32_000_000


class TranscribeJob(JobType):
    name = "nghe"
    model = "muse-voice-transcribe-1.0"
    description = "giọng nói thành chữ"

    def prepare(self, body: dict, base_dir: Path) -> tuple[dict, float]:
        if isinstance(body, dict):
            require_text(body, "audio")
            body = {**body, "audio": str(resolve_file(body["audio"], base_dir))}
        return super().prepare(body, base_dir)

    def estimate(self, body: dict) -> float:
        path = Path(body["audio"])
        seconds = duration_seconds(path)
        if seconds > MAX_SECONDS:
            raise InvalidJob("Meta chỉ nhận tối đa 10 phút một file, hãy cắt nhỏ")
        if path.stat().st_size > MAX_BYTES:
            raise InvalidJob("file quá 32 MB")
        body.setdefault("audioEncoding", "WAV" if path.suffix.lower() == ".wav" else "OGG_OPUS")
        return seconds / 3600 * PRICE_PER_HOUR

    def send(self, job: Job, context: Context) -> Done:
        path = Path(job.body["audio"])
        request = {name: value for name, value in job.body.items() if name != "audio"}
        content_type = mimetypes.guess_type(path.name)[0] or "audio/wav"
        parts = [
            ("request", (None, json.dumps(request), "application/json")),
            ("audio", (path.name, path.read_bytes(), content_type)),
        ]
        result = context.client.create("/asr/transcribe", files=parts).json()
        return Done([context.save("loi.txt", result["transcript"]), context.save_json("tra_ve.json", result)])
