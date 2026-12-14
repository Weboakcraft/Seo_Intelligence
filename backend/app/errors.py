class AppError(Exception):
    status_code = 400
    code = "error"

    def __init__(self, message: str, *, detail: dict | None = None):
        super().__init__(message)
        self.message = message
        self.detail = detail or {}


class NotConnected(AppError):
    """A data source is not configured or has not passed its connection test."""
    status_code = 409
    code = "not_connected"

    def __init__(self, provider: str, message: str | None = None):
        super().__init__(message or f"{provider} is not connected. Add credentials in Settings → Connections and run the connection test.",
                         detail={"provider": provider})
        self.provider = provider


class ProviderError(AppError):
    status_code = 502
    code = "provider_error"

    def __init__(self, provider: str, message: str, *, status: int | None = None, transient: bool = False):
        super().__init__(f"{provider}: {message}", detail={"provider": provider, "status": status})
        self.provider = provider
        self.status = status
        self.transient = transient


class Conflict(AppError):
    status_code = 409
    code = "conflict"


class NotFound(AppError):
    status_code = 404
    code = "not_found"


class Forbidden(AppError):
    status_code = 403
    code = "forbidden"


class BadInput(AppError):
    status_code = 422
    code = "invalid_input"
