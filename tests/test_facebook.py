"""Kênh Facebook: đăng bài đúng chế độ, mỗi khách chỉ được trả lời một lần, không lộ mã truy cập."""
import dataclasses
import json
import time

import pytest
from fake_facebook import PAGE, PAGE_TOKEN, USER_TOKEN, FakeFacebook

from muse_worker.errors import InvalidJob
from muse_worker.facebook.replier import Replier
from muse_worker.facebook.store import ChannelStore, ReplyStatus, ReplyStore
from muse_worker.store import Status
from muse_worker.web.channels import ChannelApi

CONFIG = {
    "page_id": PAGE, "token": USER_TOKEN, "enabled": True, "model": "muse-spark-1.3",
    "disclosure": "Trả lời tự động.", "guide": "Mở cửa 8h đến 22h.",
}


class Shop:
    def __init__(self, bench, facebook):
        self.bench, self.facebook = bench, facebook
        bench.facebook_url = facebook.url
        bench.settings = dataclasses.replace(bench.settings, facebook_url=facebook.url)
        self.api = ChannelApi(bench.settings)
        self.replies = ReplyStore(bench.settings.data_dir)
        self.replier = None

    def setup(self, **changes) -> int:
        channel_id = self.api.save({**CONFIG, **changes})[0]["id"]
        store = ChannelStore(self.bench.settings.data_dir)
        with store._transaction() as db:  # nhận cả tin giả vừa tạo trong cùng giây
            db.execute("UPDATE channels SET messages_since=messages_since-60, comments_since=comments_since-60")
        self.replier = Replier(self.bench.store, self.bench.settings)
        return channel_id

    def round(self) -> None:
        """Đọc Facebook, để Muse soạn, rồi gửi."""
        self.replier._next_poll.clear()
        self.replier.tick()
        if self.bench.store.has_pending("van_ban"):
            self.bench.work("van_ban")
        self.replier.tick()
        self.replier.tick()

    @property
    def sent(self) -> list[str]:
        return [path for path in self.facebook.paths if path.endswith(("/messages", "/comments"))]


@pytest.fixture
def shop(bench):
    facebook = FakeFacebook()
    yield Shop(bench, facebook)
    facebook.server.shutdown()
    facebook.server.server_close()


# ---- cấu hình kênh


def test_token_is_checked_exchanged_and_never_shown(shop):
    shop.setup()
    assert shop.api.all()[0]["name"] == "Quán Thử"
    assert ChannelStore(shop.bench.settings.data_dir).all()[0].token == PAGE_TOKEN
    assert "token" not in shop.api.all()[0] and PAGE_TOKEN not in json.dumps(shop.api.all())
    assert PAGE_TOKEN not in repr(ChannelStore(shop.bench.settings.data_dir).all())


def test_edit_keeps_token(shop):
    channel_id = shop.setup()
    shop.api.save({**CONFIG, "id": channel_id, "token": "", "name": "Tên mới"})
    channel = ChannelStore(shop.bench.settings.data_dir).get(channel_id)
    assert (channel.name, channel.token) == ("Tên mới", PAGE_TOKEN)


@pytest.mark.parametrize(
    "changes",
    [{"token": "sai"}, {"token": ""}, {"page_id": "quan-thu"}, {"messages": "auto", "disclosure": ""}, {"model": "la"}],
)
def test_bad_config_is_refused(shop, changes):
    with pytest.raises(InvalidJob):
        shop.api.save({**CONFIG, **changes})
    assert shop.api.all() == []


# ---- đăng bài


@pytest.mark.parametrize(
    ("file", "paths"),
    [(None, ["feed"]), ("a.png", ["photos", "feed"]), ("a.mp4", ["videos", "videos", "videos"])],
)
@pytest.mark.parametrize("public", [True, False])
def test_post(shop, file, paths, public):
    channel = shop.setup()
    for name in ("a.png", "a.mp4"):
        (shop.bench.folder / name).write_bytes(b"12345")
    job = shop.bench.do("dang", {"channel": channel, "message": "Chào", "file": file, "public": public})
    assert (job.status, job.error, job.cost) == (Status.DONE, None, 0)
    assert shop.facebook.paths == [f"/{PAGE}/{path}" for path in paths]
    assert shop.facebook.field(-1, "published") == str(public).lower()


