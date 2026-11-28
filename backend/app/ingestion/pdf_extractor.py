"""PDF -> per-page text blocks.

Text extraction uses ``pypdfium2`` (Apache-2.0 / BSD-3-Clause bindings to Google's PDFium), which is
permissive and safe for hosted / SaaS deployment. All library usage is confined to the small
``_read_pdf`` backend function below so the PDF engine stays swappable.

The PDF ``CreationDate`` is file-creation metadata, not a publication date, so it is never used as
``published_at``; it only produces an informational warning.

OCR is out of scope for the MVP: scanned / image-only PDFs raise ``ExtractionError('no_text')``.

Reading order: pdfium returns text in content-stream order. For pages whose line rectangles show clear
text columns (>= 2 gutters-separated columns of >= 3 lines averaging >= 20 chars) the lines are
re-ordered column by column, with full-width lines (titles, footers) kept in place; table-like pages
(short cells) and rotated pages keep pdfium's own order.

Known limitations (pdfium / heuristic):
- Table cells are not reconstructed: a row comes out as ``"Battery 10 h 12 h"`` (space-joined, no
  ``|``) and a merged header cell is just its own line.
- Column detection is heuristic: a table whose cells are long sentences can be mistaken for text
  columns, and a title that bridges two columns without being full-width can hide the gutter (the
  page then keeps stream order). Rotated pages (``/Rotate`` != 0) are never re-ordered.
- Text positioned outside the page box (clipped) is not extracted; there is no OCR for image-only
  pages, which only produce a ``page N has no extractable text`` warning.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from itertools import pairwise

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


# --- column-aware reading order -------------------------------------------------------------
# pdfium returns text in content-stream order. Most multi-column PDFs emit one column after the
# other (fine), but some emit line by line across the columns, which interleaves them
# ("Alpha line 1 Bravo line 1 Charlie line 1 ..."). We therefore look at the line rectangles of a
# page and, only when clear text columns are found, re-order them column by column.
_MIN_RECTS_FOR_LAYOUT = 6
_MIN_GUTTER_PT = 10.0  # horizontal empty strip (points) that separates two columns
_MIN_COLUMN_LINES = 3
_MIN_COLUMN_AVG_CHARS = 20  # table-like columns (short cells) are left in stream order
_WIDE_FRACTION = 0.6  # lines wider than this fraction of the page span all columns
_PARAGRAPH_GAP = 1.6  # line-pitch multiple that starts a new paragraph


@dataclass(frozen=True)
class _Line:
    left: float
    bottom: float
    right: float
    top: float
    text: str


def _find_gutters(lines: list[_Line]) -> list[tuple[float, float]]:
    """Vertical strips (x0, x1) crossed by (almost) no line, between the outer text edges."""
    events: list[tuple[float, int]] = []
    for ln in lines:
        events.append((ln.left, 1))
        events.append((ln.right, -1))
    events.sort(key=lambda e: (e[0], e[1]))
    limit = max(1, int(0.05 * len(lines)))
    gutters: list[tuple[float, float]] = []
    depth = 0
    start: float | None = None
    for x, delta in events:
        before = depth
        depth += delta
        if before > limit >= depth and start is None:
            start = x
        elif before <= limit < depth and start is not None:
            if x - start >= _MIN_GUTTER_PT:
                gutters.append((start, x))
            start = None
    return gutters


def _paragraphs(lines: list[_Line]) -> list[str]:
    """Group top-to-bottom lines of ONE column (or one full-width run) into paragraph blocks."""
    lines = sorted(lines, key=lambda ln: -ln.top)
    if not lines:
        return []
    steps = sorted(a.top - b.top for a, b in pairwise(lines) if a.top - b.top > 0)
    pitch = steps[len(steps) // 2] if steps else 0.0
    out: list[list[str]] = [[lines[0].text]]
    for prev, cur in pairwise(lines):
        if pitch and prev.top - cur.top > _PARAGRAPH_GAP * pitch:
            out.append([])
        out[-1].append(cur.text)
    return ["\n".join(p) for p in out]


def _layout_text(textpage, width: float) -> str | None:
    """Column-ordered page text, or None to keep pdfium's own (stream) order."""
    try:
        count = textpage.count_rects()
        if count < _MIN_RECTS_FOR_LAYOUT:
            return None
        lines: list[_Line] = []
        for i in range(count):
            left, bottom, right, top = textpage.get_rect(i)
            text = textpage.get_text_bounded(left, bottom, right, top).strip()
            if text:
                lines.append(_Line(left, bottom, right, top, text))
    except Exception:  # noqa: BLE001 - layout is best-effort; keep pdfium's own order on any error
        return None
    narrow = [ln for ln in lines if ln.right - ln.left <= _WIDE_FRACTION * width]
    if len(narrow) < _MIN_RECTS_FOR_LAYOUT:
        return None
    gutters = _find_gutters(narrow)
    if not gutters:
        return None
    edges = [g[0] for g in gutters]  # a line's column = number of gutters to its left

    def crosses_gutter(ln: _Line) -> bool:
        # reaching a little into a gutter is just a ragged column edge; covering most of it spans
        return any(min(ln.right, g1) - max(ln.left, g0) >= 0.5 * (g1 - g0) for g0, g1 in gutters)

    def column_of(ln: _Line) -> int:
        centre = (ln.left + ln.right) / 2
        return sum(1 for e in edges if centre > e)

    columns: dict[int, list[_Line]] = {}
    for ln in narrow:
        if not crosses_gutter(ln):
            columns.setdefault(column_of(ln), []).append(ln)
    if len(columns) != len(gutters) + 1:
        return None
    if any(
        len(c) < _MIN_COLUMN_LINES or sum(len(ln.text) for ln in c) / len(c) < _MIN_COLUMN_AVG_CHARS
        for c in columns.values()
    ):
        return None

    in_column = {id(ln) for c in columns.values() for ln in c}
    blocks: list[str] = []
    band: list[_Line] = []  # column lines between two full-width runs
    run: list[_Line] = []  # consecutive full-width / gutter-crossing lines

    def flush_run() -> None:
        blocks.extend(_paragraphs(run))
        run.clear()

    def flush_band() -> None:
        for idx in sorted({column_of(ln) for ln in band}):
            blocks.extend(_paragraphs([ln for ln in band if column_of(ln) == idx]))
        band.clear()

    for ln in sorted(lines, key=lambda x: -x.top):
        if id(ln) in in_column:
            flush_run()
            band.append(ln)
        else:
            flush_band()
            run.append(ln)
    flush_run()
    flush_band()
    return "\n\n".join(blocks)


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
        except Exception:  # noqa: BLE001 - metadata is optional
            meta = {}
        pages: list[list[str]] = []
        try:
            for index in range(min(total, max_pages)):
                page = doc[index]
                textpage = None
                try:
                    textpage = page.get_textpage()
                    text = None
                    if page.get_rotation() == 0:  # rotated pages keep pdfium's own order
                        text = _layout_text(textpage, page.get_width())
                    if text is None:
                        text = textpage.get_text_bounded()
                    pages.append(_page_blocks(text))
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
    for prev, nxt in pairwise(lines):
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
