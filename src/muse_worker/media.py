"""File ảnh, video, tiếng trên máy: tìm trong nội dung việc, đo độ dài, đổi sang dạng Meta nhận."""
import base64
import copy
import mimetypes
import subprocess
from collections.abc import Iterator
from pathlib import Path

from .client import MuseClient
from .errors import InvalidJob

URL_FIELDS = ("image_url", "audio_url", "video_url")
INLINE_LIMIT = 4_000_000  # byte; lớn hơn thì tải lên Files API thay vì nhét vào JSON


def is_local(value: str) -> bool:
    return not value.startswith(("http://", "https://", "data:"))


def media_fields(node) -> Iterator[tuple[dict, str]]:
    """Duyệt mọi (dict, tên trường) chứa đường dẫn hoặc URL của media."""
    if isinstance(node, dict):
        for name, value in list(node.items()):
            if name in URL_FIELDS and isinstance(value, str):
                yield node, name
            else:
                yield from media_fields(value)
    elif isinstance(node, list):
        for item in node:
            yield from media_fields(item)


def resolve_file(value: str, base_dir: Path) -> Path:
    path = (base_dir / value).resolve()
    if not path.is_file():
        raise InvalidJob(f"không có file {path}")
    return path


def resolve_local_files(body: dict, base_dir: Path) -> None:
    """Đổi đường dẫn thành tuyệt đối, vì worker chạy ở thư mục khác."""
    for node, name in media_fields(body):
        if is_local(node[name]):
            node[name] = str(resolve_file(node[name], base_dir))


def embed_local_files(body: dict, client: MuseClient) -> dict:
    """Bản sao của body, file trên máy thay bằng data URL (nhỏ) hoặc file_id (video, file lớn)."""
    body = copy.deepcopy(body)
    for node, name in list(media_fields(body)):
        if not is_local(node[name]):
            continue
        path = Path(node[name])
        if name == "video_url" or path.stat().st_size > INLINE_LIMIT:
            del node[name]
            node["file_id"] = client.upload(path)
        else:
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            node[name] = f"data:{content_type};base64,{base64.b64encode(path.read_bytes()).decode()}"
    return body


def _probe(path: Path, *arguments: str) -> float:
    command = ["ffprobe", "-v", "error", *arguments, "-of", "csv=p=0", str(path)]
    try:
        output = subprocess.run(command, capture_output=True, text=True).stdout
        return float(output.strip().strip(","))
    except FileNotFoundError as error:
        raise InvalidJob("cần cài FFmpeg (lệnh ffprobe) để đo độ dài file") from error
    except ValueError as error:
        raise InvalidJob(f"không đo được độ dài của {path}") from error


def duration_seconds(path: Path) -> float:
    return _probe(path, "-show_entries", "format=duration")


def count_frames(path: Path) -> int:
    return int(_probe(path, "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets"))
