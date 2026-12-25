"""Các loại lỗi. Worker dựa vào loại lỗi để quyết định có được gửi lại hay không."""


class ConfigError(Exception):
    """Thiếu khóa hoặc cấu hình sai."""


class InvalidJob(Exception):
    """Nội dung việc sai, bị từ chối trước khi xếp hàng."""


class ApiError(Exception):
    """Lỗi khi gọi Meta."""


class Rejected(ApiError):
    """Meta từ chối: gửi lại y nguyên cũng vô ích."""


class Retryable(ApiError):
    """Chắc chắn Meta chưa nhận việc: gửi lại an toàn."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class Uncertain(ApiError):
    """Có thể Meta đã nhận và tính tiền: không được tự gửi lại."""