def test_post_defaults_to_hidden_and_is_never_sent_twice(shop):
    channel = shop.setup()
    shop.facebook.faults = ["drop"]
    job = shop.bench.do("dang", {"channel": channel, "message": "Chào"})
    assert job.status == Status.UNCERTAIN
    assert shop.facebook.field(0, "published") == "false"
    shop.bench.work("dang")
    assert len(shop.facebook.calls) == 1


# ---- trả lời


def test_auto_reply_once_with_disclosure(shop, meta):
    shop.setup(messages="auto")
    shop.facebook.say("7", "Mấy giờ mở cửa?")
    shop.round()
    assert json.loads(shop.facebook.calls[0][1])["message"]["text"] == "Trả lời tự động.\n\nok"
    prompt = json.loads(meta.calls[0][1])["input"]
    assert "Mở cửa 8h đến 22h." in prompt and "Khách: Mấy giờ mở cửa?" in prompt
    shop.round()
    assert len(shop.sent) == 1
    shop.facebook.say("7", "Cảm ơn")
    shop.round()
    assert json.loads(shop.facebook.calls[1][1])["message"]["text"] == "ok"  # cùng cuộc thì không báo lại


def test_approve_mode_waits_for_person(shop):
    shop.setup(messages="approve")
    shop.facebook.say("7", "Mấy giờ mở cửa?")
    shop.round()
    reply = shop.replies.recent()[0]
    assert (reply.status, reply.answer, shop.sent) == (ReplyStatus.REVIEW, "ok", [])
    shop.api.send(reply.id, {"text": "8h nhé"})
    shop.replier.tick()
    assert json.loads(shop.facebook.calls[0][1])["message"]["text"] == "8h nhé"
    with pytest.raises(InvalidJob):
        shop.api.send(reply.id, {"text": "lần hai"})


def test_comment_reply(shop):
    shop.setup(comments="auto")
    shop.facebook.comment("8", "Giá bao nhiêu?")
    shop.facebook.comment(PAGE, "Trang tự viết")
    shop.round()
    shop.round()
    assert shop.sent == ["/c1/comments"]


def test_muse_hands_over(shop, meta, monkeypatch):
    monkeypatch.setattr("muse_worker.facebook.replier.HAND_OVER", "ok")
    shop.setup(messages="auto")
    shop.facebook.say("7", "Trả tiền lại cho tôi")
    shop.round()
    assert shop.replies.recent()[0].status == ReplyStatus.NEEDS_PERSON and not shop.sent


def test_old_and_answered_messages_are_ignored(shop, meta):
    shop.setup(messages="auto")
    shop.facebook.say("7", "tin trước khi bật", minutes_ago=30)
    shop.facebook.say("8", "tin đã có người trả lời")
    shop.facebook.say("8", "đây ạ", by_page=True)
    shop.round()
    assert not shop.replies.recent() and not meta.calls


def test_person_answers_first(shop):
    shop.setup(messages="approve")
    shop.facebook.say("7", "Mấy giờ mở cửa?")
    shop.round()
    shop.facebook.say("7", "8h ạ", by_page=True)
    shop.round()
    assert shop.replies.recent()[0].status == ReplyStatus.SKIPPED


@pytest.mark.parametrize(
    ("fault", "status"),
    [("drop", ReplyStatus.UNCERTAIN), ((400, 80006), ReplyStatus.FAILED), ((400, 190), ReplyStatus.FAILED)],
)
def test_failed_send_is_not_repeated(shop, fault, status):
    shop.setup(messages="auto")
    shop.facebook.say("7", "Mấy giờ mở cửa?")
    shop.facebook.faults = [fault]
    shop.round()
    shop.round()
    assert shop.replies.recent()[0].status == status and len(shop.sent) == 1


def test_daily_limit(shop, meta):
    shop.setup(messages="auto", daily_replies=1)
    shop.facebook.say("7", "một")
    shop.facebook.say("8", "hai")
    shop.round()
    assert len(meta.calls) == 1 and len(shop.sent) == 1


def test_expired_reply_is_dropped(shop):
    shop.setup(messages="approve")
    shop.facebook.say("7", "Mấy giờ mở cửa?")
    shop.round()
    with shop.replies._transaction() as db:
        db.execute("UPDATE replies SET received_at=?", (time.time() - 25 * 3600,))
    with pytest.raises(InvalidJob):
        shop.api.send(1, {"text": "muộn"})
    shop.replier.tick()
    assert shop.replies.recent()[0].status == ReplyStatus.SKIPPED
