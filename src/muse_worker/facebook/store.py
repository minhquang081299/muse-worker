"""Cấu hình kênh và hàng chờ trả lời, lưu trong kenh.db.

Mã truy cập chỉ nằm ở đây, không bao giờ trả ra giao diện.
"""
import re
import sqlite3
import time
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from .. import database
from ..errors import InvalidJob

KEEP_REPLIES = 30 * 86_400  # giây; tin của khách chỉ giữ 30 ngày


class Mode(StrEnum):
    OFF = "off"
    APPROVE = "approve"  # Muse soạn, người dùng duyệt rồi mới gửi
    AUTO = "auto"


class ReplyStatus(StrEnum):
    WRITING = "writing"  # Muse đang soạn
    REVIEW = "review"  # chờ người dùng duyệt
    APPROVED = "approved"  # chờ gửi
    SENDING = "sending"
    SENT = "sent"
    NEEDS_PERSON = "needs_person"  # Muse không tự trả lời được
    SKIPPED = "skipped"
    UNCERTAIN = "uncertain"  # mất mạng lúc gửi, có thể khách đã nhận
    FAILED = "failed"


OPEN = (ReplyStatus.WRITING, ReplyStatus.REVIEW, ReplyStatus.APPROVED, ReplyStatus.NEEDS_PERSON)
EDITABLE = (ReplyStatus.REVIEW, ReplyStatus.NEEDS_PERSON, ReplyStatus.FAILED)

SCHEMA = """
CREATE TABLE IF NOT EXISTS channels(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    page_id TEXT NOT NULL UNIQUE,
    token TEXT NOT NULL,
    enabled INTEGER NOT NULL,
    messages TEXT NOT NULL,             -- Mode
    comments TEXT NOT NULL,             -- Mode
    messages_since REAL NOT NULL,       -- chỉ trả lời tin đến sau lúc bật
    comments_since REAL NOT NULL,
    guide TEXT NOT NULL,                -- thông tin và cách nói của kênh, đưa cho Muse
    model TEXT NOT NULL,
    disclosure TEXT NOT NULL,           -- câu báo đây là trả lời tự động
    daily_replies INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS replies(
    id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL,
    kind TEXT NOT NULL,                 -- message | comment
    source_id TEXT NOT NULL,            -- mã tin hoặc bình luận của khách
    thread_id TEXT NOT NULL,            -- mã cuộc trò chuyện hoặc bình luận
    sender_id TEXT NOT NULL,
    sender_name TEXT NOT NULL,
    question TEXT NOT NULL,
    received_at REAL NOT NULL,
    status TEXT NOT NULL,
    job_id INTEGER,                     -- việc van_ban soạn câu trả lời
    answer TEXT NOT NULL DEFAULT '',
    error TEXT,
    sent_id TEXT,
    sent_at REAL,
    created_at REAL NOT NULL,
    UNIQUE(channel_id, source_id)       -- mỗi tin chỉ trả lời một lần
);
"""


@dataclass(frozen=True)
class Channel:
    id: int
    name: str
    page_id: str
    token: str = field(repr=False)
    enabled: bool
    messages: Mode
    comments: Mode
    messages_since: float
    comments_since: float
    guide: str
    model: str
    disclosure: str
    daily_replies: int

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Channel":
        modes = dict(messages=Mode(row["messages"]), comments=Mode(row["comments"]), enabled=bool(row["enabled"]))
        return cls(**{**dict(row), **modes})


@dataclass(frozen=True)
class Reply:
    id: int
    channel_id: int
    kind: str
    source_id: str
    thread_id: str
    sender_id: str
    sender_name: str
    question: str
    received_at: float
    status: ReplyStatus
    job_id: int | None
    answer: str
    error: str | None
    sent_id: str | None
    sent_at: float | None
    created_at: float

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Reply":
        return cls(**{**dict(row), "status": ReplyStatus(row["status"])})


class _Store:
    def __init__(self, data_dir: Path):
        self._path = data_dir / "kenh.db"
        database.create(self._path, SCHEMA)

    def _transaction(self):
        return database.transaction(self._path)


class ChannelStore(_Store):
    def all(self) -> list[Channel]:
        with self._transaction() as db:
            return [Channel.from_row(row) for row in db.execute("SELECT * FROM channels ORDER BY id")]

    def get(self, channel_id: int) -> Channel | None:
        with self._transaction() as db:
            row = db.execute("SELECT * FROM channels WHERE id=?", (channel_id,)).fetchone()
            return Channel.from_row(row) if row else None

    def save(self, values: dict, channel_id: int | None = None) -> int:
        """Thêm hoặc sửa kênh. Khi sửa, bỏ trống token là giữ token cũ."""
        old = self.get(channel_id) if channel_id else None
        if channel_id and not old:
            raise InvalidJob("không có kênh này")
        fields = _check(values, old)
        with self._transaction() as db:
            try:
                if old:
                    assignments = ", ".join(f"{name}=?" for name in fields)
                    db.execute(f"UPDATE channels SET {assignments} WHERE id=?", (*fields.values(), old.id))
                    return old.id
                marks = ",".join("?" * len(fields))
                sql = f"INSERT INTO channels({','.join(fields)}) VALUES({marks})"
                return db.execute(sql, tuple(fields.values())).lastrowid
            except sqlite3.IntegrityError as error:
                raise InvalidJob("trang này đã có trong danh sách kênh") from error

    def delete(self, channel_id: int) -> None:
        with self._transaction() as db:
            db.execute("DELETE FROM replies WHERE channel_id=?", (channel_id,))
            db.execute("DELETE FROM channels WHERE id=?", (channel_id,))


