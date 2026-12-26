"""Typed exceptions for external academic API integrations."""

from __future__ import annotations

from typing import Optional


class DataSourceError(Exception):
    """Base exception for data source failures."""

    def __init__(self, message: str, http_status: Optional[int] = None):
        super().__init__(message)
        self.http_status = http_status


class OpenAlexAuthError(DataSourceError):
    """Raised on HTTP 401/403 (missing or invalid API key)."""


class OpenAlexRateLimitError(DataSourceError):
    """Raised on HTTP 429 (daily credit budget or burst rate limit exceeded)."""

    def __init__(
        self,
        message: str,
        http_status: int = 429,
        reset_seconds: Optional[int] = None,
    ):
        super().__init__(message, http_status=http_status)
        self.reset_seconds = reset_seconds


class OpenAlexNetworkError(DataSourceError):
    """Raised on connection errors or timeouts."""


class OpenAlexAPIError(DataSourceError):
    """Raised on unexpected HTTP 4xx/5xx API errors."""
