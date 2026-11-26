"""Chunking: pack/split extracted blocks into evidence-sized chunks.

Rules: a chunk never crosses a page boundary or a section boundary; consecutive small blocks
of the same (page, section) are packed together (joined with a newline) up to ``max_chars``;
blocks longer than ``max_chars`` are split on sentence boundaries (then whitespace, then a hard
cut as a last resort). ``chunk_index`` is sequential from 0.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable

from .document import Chunk, ExtractedDocument

_WS = re.compile(r"\s+")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _normalize(text: str) -> str:
    return _WS.sub(" ", text).strip()


def _normalize_block(text: str) -> str:
    """Collapse whitespace within each line but keep line breaks (headings, spec lines)."""
    lines = (_WS.sub(" ", ln).strip() for ln in text.splitlines())
    return "\n".join(ln for ln in lines if ln)


def content_hash(doc_or_text: ExtractedDocument | str | Iterable[Chunk]) -> str:
    """SHA-256 hex of the whitespace-normalized full text."""
    if isinstance(doc_or_text, str):
        text = doc_or_text
    elif isinstance(doc_or_text, ExtractedDocument):
        text = " ".join(b.text for b in doc_or_text.blocks)
    else:
        text = " ".join(c.text for c in doc_or_text)
    return hashlib.sha256(_normalize(text).encode("utf-8")).hexdigest()


def _split_long(text: str, max_chars: int) -> list[str]:
    pieces: list[str] = []
    current = ""
    for sentence in _SENTENCE_END.split(text):
        units = [sentence]
        if len(sentence) > max_chars:
            units = _split_words(sentence, max_chars)
        for unit in units:
            if not current:
                current = unit
            elif len(current) + 1 + len(unit) <= max_chars:
                current = f"{current} {unit}"
            else:
                pieces.append(current)
                current = unit
    if current:
        pieces.append(current)
    return pieces


def _split_words(text: str, max_chars: int) -> list[str]:
    out: list[str] = []
    current = ""
    for word in text.split(" "):
        while len(word) > max_chars:  # hard cut for unbroken strings
            if current:
                out.append(current)
                current = ""
            out.append(word[:max_chars])
            word = word[max_chars:]
        if not current:
            current = word
        elif len(current) + 1 + len(word) <= max_chars:
            current = f"{current} {word}"
        else:
            out.append(current)
            current = word
    if current:
        out.append(current)
    return out


def chunk_document(doc: ExtractedDocument, *, max_chars: int = 1500) -> list[Chunk]:
    if max_chars < 1:
        raise ValueError("max_chars must be >= 1")
    chunks: list[Chunk] = []
    buffer: list[str] = []
    key: tuple[int | None, str | None] | None = None

    def emit(text: str, k: tuple[int | None, str | None]) -> None:
        chunks.append(Chunk(chunk_index=len(chunks), text=text, page_number=k[0], section_title=k[1]))

    def flush() -> None:
        nonlocal buffer
        if buffer and key is not None:
            emit("\n".join(buffer), key)
        buffer = []

    for block in doc.blocks:
        text = _normalize_block(block.text)
        if not text:
            continue
        block_key = (block.page_number, block.section_title)
        if block_key != key:
            flush()
            key = block_key
        if len(text) > max_chars:
            flush()
            for piece in _split_long(text, max_chars):
                emit(piece, block_key)
            continue
        if buffer and sum(len(b) for b in buffer) + len(buffer) + len(text) > max_chars:
            flush()
        buffer.append(text)
    flush()
    return chunks
