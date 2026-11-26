"""Source intake: safe URL validation, fetching, extraction and chunking (pure, no DB)."""

from .chunker import chunk_document, content_hash
from .document import Chunk, ExtractedDocument, TextBlock
from .errors import ExtractionError, FetchError, IngestionError, UnsafeURLError
from .fetcher import (
    ALLOWED_CONTENT_TYPES,
    USER_AGENT,
    FetchLimits,
    FetchResult,
    fetch_url,
    is_allowed_by_robots,
)
from .html_extractor import extract_html
from .pdf_extractor import extract_pdf, validate_pdf_bytes
from .url_validator import ValidatedURL, validate_url

__all__ = [
    "ALLOWED_CONTENT_TYPES",
    "USER_AGENT",
    "Chunk",
    "ExtractedDocument",
    "ExtractionError",
    "FetchError",
    "FetchLimits",
    "FetchResult",
    "IngestionError",
    "TextBlock",
    "UnsafeURLError",
    "ValidatedURL",
    "chunk_document",
    "content_hash",
    "extract_html",
    "extract_pdf",
    "fetch_url",
    "is_allowed_by_robots",
    "validate_pdf_bytes",
    "validate_url",
]
