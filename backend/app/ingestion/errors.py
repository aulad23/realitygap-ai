"""Typed errors for the ingestion layer. Every failure carries a stable ``code``."""

from __future__ import annotations


class IngestionError(Exception):
    """Base error. ``code`` is machine readable, ``message`` is human readable."""

    code: str
    message: str

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code, message)
        self.code = code
        self.message = message

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"


class UnsafeURLError(IngestionError):
    """URL failed SSRF validation (code usually ``unsafe_url``)."""


class FetchError(IngestionError):
    """Network / HTTP level failure while fetching a source."""

    def __init__(self, code: str, message: str, *, http_status: int | None = None) -> None:
        super().__init__(code, message)
        self.http_status = http_status


class ExtractionError(IngestionError):
    """Document could not be parsed or yielded no usable text."""
