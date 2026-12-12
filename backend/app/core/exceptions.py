from __future__ import annotations

from typing import NoReturn

from fastapi import HTTPException, status


class PaperPilotError(Exception):
    """Base application exception."""

    def __init__(self, message: str, status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class ExternalProviderError(PaperPilotError):
    """Raised when an external research or LLM provider fails."""

    def __init__(
        self,
        provider: str,
        message: str,
        status_code: int = status.HTTP_502_BAD_GATEWAY,
        *,
        error_type: str = "provider_error",
        retry_after_seconds: float | None = None,
        is_daily_quota: bool = False,
    ) -> None:
        super().__init__(f"[{provider}] {message}", status_code=status_code)
        self.provider = provider
        self.error_type = error_type
        self.retry_after_seconds = retry_after_seconds
        self.is_daily_quota = is_daily_quota


class RateLimitExceededError(PaperPilotError):
    """Raised when a rate limit is exceeded."""

    def __init__(self, message: str = "Rate limit exceeded. Please retry shortly.") -> None:
        super().__init__(message, status_code=status.HTTP_429_TOO_MANY_REQUESTS)


class DocumentValidationError(PaperPilotError):
    """Raised when an uploaded or downloaded PDF fails safety/format validation."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=status.HTTP_400_BAD_REQUEST)


class ResourceNotFoundError(PaperPilotError):
    """Raised when a requested resource does not exist."""

    def __init__(self, resource: str, resource_id: str) -> None:
        super().__init__(f"{resource} '{resource_id}' not found.", status_code=status.HTTP_404_NOT_FOUND)


def raise_http_from_app_error(exc: PaperPilotError) -> NoReturn:
    raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
