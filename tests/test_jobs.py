"""Từng loại việc: gửi đúng chỗ, lưu đúng kết quả, tính đúng tiền, từ chối nội dung sai."""
import json
import wave
from pathlib import Path

import pytest

from muse_worker.errors import InvalidJob
from muse_worker.jobs import JOB_TYPES
from muse_worker.store import Status

IMAGE = {"image_url": "a.png"}


def write_wav(path: Path, seconds: int) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\0" * 32000 * seconds)


@pytest.mark.parametrize(
    ("job_type", "body", "path", "cost"),
    [
        ("video", {"prompt": "p", "reference_images": [IMAGE]}, "/videos", 0.64),
        ("anh", {"prompt": "p"}, "/images/generations", 0.01),
        ("anh", {"prompt": "p", "images": [IMAGE]}, "/images/edits", 0.01),
        ("nghe", {"audio": "a.wav"}, "/asr/transcribe", 2 / 3600 * 0.18),
        ("van_ban", {"input": "chào"}, "/responses", 0.0055),
        ("tach", {"input": [{"role": "user", "content": [IMAGE]}]}, "/responses", 0.0025),
    ],
)
def test_success(bench, meta, job_type, body, path, cost):
    (bench.folder / "a.png").write_bytes(b"png")
    write_wav(bench.folder / "a.wav", 2)
    job = bench.do(job_type, body)
    assert (job.status, job.error) == (Status.DONE, None)
    assert meta.paths == [path]
    assert job.cost == pytest.approx(cost)
    assert job.files and all(Path(file).is_file() for file in job.files)
    if "a.png" in json.dumps(body):
        assert b"data:image/png;base64," in meta.calls[0][1]


def test_large_file_is_uploaded(bench, meta, monkeypatch):
    monkeypatch.setattr("muse_worker.media.INLINE_LIMIT", 2)
    (bench.folder / "a.png").write_bytes(b"png")
    assert bench.do("anh", {"prompt": "p", "images": [IMAGE]}).status == Status.DONE
    assert meta.paths == ["/files", "/images/edits"]
    assert json.loads(meta.calls[1][1])["images"] == [{"file_id": "file-1"}]


@pytest.mark.parametrize(
    ("job_type", "body"),
    [
        ("video", {"prompt": "p", "duration": 3}),
        ("video", {"prompt": " "}),
        ("anh", {"prompt": "p", "n": 11}),
        ("anh", {"prompt": "p", "images": [{"image_url": "mat.png"}]}),
        ("nghe", {}),
        ("van_ban", {"input": "p", "model": "la"}),
        ("van_ban", {"input": "p", "stream": True}),
        ("tach", {"input": [{"video_url": "https://vi.du/a.mp4"}]}),
        ("anh", ["không phải object"]),
    ],
)
def test_invalid_body(tmp_path, job_type, body):
    with pytest.raises(InvalidJob):
        JOB_TYPES[job_type].prepare(body, tmp_path)


def test_examples_are_valid(tmp_path):
    (tmp_path / "a.png").write_bytes(b"png")
    write_wav(tmp_path / "a.wav", 1)
    for example in (Path(__file__).parents[1] / "vi_du").glob("*.json"):
        text = example.read_text(encoding="utf-8")
        body = json.loads(text.replace("D:/duong/dan/anh.png", "a.png"))
        if example.stem == "nghe":
            body["audio"] = "a.wav"
        JOB_TYPES[example.stem].prepare(body, tmp_path)
