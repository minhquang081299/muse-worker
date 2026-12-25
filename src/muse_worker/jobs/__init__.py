"""Danh sách các loại việc."""
from .base import JobType
from .image import ImageJob
from .post import PostJob
from .responses import SegmentJob, TextJob
from .transcribe import TranscribeJob
from .video import VideoJob

JOB_TYPES: dict[str, JobType] = {
    job_type.name: job_type
    for job_type in (VideoJob(), ImageJob(), TranscribeJob(), TextJob(), SegmentJob(), PostJob())
}
