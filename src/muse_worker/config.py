"""Cấu hình lấy từ biến môi trường, thiếu thì lấy từ file .env ở thư mục đang đứng."""
import os
from dataclasses import dataclass
from pathlib import Path

from .errors import ConfigError

DEFAULT_URL = "https://api.meta.ai/v1"
DEFAULT_FACEBOOK_URL = "https://graph.facebook.com/v27.0"
DEFAULT_DAILY_LIMIT = 3.0


def _read_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        name, separator, value = line.strip().partition("=")
        if separator and not name.startswith("#"):
            values[name.strip()] = value.strip().strip("\"'")
    return values


def _read_windows_user_env(name: str) -> str:
    """Biến vừa đặt trong Windows chưa có trong các cửa sổ đang mở, nên đọc thẳng registry."""
    if os.name != "nt":
        return ""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return ""


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str
    daily_limit: float
    data_dir: Path
    result_dir: Path
    facebook_url: str = DEFAULT_FACEBOOK_URL
    external_workers: bool = False  # Docker bật tắt worker, không phải chương trình này

    @classmethod
    def load(cls, env_file: Path = Path(".env")) -> "Settings":
        from_file = _read_env_file(env_file)

        def get(name: str) -> str:
            return os.environ.get(name) or from_file.get(name, "")

        data_dir = Path(get("MUSE_KHO") or "du_lieu").resolve()
        try:
            daily_limit = float(get("MUSE_TRAN_NGAY") or DEFAULT_DAILY_LIMIT)
        except ValueError as error:
            raise ConfigError("MUSE_TRAN_NGAY phải là một số") from error
        return cls(
            api_key=(get("MODEL_API_KEY") or _read_windows_user_env("MODEL_API_KEY")).strip(),
            base_url=(get("MUSE_URL") or DEFAULT_URL).rstrip("/"),
            facebook_url=(get("MUSE_FACEBOOK_URL") or DEFAULT_FACEBOOK_URL).rstrip("/"),
            daily_limit=daily_limit,
            data_dir=data_dir,
            result_dir=Path(get("MUSE_KET_QUA") or data_dir / "ket_qua").resolve(),
            external_workers=get("MUSE_WORKER_NGOAI") == "1",
        )

    def require_key(self) -> None:
        if not self.api_key:
            raise ConfigError("chưa có MODEL_API_KEY, chép .env.example thành .env rồi điền khóa")
