"""Các tình huống dễ mất tiền: không bao giờ được trả hai lần cho một việc."""
import sqlite3

import pytest
from conftest import DROP, DROP_UNSEEN, KEY

from muse_worker.store import Status

BODY = {"prompt": "p"}


def test_dropped_video_is_found_again(bench, meta):
    meta.faults = [DROP]
    assert bench.do("video", BODY).status == Status.DONE
    assert meta.paths == ["/videos"]


def test_dropped_video_not_found_becomes_uncertain(bench, meta, monkeypatch):
    monkeypatch.setattr("muse_worker.jobs.video.RECONCILE_ATTEMPTS", 1)
    meta.faults = [DROP_UNSEEN]
    job = bench.do("video", BODY)
    assert job.status == Status.UNCERTAIN
    assert job.cost == pytest.approx(0.64)  # vẫn tính vào trần, vì có thể đã mất tiền
    bench.work("video")
    assert meta.paths == ["/videos"]


@pytest.mark.parametrize("fault", [DROP, 500])
def test_other_types_become_uncertain(bench, meta, fault):
    meta.faults = [fault]
    assert bench.do("anh", BODY).status == Status.UNCERTAIN
    bench.work("anh")
    assert len(meta.calls) == 1


def test_overloaded_is_retried(bench, meta):
    meta.faults = [429, 503]
    assert bench.do("anh", BODY).status == Status.DONE
    assert len(meta.calls) == 3


def test_rejected_is_not_retried_and_key_is_hidden(bench, meta):
    meta.faults = [400]
    job = bench.do("anh", BODY)
    assert (job.status, job.cost) == (Status.FAILED, 0)
    assert KEY not in job.error
    assert len(meta.calls) == 1


def test_unreachable_meta_is_retried(bench, meta):
    meta.server.shutdown()
    meta.server.server_close()
    job_id = bench.add("anh", BODY)
    from muse_worker.jobs import JOB_TYPES
    from muse_worker.worker import Worker

    worker = Worker(JOB_TYPES["anh"], bench.store, bench.settings)
    worker._step(bench.store.claim("anh", "w", False, 4))
    job = bench.store.get(job_id)
    assert (job.status, job.cost, job.attempts) == (Status.QUEUED, 0, 1)


def test_daily_limit(bench, meta):
    bench.add("video", BODY)
    bench.work("video", daily_limit=0.5)
    assert bench.store.recent()[0].status == Status.QUEUED
    assert not meta.calls


@pytest.mark.parametrize(("job_type", "expected"), [("anh", Status.UNCERTAIN), ("video", Status.RECONCILING)])
def test_worker_died_while_sending(bench, meta, job_type, expected):
    job_id = bench.add(job_type, BODY)
    can_reconcile = job_type == "video"
    assert bench.store.claim(job_type, "chết", can_reconcile, 4).status == Status.SENDING
    assert bench.store.claim(job_type, "khác", can_reconcile, 4) is None  # còn khóa thì không ai được đụng
    db = sqlite3.connect(bench.settings.data_dir / "jobs.db")
    db.execute("UPDATE jobs SET lease_until=0")
    db.commit()
    db.close()
    bench.store.claim(job_type, "khác", can_reconcile, 4)
    assert bench.store.get(job_id).status == expected
    assert not meta.calls


def test_only_one_worker_per_type(bench):
    assert bench.store.register("anh", "một")
    assert not bench.store.register("anh", "hai")
