"""Muse Image: tạo ảnh, hoặc sửa ảnh khi body có 'images'."""
import base64

from ..errors import InvalidJob
from ..store import Job
from .base import Context, Done, Failed, JobType, forbid, require_text

PRICE_PER_IMAGE = 0.01
MAX_IMAGES = 10


class ImageJob(JobType):
    name = "anh"
    model = "muse-image-2.0"
    description = "tạo hoặc sửa ảnh"

    def estimate(self, body: dict) -> float:
        require_text(body, "prompt")
        forbid(body, "stream")
        if body.get("response_format", "b64_json") != "b64_json":
            raise InvalidJob("response_format phải là 'b64_json' để worker lưu được ảnh")
        body.setdefault("output_format", "png")
        count = body.setdefault("n", 1)
        if type(count) is not int or not 1 <= count <= MAX_IMAGES:
            raise InvalidJob(f"n phải từ 1 đến {MAX_IMAGES}")
        return count * PRICE_PER_IMAGE

    def send(self, job: Job, context: Context) -> Done | Failed:
        body = self.embed(job.body, context)
        path = "/images/edits" if body.get("images") else "/images/generations"
        result = context.client.create(path, json=body).json()
        extension = result.get("output_format") or body["output_format"]
        files = [
            context.save(f"{number}.{extension}", base64.b64decode(image["b64_json"]))
            for number, image in enumerate(result["data"], 1)
        ]
        if not files:
            return Failed("Meta không trả ảnh nào (có thể bị bộ lọc chặn)")
        return Done(files, len(files) * PRICE_PER_IMAGE)
