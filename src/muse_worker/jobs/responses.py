"""Hai loại việc dùng chung API /responses: văn bản (Muse Spark, Ember, Wonder) và tách vật thể (SAM)."""
import json
from pathlib import Path

from ..errors import InvalidJob
from ..media import count_frames, is_local, media_fields
from ..store import Job
from .base import Context, Done, Failed, JobType, forbid

# USD cho 1 triệu token (vào, ra)
TOKEN_PRICES = {
    "muse-wonder-1.0": (4, 20),
    "muse-spark-1.3": (1.25, 4.25),
    "muse-spark-1.2": (1.25, 4.25),
    "muse-spark-1.1": (1.25, 4.25),
    "muse-ember-1.1": (0.07, 0.35),
    "muse-ember-1.0": (0.3, 1.5),
}
PRICE_PER_IMAGE = 0.0025
PRICE_PER_FRAME = 0.0002
MIN_FRAMES = 50


class ResponsesJob(JobType):
    output_name: str

    def estimate(self, body: dict) -> float:
        if not body.get("input"):
            raise InvalidJob("thiếu 'input'")
        forbid(body, "stream", "background")
        body.setdefault("store", False)
        return self.price_limit(body)

    def price_limit(self, body: dict) -> float:
        raise NotImplementedError

    def actual_cost(self, body: dict, usage: dict) -> float | None:
        return None

    def send(self, job: Job, context: Context) -> Done | Failed:
        result = context.client.create("/responses", json=self.embed(job.body, context)).json()
        files = [
            context.save(self.output_name, self._output_text(result)),
            context.save_json("tra_ve.json", result),
        ]
        cost = self.actual_cost(job.body, result.get("usage") or {})
        if result.get("status") != "completed":
            reason = result.get("error") or result.get("incomplete_details")
            return Failed(f"trạng thái {result.get('status')}: {reason}", files, job.cost if cost is None else cost)
        return Done(files, cost)

    @staticmethod
    def _output_text(result: dict) -> str:
        return "".join(
            part.get("text", "")
            for item in result.get("output", [])
            for part in item.get("content") or []
            if part.get("type") == "output_text"
        )


class TextJob(ResponsesJob):
    name = "van_ban"
    model = "muse-spark-1.3"
    description = "viết, trả lời bằng chữ"
    output_name = "tra_loi.txt"

    def price_limit(self, body: dict) -> float:
        if body["model"] not in TOKEN_PRICES:
            raise InvalidJob(f"model phải là một trong: {', '.join(TOKEN_PRICES)}")
        max_output = body.setdefault("max_output_tokens", 8000)
        input_price, output_price = TOKEN_PRICES[body["model"]]
        characters = len(json.dumps(body, ensure_ascii=False))  # tính dư: mỗi chữ cái một token
        return (characters * input_price + max_output * output_price) / 1e6

    def actual_cost(self, body: dict, usage: dict) -> float | None:
        if "input_tokens" not in usage:
            return None
        input_price, output_price = TOKEN_PRICES[body["model"]]
        return (usage["input_tokens"] * input_price + usage.get("output_tokens", 0) * output_price) / 1e6


class SegmentJob(ResponsesJob):
    name = "tach"
    model = "sam-3.1"
    description = "tách vật thể khỏi ảnh, video"
    output_name = "mat_na.txt"

    def price_limit(self, body: dict) -> float:
        videos = [node["video_url"] for node, name in media_fields(body) if name == "video_url"]
        if not videos:
            return PRICE_PER_IMAGE
        if not all(map(is_local, videos)):
            raise InvalidJob("tách video: dùng file trên máy để biết giá trước")
        return sum(max(MIN_FRAMES, count_frames(Path(video))) for video in videos) * PRICE_PER_FRAME
