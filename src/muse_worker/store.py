"""Hàng đợi việc trong SQLite. Mọi chuyển trạng thái đều nằm trong một giao dịch, nhiều worker dùng chung được."""
import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

LEASE = 120  # giây; worker im lâu hơn thế thì coi như đã chết
ALIVE = 30  # giây; nhịp tim cũ hơn thế thì worker không còn chạy
LIMIT_RECHECK = 600  # giây; việc vượt trần tiền chờ bao lâu rồi xét lại
WAITING_LIMIT = "chờ: vượt trần"


class Status(StrEnum):
    QUEUED = "queued"  # chưa gửi, chưa tốn tiền
    SENDING = "sending"  # đang gửi
    RUNNING = "running"  # Meta đã nhận, đang làm
    RECONCILING = "reconciling"  # mất dấu lúc gửi, đang dò trên Meta
    DONE = "done"
    FAILED = "failed"
    UNCERTAIN = "uncertain"  # có thể đã trả tiền; chỉ người dùng mới được gửi lại
    CANCELLED = "cancelled"


STATUS_LABELS = {
    Status.QUEUED: "chờ",
    Status.SENDING: "đang gửi",
    Status.RUNNING: "đang làm",
    Status.RECONCILING: "đang dò",
    Status.DONE: "xong",
    Status.FAILED: "hỏng",
    Status.UNCERTAIN: "nghi vấn",
    Status.CANCELLED: "đã hủy",
}
ACTIVE = (Status.QUEUED, Status.SENDING, Status.RUNNING, Status.RECONCILING)

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(
    id INTEGER PRIMARY KEY,
    type TEXT NOT NULL,
    status TEXT NOT NULL,
    body TEXT NOT NULL,
    estimate REAL NOT NULL,             -- USD, giá tối đa lúc xếp hàng
    cost REAL NOT NULL DEFAULT 0,       -- USD, tính vào trần ngày
    remote_id TEXT,
    files TEXT,
    error TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    sent_at REAL,
    finished_at REAL,
    not_before REAL NOT NULL DEFAULT 0,
    lease_until REAL NOT NULL DEFAULT 0,
    worker TEXT
);
CREATE INDEX IF NOT EXISTS jobs_by_type ON jobs(type, status, not_before);
CREATE TABLE IF NOT EXISTS workers(
    type TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    heartbeat REAL NOT NULL,
    stop INTEGER NOT NULL DEFAULT 0
);
"""


@dataclass(frozen=True)
class Job:
    id: int
    type: str
    status: Status
    body: dict
    estimate: float
    cost: float
    remote_id: str | None
    files: list[str]
    error: str | None
    attempts: int
    created_at: float
    sent_at: float | None
    finished_at: float | None
    not_before: float
    lease_until: float
    worker: str | None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Job":
        values = dict(row)
        values.update(
            status=Status(row["status"]), body=json.loads(row["body"]), files=json.loads(row["files"] or "[]")
        )
        return cls(**values)


class JobStore:
    def __init__(self, data_dir: Path, daily_limit: float):
        data_dir.mkdir(parents=True, exist_ok=True)
        self._path = data_dir / "jobs.db"
        self._daily_limit = daily_limit
        connection = sqlite3.connect(self._path, timeout=30)
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(SCHEMA)
        finally:
            connection.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self._path, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.execute("COMMIT")
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    # ---- việc

    def add(self, job_type: str, body: dict, estimate: float) -> int:
        with self._transaction() as db:
            return db.execute(
                "INSERT INTO jobs(type, status, body, estimate, created_at) VALUES(?,?,?,?,?)",
                (job_type, Status.QUEUED, json.dumps(body, ensure_ascii=False), estimate, time.time()),
            ).lastrowid

    def get(self, job_id: int) -> Job | None:
        with self._transaction() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            return Job.from_row(row) if row else None

    def recent(self, limit: int = 30) -> list[Job]:
        with self._transaction() as db:
            rows = db.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [Job.from_row(row) for row in reversed(rows)]

    def has_pending(self, job_type: str) -> bool:
        """Còn việc worker làm được ngay không; việc đang chờ vì vượt trần thì không tính."""
        marks = ",".join("?" * len(ACTIVE))
        with self._transaction() as db:
            query = f"SELECT 1 FROM jobs WHERE type=? AND status IN({marks}) AND COALESCE(error,'') NOT LIKE ? LIMIT 1"
            return db.execute(query, (job_type, *ACTIVE, WAITING_LIMIT + "%")).fetchone() is not None

    def known_remote_ids(self) -> set[str]:
        with self._transaction() as db:
            return {row[0] for row in db.execute("SELECT remote_id FROM jobs WHERE remote_id IS NOT NULL")}

    def spent_today(self) -> float:
        with self._transaction() as db:
            return self._spent_today(db)

    @staticmethod
    def _spent_today(db: sqlite3.Connection) -> float:
        now = time.localtime()
        midnight = time.mktime((now.tm_year, now.tm_mon, now.tm_mday, 0, 0, 0, 0, 0, -1))
        return db.execute("SELECT COALESCE(SUM(cost), 0) FROM jobs WHERE sent_at>=?", (midnight,)).fetchone()[0]

    def claim(self, job_type: str, worker: str, can_reconcile: bool, max_running: int) -> Job | None:
        """Lấy một việc và khóa cho riêng worker này. Theo dõi việc đang chạy trước, gửi việc mới sau."""
        now = time.time()
        with self._transaction() as db:
            self._recover_lost(db, job_type, can_reconcile, now)
            row = db.execute(
                "SELECT * FROM jobs WHERE type=? AND status IN(?,?) AND not_before<=? AND lease_until<? "
                "ORDER BY not_before LIMIT 1",
                (job_type, Status.RUNNING, Status.RECONCILING, now, now),
            ).fetchone() or self._next_to_send(db, job_type, max_running, now)
            if row is None:
                return None
            db.execute("UPDATE jobs SET lease_until=?, worker=? WHERE id=?", (now + LEASE, worker, row["id"]))
            return Job.from_row(db.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone())

    @staticmethod
    def _recover_lost(db: sqlite3.Connection, job_type: str, can_reconcile: bool, now: float) -> None:
        """Worker chết giữa lúc gửi: không biết Meta đã nhận chưa nên không được gửi lại."""
        db.execute(
            "UPDATE jobs SET status=?, error='worker dừng giữa lúc gửi', attempts=0, worker=NULL "
            "WHERE type=? AND status=? AND lease_until<?",
            (Status.RECONCILING if can_reconcile else Status.UNCERTAIN, job_type, Status.SENDING, now),
        )

    def _next_to_send(self, db: sqlite3.Connection, job_type: str, max_running: int, now: float):
        in_flight = db.execute(
            "SELECT COUNT(*) FROM jobs WHERE type=? AND status IN(?,?,?)",
            (job_type, Status.SENDING, Status.RUNNING, Status.RECONCILING),
        ).fetchone()[0]
        if in_flight >= max_running:
            return None
        row = db.execute(
            "SELECT * FROM jobs WHERE type=? AND status=? AND not_before<=? ORDER BY id LIMIT 1",
            (job_type, Status.QUEUED, now),
        ).fetchone()
        if row is None:
            return None
        if self._spent_today(db) + row["estimate"] > self._daily_limit:
            db.execute(
                "UPDATE jobs SET not_before=?, error=? WHERE id=?",
                (now + LIMIT_RECHECK, f"{WAITING_LIMIT} {self._daily_limit:g} USD/ngày", row["id"]),
            )
            return None
        # ghi giá trước khi gửi, để các worker khác thấy ngay trong trần ngày
        db.execute(
            "UPDATE jobs SET status=?, sent_at=?, cost=estimate, error=NULL WHERE id=?",
            (Status.SENDING, now, row["id"]),
        )
        return row

    def release(self, job_id: int, **changes) -> None:
        """Ghi kết quả một bước và nhả khóa."""
        if "files" in changes:
            changes["files"] = json.dumps(changes["files"], ensure_ascii=False)
        changes.update(lease_until=0, worker=None)
        assignments = ", ".join(f"{column}=?" for column in changes)
        with self._transaction() as db:
            db.execute(f"UPDATE jobs SET {assignments} WHERE id=?", (*changes.values(), job_id))

    def retry(self, job_id: int, sure: bool = False) -> tuple[Status | None, bool]:
        """Xếp lại việc hỏng. Việc nghi vấn có thể đã trả tiền nên cần `sure`."""
        allowed = (Status.FAILED, Status.CANCELLED) + ((Status.UNCERTAIN,) if sure else ())
        return self._change_status(job_id, allowed, Status.QUEUED)

    def cancel(self, job_id: int) -> tuple[Status | None, bool]:
        return self._change_status(job_id, (Status.QUEUED,), Status.CANCELLED)

    def _change_status(self, job_id: int, allowed: tuple[Status, ...], new: Status) -> tuple[Status | None, bool]:
        """Trả về (trạng thái cũ hoặc None nếu không có việc này, có đổi được không)."""
        with self._transaction() as db:
            row = db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                return None, False
            old = Status(row["status"])
            if old in allowed:
                db.execute(
                    "UPDATE jobs SET status=?, attempts=0, not_before=0, error=NULL, remote_id=NULL WHERE id=?",
                    (new, job_id),
                )
            return old, old in allowed

    # ---- worker

    def register(self, job_type: str, name: str) -> bool:
        """Mỗi loại chỉ một worker. False nếu đã có worker khác đang sống."""
        with self._transaction() as db:
            if self._is_alive(db, job_type):
                return False
            db.execute("REPLACE INTO workers(type, name, heartbeat) VALUES(?,?,?)", (job_type, name, time.time()))
            return True

    def unregister(self, job_type: str, name: str) -> None:
        with self._transaction() as db:
            db.execute("DELETE FROM workers WHERE type=? AND name=?", (job_type, name))

    def beat(self, job_type: str, name: str) -> None:
        """Nhịp tim: báo worker còn sống và gia hạn khóa của việc đang làm."""
        now = time.time()
        with self._transaction() as db:
            db.execute("UPDATE workers SET heartbeat=? WHERE type=? AND name=?", (now, job_type, name))
            db.execute("UPDATE jobs SET lease_until=? WHERE worker=?", (now + LEASE, name))

    def is_alive(self, job_type: str) -> bool:
        with self._transaction() as db:
            return self._is_alive(db, job_type)

    @staticmethod
    def _is_alive(db: sqlite3.Connection, job_type: str) -> bool:
        row = db.execute("SELECT heartbeat FROM workers WHERE type=?", (job_type,)).fetchone()
        return row is not None and row["heartbeat"] > time.time() - ALIVE

    def request_stop(self, job_type: str) -> None:
        with self._transaction() as db:
            db.execute("UPDATE workers SET stop=1 WHERE type=?", (job_type,))

    def stop_requested(self, job_type: str, name: str) -> bool:
        with self._transaction() as db:
            row = db.execute("SELECT stop FROM workers WHERE type=? AND name=?", (job_type, name)).fetchone()
            return row is None or bool(row["stop"])
