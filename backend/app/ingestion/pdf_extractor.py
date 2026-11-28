"""PDF -> per-page text blocks.

Text extraction uses ``pypdfium2`` (Apache-2.0 / BSD-3-Clause bindings to Google's PDFium), which is
permissive and safe for hosted / SaaS deployment. All library usage is confined to the small
``_read_pdf`` backend function below so the PDF engine stays swappable.

The PDF ``CreationDate`` is file-creation metadata, not a publication date, so it is never used as
``published_at``; it only produces an informational warning.

OCR is out of scope for the MVP: scanned / image-only PDFs raise ``ExtractionError('no_text')``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from .document import ExtractedDocument, TextBlock
from .errors import ExtractionError

MAX_PAGES = 500
_PDF_SIGNATURE = b"%PDF-"
_WS = re.compile(r"\s+")
_PDF_DATE = re.compile(r"^D:(\d{4})(\d{2})?(\d{2})?")


@dataclass(frozen=True)
class _RawPdf:
    """Backend-neutral result of reading a PDF."""

    title: str | None
    creation_date: str | None  # raw PDF date string
    pages: list[list[str]]  # page -> text blocks
    total_pages: int


def validate_pdf_bytes(data: bytes, *, max_bytes: int = 20_000_000) -> None:
    """Cheap pre-checks: size limit and ``%PDF-`` signature within the first 1024 bytes."""
    if len(data) > max_bytes:
        raise ExtractionError("too_large", f"PDF exceeds {max_bytes} bytes")
    if _PDF_SIGNATURE not in data[:1024]:
        raise ExtractionError("bad_pdf", "file does not look like a PDF (missing %PDF- signature)")


_BLANK_LINE_SPLIT = re.compile(r"\n[ \t]*\n+")
_PDFIUM_ERR_PASSWORD = 4  # FPDF_ERR_PASSWORD


def _page_blocks(text: str) -> list[str]:
    """Split one page's text into paragraph-ish blocks on blank lines (line breaks are kept)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return [part for part in _BLANK_LINE_SPLIT.split(text) if part.strip()]


def _read_pdf(data: bytes, max_pages: int) -> _RawPdf:
    """pypdfium2 backend (Apache-2.0 / BSD-3). Swap this function to change PDF library."""
    import pypdfium2 as pdfium

    try:
        doc = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        if getattr(exc, "err_code", None) == _PDFIUM_ERR_PASSWORD:
            raise ExtractionError("encrypted_pdf", "PDF is password protected") from exc
        raise ExtractionError("bad_pdf", f"PDF could not be opened: {type(exc).__name__}") from exc
    except Exception as exc:
        raise ExtractionError("bad_pdf", f"PDF could not be opened: {type(exc).__name__}") from exc
    try:
        total = len(doc)
        try:
            meta = doc.get_metadata_dict(skip_empty=True)
        except Exception:
            meta = {}
        pages: list[list[str]] = []
        try:
            for index in range(min(total, max_pages)):
                page = doc[index]
                textpage = None
                try:
                    textpage = page.get_textpage()
                    pages.append(_page_blocks(textpage.get_text_bounded()))
                finally:
                    if textpage is not None:
                        textpage.close()
                    page.close()
        except Exception as exc:
            raise ExtractionError("bad_pdf", f"PDF text extraction failed: {type(exc).__name__}") from exc
        return _RawPdf(
            title=meta.get("Title"),
            creation_date=meta.get("CreationDate"),
            pages=pages,
            total_pages=total,
        )
    finally:
        doc.close()


def _pdf_date_to_iso(raw: str | None) -> str | None:
    """``D:20240301...`` -> ``2024-03-01``; only a full year-month-day is accepted."""
    if not raw:
        return None
    m = _PDF_DATE.match(raw.strip())
    if not m or not m.group(2) or not m.group(3):
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    except ValueError:
        return None


_SENTENCE_END = (".", "!", "?", ":", ";")


def _join_block_lines(text: str) -> str:
    """Normalise one PDF text block while keeping meaningful line breaks.

    PDF blocks often contain a heading line followed by body text, and body paragraphs wrap
    across lines. Collapsing every newline would glue headings onto the next sentence
    ("Model X Specifications The Model X has ..."), corrupting claim subjects. Rule: a line
    is joined to the next with a space only when it looks like a wrapped continuation
    (ends with a hyphen/comma, or is long relative to the block and lacks terminal
    punctuation, or the next line starts in lower case); otherwise a newline is kept.
    """
    lines = [_WS.sub(" ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    if not lines:
        return ""
    widest = max(len(ln) for ln in lines)
    out = lines[0]
    for prev, nxt in zip(lines, lines[1:]):
        wrapped = (
            prev.endswith(("-", ","))
            or nxt[:1].islower()
            or (not prev.endswith(_SENTENCE_END) and len(prev) >= 0.75 * widest and len(prev) >= 40)
        )
        out += (" " if wrapped else "\n") + nxt
    return out


def extract_pdf(data: bytes, *, max_pages: int = MAX_PAGES) -> ExtractedDocument:
    """Extract text blocks (1-based ``page_number``) from PDF bytes."""
    validate_pdf_bytes(data)
    raw = _read_pdf(data, max_pages)
    warnings: list[str] = []
    blocks: list[TextBlock] = []
    for number, page_blocks in enumerate(raw.pages, start=1):
        added = 0
        for text in page_blocks:
            clean = _join_block_lines(text)
            if clean and any(ch.isalnum() for ch in clean):
                blocks.append(TextBlock(text=clean, page_number=number, section_title=None))
                added += 1
        if added == 0:
            warnings.append(f"page {number} has no extractable text")
    if raw.total_pages > len(raw.pages):
        warnings.append(f"only the first {len(raw.pages)} of {raw.total_pages} pages were processed")
    if not blocks:
        raise ExtractionError(
            "no_text",
            "PDF has no extractable text (likely scanned images); OCR is out of scope for the MVP",
        )
    title = _WS.sub(" ", raw.title).strip() if raw.title else None
    created = _pdf_date_to_iso(raw.creation_date)
    if created:
        warnings.append(f"PDF creation date ({created}) is not treated as a publication date")
    return ExtractedDocument(
        title=title or None,
        publisher=None,
        published_at=None,  # file-creation metadata is not a publication date
        blocks=blocks,
        warnings=warnings,
    )
