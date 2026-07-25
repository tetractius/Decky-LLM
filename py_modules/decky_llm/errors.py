"""Error types shared by the backend.

Every error surfaced to the frontend carries a short, user-readable `message`.
The frontend renders `message` verbatim, so it must never contain an API key or
any other secret.
"""

from __future__ import annotations


class DeckyLLMError(Exception):
    """Base class for every error this plugin raises on purpose."""

    #: Short, stable machine code the frontend may branch on.
    code = "error"

    def __init__(self, message: str, *, detail: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "detail": self.detail}


class ConfigError(DeckyLLMError):
    """The plugin is not configured well enough to do what was asked."""

    code = "config"


class CaptureError(DeckyLLMError):
    """Taking a screenshot failed."""

    code = "capture"


class ProviderError(DeckyLLMError):
    """The upstream provider rejected the request or could not be reached."""

    code = "provider"

    def __init__(
        self,
        message: str,
        *,
        detail: str | None = None,
        status: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message, detail=detail)
        self.status = status
        self.retryable = retryable

    def to_dict(self) -> dict:
        data = super().to_dict()
        data["status"] = self.status
        data["retryable"] = self.retryable
        return data


class RefusalError(ProviderError):
    """The model declined to answer (Anthropic `stop_reason: "refusal"`)."""

    code = "refusal"
