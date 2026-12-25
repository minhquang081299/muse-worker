"""Các lệnh Graph API của một trang Facebook."""
import json
import mimetypes
from datetime import datetime
from pathlib import Path

import requests

from ..client import HttpClient
from ..errors import Rejected
from .store import ChannelStore

RATE_LIMIT_CODES = {4, 17, 32, 613, 80001, 80006}
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg")
VIDEO_SUFFIXES = (".mp4", ".mov")


def _error_code(response: requests.Response) -> int | None:
    try:
        return response.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return None


class GraphClient(HttpClient):
    def is_overloaded(self, response: requests.Response) -> bool:
        return super().is_overloaded(response) or _error_code(response) in RATE_LIMIT_CODES


def open_page(channels: ChannelStore, channel_id: int, base_url: str) -> "FacebookPage":
    channel = channels.get(channel_id)
    if channel is None or not channel.enabled:
        raise Rejected("kênh không tồn tại hoặc đang tắt")
    return FacebookPage(channel.page_id, channel.token, base_url)


def find_page(page_id: str, token: str, base_url: str) -> tuple[str, str]:
    """Kiểm tra mã truy cập. Trả về (tên trang, mã của trang); mã người dùng được đổi sang mã trang."""
    page = GraphClient(base_url, token).get(f"/{page_id}", params={"fields": "name,access_token"}).json()
    return page["name"], page.get("access_token") or token


class FacebookPage:
    def __init__(self, page_id: str, token: str, base_url: str):
        self.page_id = page_id
        self._graph = GraphClient(base_url, token)
        self._video = GraphClient(base_url.replace("//graph.", "//graph-video."), token)

    # ---- đăng bài: chỉ lệnh cuối cùng mới làm bài hiện ra, các bước trước gửi lại được

    def post_text(self, message: str, public: bool) -> str:
        return self._publish({"message": message}, public)

    def post_image(self, path: Path, message: str, public: bool) -> str:
        content_type = mimetypes.guess_type(path.name)[0]
        with path.open("rb") as source:
            photo = self._graph.send(
                f"/{self.page_id}/photos",
                data={"published": "false", "temporary": "true"},
                files={"source": (path.name, source, content_type)},
            ).json()
        attached = json.dumps({"media_fbid": photo["id"]})
        return self._publish({"message": message, "attached_media[0]": attached}, public)

    def _publish(self, fields: dict, public: bool) -> str:
        data = {**fields, "published": str(public).lower()}
        return self._graph.create(f"/{self.page_id}/feed", data=data).json()["id"]

    def post_video(self, path: Path, message: str, public: bool) -> str:
        url = f"/{self.page_id}/videos"
        size = path.stat().st_size
        started = self._video.send(url, data={"upload_phase": "start", "file_size": size}).json()
        session = started["upload_session_id"]
        start, end = int(started["start_offset"]), int(started["end_offset"])
        with path.open("rb") as source:
            while start < end:
                source.seek(start)
                fields = {"upload_phase": "transfer", "upload_session_id": session, "start_offset": start}
                chunk = {"video_file_chunk": (path.name, source.read(end - start), "application/octet-stream")}
                moved = self._video.send(url, data=fields, files=chunk).json()
                start, end = int(moved["start_offset"]), int(moved["end_offset"])
        finish = {"upload_phase": "finish", "upload_session_id": session, "description": message}
        self._video.create(url, data={**finish, "published": str(public).lower()})
        return str(started["video_id"])

    # ---- tin nhắn và bình luận

    def conversations(self) -> list[dict]:
        """Các cuộc trò chuyện mới nhất, tin nhắn xếp từ cũ tới mới."""
        messages = "messages.limit(10){id,created_time,from,message}"
        params = {"platform": "messenger", "fields": f"id,updated_time,{messages}", "limit": 20}
        found = self._graph.get(f"/{self.page_id}/conversations", params=params).json()["data"]
        for conversation in found:
            items = (conversation.get("messages") or {}).get("data", [])
            # Facebook trả mới trước cũ sau, giờ chỉ chính xác tới giây: đảo lại rồi mới xếp
            conversation["messages"] = sorted(reversed(items), key=lambda item: parse_time(item["created_time"]))
        return found

    def comments(self) -> list[dict]:
        """Bình luận mới nhất dưới các bài gần đây, kèm nội dung bài."""
        comments = "comments.order(reverse_chronological).filter(stream).limit(25){id,created_time,from,message}"
        params = {"fields": f"id,message,{comments}", "limit": 10}
        posts = self._graph.get(f"/{self.page_id}/feed", params=params).json()["data"]
        return [
            {**comment, "post": post.get("message", "")}
            for post in posts
            for comment in (post.get("comments") or {}).get("data", [])
        ]

    def send_message(self, recipient_id: str, text: str) -> str:
        body = {"recipient": {"id": recipient_id}, "messaging_type": "RESPONSE", "message": {"text": text}}
        return self._graph.create(f"/{self.page_id}/messages", json=body).json()["message_id"]

    def reply_comment(self, comment_id: str, text: str) -> str:
        return self._graph.create(f"/{comment_id}/comments", data={"message": text}).json()["id"]


def parse_time(value: str) -> float:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S%z").timestamp()
