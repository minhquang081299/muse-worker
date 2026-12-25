"""Thao tác của giao diện với kênh Facebook và các câu trả lời."""
import time

from ..config import Settings
from ..errors import ApiError, InvalidJob
from ..facebook.client import find_page
from ..facebook.replier import MAX_LENGTH, WINDOW
from ..facebook.store import EDITABLE, Channel, ChannelStore, Reply, ReplyStatus, ReplyStore
from ..jobs.responses import TOKEN_PRICES
from .errors import NotFound

REPLY_LABELS = {
    ReplyStatus.WRITING: "Muse đang soạn",
    ReplyStatus.REVIEW: "chờ duyệt",
    ReplyStatus.APPROVED: "chờ gửi",
    ReplyStatus.SENDING: "đang gửi",
    ReplyStatus.SENT: "đã gửi",
    ReplyStatus.NEEDS_PERSON: "cần người trả lời",
    ReplyStatus.SKIPPED: "đã bỏ qua",
    ReplyStatus.UNCERTAIN: "nghi vấn",
    ReplyStatus.FAILED: "gửi hỏng",
}


class ChannelApi:
    def __init__(self, settings: Settings):
        self._settings = settings
        self._channels = ChannelStore(settings.data_dir)
        self._replies = ReplyStore(settings.data_dir)

    def all(self) -> list[dict]:
        return [self._describe(channel) for channel in self._channels.all()]

    def save(self, values: dict) -> list[dict]:
        if values.get("model") not in TOKEN_PRICES:
            raise InvalidJob("model không hợp lệ")
        channel_id = values.get("id")
        if channel_id is not None and type(channel_id) is not int:
            raise InvalidJob("mã kênh sai")
        page_id, token = str(values.get("page_id") or "").strip(), str(values.get("token") or "").strip()
        if token and page_id.isdigit():  # có mã mới thì hỏi Facebook ngay, sai là biết liền
            try:
                name, page_token = find_page(page_id, token, self._settings.facebook_url)
            except ApiError as error:
                raise InvalidJob(f"Facebook không nhận mã này: {error}") from error
            values = {**values, "token": page_token, "name": values.get("name") or name}
        self._channels.save(values, channel_id)
        return self.all()

    def delete(self, channel_id: int) -> list[dict]:
        self._channels.delete(channel_id)
        return self.all()

    def replies(self) -> list[dict]:
        names = {channel.id: channel.name for channel in self._channels.all()}
        return [self._describe_reply(reply, names) for reply in self._replies.recent()]

    def waiting(self) -> int:
        return len(self._replies.with_status(*EDITABLE))

    def send(self, reply_id: int, request: dict) -> dict:
        reply = self._get(reply_id)
        text = str(request.get("text") or "").strip()
        if not 0 < len(text) <= MAX_LENGTH:
            raise InvalidJob(f"câu trả lời phải từ 1 đến {MAX_LENGTH} ký tự")
        if reply.received_at < time.time() - WINDOW:
            raise InvalidJob("đã quá 24 giờ, Facebook không cho trả lời nữa")
        return self._change(reply_id, status=ReplyStatus.APPROVED, answer=text, error=None)

    def skip(self, reply_id: int) -> dict:
        self._get(reply_id)
        return self._change(reply_id, status=ReplyStatus.SKIPPED)

    # ----

    def _get(self, reply_id: int) -> Reply:
        reply = self._replies.get(reply_id)
        if reply is None:
            raise NotFound
        return reply

    def _change(self, reply_id: int, **fields) -> dict:
        if not self._replies.change(reply_id, EDITABLE, **fields):
            raise InvalidJob("câu này vừa đổi trạng thái, không làm được nữa")
        return self._describe_reply(self._get(reply_id), {})

    @staticmethod
    def _describe(channel: Channel) -> dict:
        """Mọi cấu hình trừ mã truy cập."""
        hidden = ("token", "messages_since", "comments_since")
        return {name: value for name, value in vars(channel).items() if name not in hidden}

    @staticmethod
    def _describe_reply(reply: Reply, names: dict[int, str]) -> dict:
        return {
            "id": reply.id,
            "channel": names.get(reply.channel_id, ""),
            "kind": reply.kind,
            "sender": reply.sender_name,
            "question": reply.question,
            "answer": reply.answer,
            "status": reply.status,
            "label": REPLY_LABELS[reply.status],
            "editable": reply.status in EDITABLE,
            "error": reply.error,
            "received_at": reply.received_at,
        }