def _check(values: dict, old: Channel | None) -> dict:
    def text(name: str, limit: int) -> str:
        value = str(values.get(name) or "").strip()
        if len(value) > limit:
            raise InvalidJob(f"'{name}' quá dài, tối đa {limit} ký tự")
        return value

    page_id = text("page_id", 40)
    if not re.fullmatch(r"\d+", page_id):
        raise InvalidJob("ID trang phải là dãy số")
    token = text("token", 1000) or (old.token if old and old.page_id == page_id else "")
    if not re.fullmatch(r"[\x21-\x7e]+", token):
        raise InvalidJob("thiếu mã truy cập của trang, hoặc mã có ký tự lạ")
    try:
        messages, comments = Mode(values.get("messages", "off")), Mode(values.get("comments", "off"))
        daily_replies = int(values.get("daily_replies", 50))
    except (ValueError, TypeError) as error:
        raise InvalidJob("cấu hình kênh sai") from error
    if not 1 <= daily_replies <= 1000:
        raise InvalidJob("số trả lời mỗi ngày phải từ 1 đến 1000")
    disclosure = text("disclosure", 200)
    if Mode.AUTO in (messages, comments) and not disclosure:
        raise InvalidJob("tự trả lời thì phải có câu báo đây là trả lời tự động")
    enabled = values.get("enabled") is True
    now = time.time()

    def since(mode: Mode, old_mode: Mode | None, old_since: float) -> float:
        was_on = old and old.enabled and old.page_id == page_id and old_mode != Mode.OFF
        return old_since if was_on and mode != Mode.OFF else now

    return dict(
        name=text("name", 100) or page_id,
        page_id=page_id,
        token=token,
        enabled=enabled,
        messages=messages,
        comments=comments,
        messages_since=since(messages, old and old.messages, old.messages_since if old else 0),
        comments_since=since(comments, old and old.comments, old.comments_since if old else 0),
        guide=text("guide", 8000),
        model=text("model", 60) or "muse-spark-1.3",
        disclosure=disclosure,
        daily_replies=daily_replies,
    )


class ReplyStore(_Store):
    def add(self, **fields) -> int | None:
        """None nếu tin này đã được ghi nhận."""
        fields = {"status": ReplyStatus.WRITING, "created_at": time.time(), **fields}
        marks = ",".join("?" * len(fields))
        with self._transaction() as db:
            cursor = db.execute(
                f"INSERT OR IGNORE INTO replies({','.join(fields)}) VALUES({marks})", tuple(fields.values())
            )
            return cursor.lastrowid if cursor.rowcount else None

    def get(self, reply_id: int) -> Reply | None:
        with self._transaction() as db:
            row = db.execute("SELECT * FROM replies WHERE id=?", (reply_id,)).fetchone()
            return Reply.from_row(row) if row else None

    def recent(self, limit: int = 100) -> list[Reply]:
        with self._transaction() as db:
            rows = db.execute("SELECT * FROM replies ORDER BY id DESC LIMIT ?", (limit,))
            return [Reply.from_row(row) for row in rows]

    def with_status(self, *statuses: ReplyStatus) -> list[Reply]:
        marks = ",".join("?" * len(statuses))
        with self._transaction() as db:
            rows = db.execute(f"SELECT * FROM replies WHERE status IN({marks}) ORDER BY id", statuses)
            return [Reply.from_row(row) for row in rows]

    def open_in_thread(self, channel_id: int, thread_id: str) -> list[Reply]:
        return [
            reply for reply in self.with_status(*OPEN)
            if (reply.channel_id, reply.thread_id) == (channel_id, thread_id)
        ]

    def known(self, channel_id: int, source_id: str) -> bool:
        """Đã ghi nhận, hoặc chính là câu do kênh gửi ra."""
        with self._transaction() as db:
            sql = "SELECT 1 FROM replies WHERE channel_id=? AND (source_id=? OR sent_id=?)"
            return db.execute(sql, (channel_id, source_id, source_id)).fetchone() is not None

    def count_since(self, channel_id: int, since: float, sender_id: str | None = None) -> int:
        with self._transaction() as db:
            sql = "SELECT COUNT(*) FROM replies WHERE channel_id=? AND created_at>=? AND (? IS NULL OR sender_id=?)"
            return db.execute(sql, (channel_id, since, sender_id, sender_id)).fetchone()[0]

    def last_sent(self, channel_id: int, thread_id: str) -> float:
        with self._transaction() as db:
            sql = "SELECT COALESCE(MAX(sent_at), 0) FROM replies WHERE channel_id=? AND thread_id=? AND status='sent'"
            return db.execute(sql, (channel_id, thread_id)).fetchone()[0]

    def change(self, reply_id: int, expected: tuple[ReplyStatus, ...], **fields) -> bool:
        """Chỉ đổi khi trạng thái hiện tại nằm trong `expected`, để người dùng và tiến trình không giẫm lên nhau."""
        assignments = ", ".join(f"{name}=?" for name in fields)
        marks = ",".join("?" * len(expected))
        with self._transaction() as db:
            sql = f"UPDATE replies SET {assignments} WHERE id=? AND status IN({marks})"
            return db.execute(sql, (*fields.values(), reply_id, *expected)).rowcount == 1

    def purge(self) -> None:
        with self._transaction() as db:
            db.execute("DELETE FROM replies WHERE created_at<?", (time.time() - KEEP_REPLIES,))
