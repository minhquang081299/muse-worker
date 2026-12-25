"""Các lệnh cho người dùng."""
import argparse
import json
import signal
import sys
from pathlib import Path

from . import background
from .config import Settings
from .errors import ConfigError, InvalidJob
from .jobs import JOB_TYPES
from .services import SERVICES, create
from .store import STATUS_LABELS, JobStore, Status
from .web.api import WebApi
from .web.server import create_server


class App:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.store = JobStore(settings.data_dir, settings.daily_limit)
        self.log_dir = settings.data_dir / "log"

    def add(self, args) -> None:
        path = Path(args.file)
        try:
            content = json.loads(path.read_text(encoding="utf-8-sig"))
            body, estimate = JOB_TYPES[args.type].prepare(content, path.parent)
        except (InvalidJob, OSError, ValueError) as error:
            sys.exit(f"KHÔNG NHẬN: {error}")
        if args.dry_run:
            print(f"hợp lệ, tối đa khoảng {estimate:.4f} USD; chưa xếp hàng")
            return
        job_id = self.store.add(args.type, body, estimate)
        note = "" if self.store.is_alive(args.type) else f"; worker {args.type} đang TẮT"
        print(f"đã xếp việc #{job_id}, tối đa khoảng {estimate:.4f} USD{note}")

    def run(self, args) -> None:
        self.settings.require_key()
        if not create(args.type, self.store, self.settings).run(args.until_empty):
            sys.exit(f"worker {args.type} đang chạy")

    def start(self, args) -> None:
        self.settings.require_key()
        names = args.types or list(SERVICES)
        running = {name for name in names if self.store.is_alive(name)}
        background.start(self.store, names, self.log_dir)
        for name in names:
            if name in running:
                print(name, "đang chạy sẵn")
            elif self.store.is_alive(name):
                print(name, "đã bật")
            else:
                print(name, f"KHÔNG BẬT ĐƯỢC, xem {self.log_dir / name}.log")

    def stop(self, args) -> None:
        names = args.types or list(SERVICES)
        background.stop(self.store, names)
        for name in names:
            print(name, "đang làm nốt việc rồi tắt" if self.store.is_alive(name) else "đã tắt")

    def show(self, args) -> None:
        if args.id is not None:
            self._show_job(args.id)
            return
        states = (f"{name} {'BẬT' if self.store.is_alive(name) else 'tắt'}" for name in SERVICES)
        print("worker:", ", ".join(states))
        print(f"hôm nay: {self.store.spent_today():.3f} / {self.settings.daily_limit:g} USD (ước tính)")
        for job in self.store.recent():
            detail = (job.error or ", ".join(job.files))[:160]
            price = job.cost if job.sent_at else job.estimate
            print(f"#{job.id} {job.type:8} {STATUS_LABELS[job.status]:9} {price:.4f} USD  {detail}")

    def _show_job(self, job_id: int) -> None:
        job = self.store.get(job_id)
        if job is None:
            sys.exit("không có việc này")
        for name, value in vars(job).items():
            if value not in (None, "", []):
                print(f"{name}: {value}")

    def retry(self, args) -> None:
        self._report(self.store.retry(args.id, sure=args.sure))

    def cancel(self, args) -> None:
        self._report(self.store.cancel(args.id))

    @staticmethod
    def _report(result: tuple[Status | None, bool]) -> None:
        old, changed = result
        if old is None:
            sys.exit("không có việc này")
        if not changed:
            hint = " (có thể đã trả tiền; chắc chắn thì thêm --chac)" if old == Status.UNCERTAIN else ""
            sys.exit(f"việc đang ở trạng thái '{STATUS_LABELS[old]}', không làm được{hint}")
        print("xong")

    def web(self, args) -> None:
        server = create_server(WebApi(self.settings, self.store), args.host, args.port)
        signal.signal(signal.SIGTERM, lambda *_: sys.exit())  # docker stop
        print(f"giao diện: http://127.0.0.1:{args.port}  (Ctrl+C để tắt)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


def build_parser() -> argparse.ArgumentParser:
    types = ", ".join(f"{job_type.name} ({job_type.description})" for job_type in JOB_TYPES.values())
    types += "; tra_loi (trả lời khách trên Facebook, chỉ dùng với bat, tat, chay)"
    parser = argparse.ArgumentParser(prog="muse", description="Worker cho các API Muse của Meta. Loại: " + types)
    commands = parser.add_subparsers(required=True, metavar="lệnh")

    def command(name: str, handler, help_text: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help_text)
        sub.set_defaults(handler=handler)
        return sub

    add = command("them", App.add, "xếp một việc vào hàng")
    add.add_argument("type", choices=JOB_TYPES, metavar="loại")
    add.add_argument("file", metavar="viec.json")
    add.add_argument("--xem", dest="dry_run", action="store_true", help="chỉ kiểm tra và báo giá")

    for name, handler, text in (("bat", App.start, "bật worker chạy ngầm"), ("tat", App.stop, "tắt worker")):
        command(name, handler, text).add_argument("types", nargs="*", metavar="loại", help="bỏ trống = tất cả")

    run = command("chay", App.run, "chạy một worker ngay tại đây")
    run.add_argument("type", choices=SERVICES, metavar="loại")
    run.add_argument("--het", dest="until_empty", action="store_true", help="hết việc thì thoát")

    command("xem", App.show, "xem worker, tiền và các việc").add_argument("id", nargs="?", type=int, metavar="mã")
    retry = command("lai", App.retry, "gửi lại việc hỏng")
    retry.add_argument("id", type=int, metavar="mã")
    retry.add_argument(
        "--chac", dest="sure", action="store_true", help="gửi lại cả việc nghi vấn (có thể trả tiền lần hai)"
    )
    command("huy", App.cancel, "bỏ việc chưa gửi").add_argument("id", type=int, metavar="mã")
    web = command("web", App.web, "mở giao diện trên trình duyệt")
    web.add_argument("--port", type=int, default=8787, metavar="cổng")
    web.add_argument("--host", default="127.0.0.1", help=argparse.SUPPRESS)  # chỉ dùng bên trong Docker
    return parser


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args()
    if unknown := set(getattr(args, "types", [])) - set(SERVICES):
        parser.error(f"không có loại {', '.join(sorted(unknown))}")
    try:
        args.handler(App(Settings.load()), args)
    except ConfigError as error:
        sys.exit(f"DỪNG: {error}")
