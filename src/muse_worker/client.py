"""Gọi HTTP tới Meta. Nơi duy nhất biết khóa API và đổi lỗi mạng thành các lỗi trong errors.py."""
import mimetypes
from pathlib import Path

import requests
from urllib3.exceptions import NewConnectionError

from .errors import Rejected, Retryable, Uncertain

CONNECT_TIMEOUT = 20
OVERLOADED = (429, 503)
UPLOAD_LIFETIME = 86_400  # file tải lên tự xóa trên Meta sau 1 ngày


class MuseClient:
    def __init__(self, base_url: str, api_key: str):
        self._base_url = base_url
        self._api_key = api_key

    def get(self, path: str, timeout: float = 60, **kwargs) -> requests.Response:
        return self._request("GET", path, timeout, Retryable, **kwargs)

    def create(self, path: str, timeout: float = 300, **kwargs) -> requests.Response:
        """POST có tính tiền: lỗi mập mờ thành Uncertain, không bao giờ thành Retryable."""
        return self._request("POST", path, timeout, Uncertain, **kwargs)

    def upload(self, path: Path) -> str:
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        fields = {
            "purpose": "user_data",
            "expires_after[anchor]": "created_at",
            "expires_after[seconds]": str(UPLOAD_LIFETIME),
        }
        with path.open("rb") as handle:
            response = self._request(
                "POST", "/files", 300, Retryable, data=fields, files={"file": (path.name, handle, content_type)}
            )
        return response.json()["id"]

    def _request(self, method: str, path: str, timeout: float, ambiguous: type, **kwargs) -> requests.Response:
        """`ambiguous`: loại lỗi dùng khi không biết Meta đã xử lý yêu cầu hay chưa."""
        headers = {"Authorization": f"Bearer {self._api_key}"}
        try:
            response = requests.request(
                method, self._base_url + path, headers=headers, timeout=(CONNECT_TIMEOUT, timeout), **kwargs
            )
        except requests.ConnectTimeout as error:
            raise Retryable("không nối được tới Meta") from error
        except requests.ConnectionError as error:
            if isinstance(getattr(error.args[0] if error.args else None, "reason", None), NewConnectionError):
                raise Retryable("không nối được tới Meta") from error
            raise ambiguous(f"mất mạng: {type(error).__name__}") from error
        except requests.RequestException as error:
            raise ambiguous(f"mất mạng: {type(error).__name__}") from error

        if response.ok:
            return response
        message = f"Meta trả {response.status_code}: {response.text[:500]}".replace(self._api_key, "***")
        if response.status_code in OVERLOADED:
            retry_after = response.headers.get("Retry-After", "")
            raise Retryable(message, float(retry_after) if retry_after.isdigit() else None)
        if response.status_code >= 500:
            raise ambiguous(message)
        raise Rejected(message)
