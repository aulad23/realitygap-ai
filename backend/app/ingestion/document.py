"""Plain data types shared by extractors and the chunker."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class TextBlock:
    text: str
    page_number: int | None = None
    section_title: str | None = None


@dataclass(frozen=True)
class ExtractedDocument:
    title: str | None
    publisher: str | None
    published_at: str | None  # ISO date (YYYY-MM-DD), only if explicit in the source
    blocks: list[TextBlock] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Chunk:
    chunk_index: int
    text: str
    page_number: int | None
    section_title: str | None
