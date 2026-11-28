"""HTML -> structured text blocks. Scripts are never executed.

Main-content extraction uses ``trafilatura`` (Apache-2.0) as the primary extractor: it removes
navigation, cookie banners, comments, related-link lists and other boilerplate. The original
BeautifulSoup + lxml walker is kept as a fallback, used when trafilatura fails or yields fewer than
``_MIN_TRAFILATURA_CHARS`` characters. trafilatura is only ever given HTML content (never a URL), so
it performs no network request, and its metadata/date extraction (which can guess dates) is never
enabled: title, publisher and ``published_at`` always come from the explicit-metadata logic here.

Output blocks are paragraph / list-item / table-row sized and carry the nearest preceding
heading as ``section_title``. Table rows are rendered as ``"cell | cell"``; if trafilatura drops
table rows that the fallback walker can see, the missing rows are merged back in.
``published_at`` is taken ONLY from explicit metadata and is never guessed.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from .document import ExtractedDocument, TextBlock
from .errors import ExtractionError

_DROP_TAGS = (
    "script", "style", "noscript", "nav", "footer", "aside", "form", "template",
    "svg", "iframe", "button", "select", "dialog", "object", "embed",
)  # fmt: skip
_DROP_ROLES = {"navigation", "contentinfo", "complementary", "banner", "search"}
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_BLOCK_TAGS = {
    "p", "div", "section", "article", "main", "header", "ul", "ol", "li", "table", "blockquote",
    "pre", "dl", "dt", "dd", "figure", "figcaption", "details", "summary", "address", "hr",
    "fieldset", "tr", "td", "th", "thead", "tbody", "tfoot", "caption", "body",
} | _HEADINGS  # fmt: skip
_WS = re.compile(r"\s+")
_ISO_DATE = re.compile(r"^\s*(\d{4})-(\d{2})-(\d{2})(?:$|[T\s])")
_MIN_TEXT_WARN = 200
_MIN_TRAFILATURA_CHARS = 200
_log = logging.getLogger(__name__)


def _norm(text: str) -> str:
    return _WS.sub(" ", text).strip()


def normalize_iso_date(value: str | None) -> str | None:
    """Return ``YYYY-MM-DD`` if ``value`` starts with a valid ISO calendar date, else None."""
    if not value:
        return None
    m = _ISO_DATE.match(value)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    except ValueError:
        return None


def _meta(soup: BeautifulSoup, *names: str) -> str | None:
    wanted = {n.lower() for n in names}
    for tag in soup.find_all("meta"):
        key = (tag.get("property") or tag.get("name") or tag.get("itemprop") or "").strip().lower()
        if key in wanted:
            content = tag.get("content")
            if isinstance(content, str) and _norm(content):
                return _norm(content)
    return None


def _walk_json(node: object):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk_json(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk_json(v)


def _json_ld_nodes(soup: BeautifulSoup) -> list[dict]:
    nodes: list[dict] = []
    for script in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.IGNORECASE)}):
        raw = script.string or script.get_text()
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            continue
        nodes.extend(_walk_json(data))
    return nodes


def _extract_date(soup: BeautifulSoup, ld: list[dict], warnings: list[str]) -> str | None:
    candidates: list[str] = []
    meta = _meta(soup, "article:published_time", "og:article:published_time", "datePublished")
    if meta:
        candidates.append(meta)
    for node in ld:
        v = node.get("datePublished")
        if isinstance(v, str):
            candidates.append(v)
    meta2 = _meta(
        soup, "dc.date.issued", "dcterms.issued", "pubdate", "publishdate", "publish_date",
        "publication_date", "date",
    )  # fmt: skip
    if meta2:
        candidates.append(meta2)
    times = [t for t in soup.find_all("time") if isinstance(t.get("datetime"), str) and t.get("datetime").strip()]
    qualified = [
        t for t in times
        if (t.get("itemprop") or "").lower() == "datepublished"
        or t.has_attr("pubdate")
        or any("publish" in c.lower() for c in (t.get("class") or []))
    ]  # fmt: skip
    if qualified:
        candidates.append(qualified[0]["datetime"])
    elif len(times) == 1:
        candidates.append(times[0]["datetime"])
    for raw in candidates:
        iso = normalize_iso_date(raw)
        if iso:
            return iso
    if candidates:
        warnings.append(f"published date metadata present but not ISO-parseable: {candidates[0]!r}")
    return None


def _extract_publisher(soup: BeautifulSoup, ld: list[dict]) -> str | None:
    name = _meta(soup, "og:site_name", "application-name", "publisher", "dc.publisher")
    if name:
        return name
    for node in ld:
        pub = node.get("publisher")
        if isinstance(pub, dict) and isinstance(pub.get("name"), str) and _norm(pub["name"]):
            return _norm(pub["name"])
        if isinstance(pub, str) and _norm(pub):
            return _norm(pub)
    return None


def _extract_title(soup: BeautifulSoup) -> str | None:
    title = _meta(soup, "og:title", "twitter:title")
    if title:
        return title
    if soup.title and soup.title.get_text():
        t = _norm(soup.title.get_text())
        if t:
            return t
    h1 = soup.find("h1")
    if h1 is not None:
        t = _norm(h1.get_text(" "))
        return t or None
    return None


def _clean(soup: BeautifulSoup) -> None:
    doomed: list[Tag] = list(soup.find_all(_DROP_TAGS))
    for tag in soup.find_all(True):
        if not isinstance(tag, Tag) or tag.attrs is None:
            continue
        role = tag.get("role")
        if isinstance(role, str) and role.lower() in _DROP_ROLES or tag.has_attr("hidden"):
            doomed.append(tag)
    for tag in doomed:
        if not getattr(tag, "decomposed", False):
            tag.decompose()
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    for br in soup.find_all("br"):
        br.replace_with("\n")


def _pick_root(soup: BeautifulSoup, warnings: list[str]) -> Tag:
    main = soup.find("main")
    if main is not None and _norm(main.get_text(" ")):
        return main
    articles = [a for a in soup.find_all("article") if _norm(a.get_text(" "))]
    if len(articles) == 1:
        return articles[0]
    if len(articles) > 1:
        warnings.append("multiple <article> elements and no <main>; using whole <body>")
    return soup.body or soup


class _Walker:
    def __init__(self) -> None:
        self.blocks: list[TextBlock] = []
        self.rows: list[TextBlock] = []  # the subset of ``blocks`` that are table rows
        self.section: str | None = None

    def emit(self, text: str) -> None:
        text = _norm(text)
        if text:
            self.blocks.append(TextBlock(text=text, page_number=None, section_title=self.section))

    def walk(self, node: Tag) -> None:
        buf: list[str] = []

        def flush() -> None:
            self.emit("".join(buf))
            buf.clear()

        for child in list(node.children):
            if isinstance(child, NavigableString):
                if not isinstance(child, Comment):
                    buf.append(str(child))
                continue
            if not isinstance(child, Tag):
                continue
            name = (child.name or "").lower()
            if name in _HEADINGS:
                flush()
                heading = _norm(child.get_text(" "))
                if heading:
                    self.section = heading
            elif name == "table":
                flush()
                self.table(child)
            elif name in _BLOCK_TAGS or child.find(list(_BLOCK_TAGS)) is not None:
                flush()
                self.walk(child)
            else:
                buf.append(child.get_text())
        flush()

    def table(self, table: Tag) -> None:
        caption = table.find("caption")
        if caption is not None:
            self.emit(caption.get_text(" "))
        for row in table.find_all("tr"):
            if row.find_parent("table") is not table:
                continue  # row of a nested table; handled when that table is visited
            cells = [
                _norm(c.get_text(" "))
                for c in row.find_all(["th", "td"])
                if c.find_parent("tr") is row
            ]
            cells = [c for c in cells if c]
            if cells:
                self.emit(" | ".join(cells))
                self.rows.append(self.blocks[-1])
        for nested in table.find_all("table"):
            if nested.find_parent("table") is table:
                self.table(nested)


# --------------------------------------------------------------------------------------------
# trafilatura (primary main-content extractor)
# --------------------------------------------------------------------------------------------

_XML_TEXT_TAGS = {"p", "quote", "code", "pre", "ab", "cell", "label", "note"}


def _el_text(el) -> str:
    """Whitespace-normalised text of an lxml element (``<lb/>`` counts as a space)."""
    parts: list[str] = []

    def rec(node) -> None:
        if node.text:
            parts.append(node.text)
        for ch in node:
            if isinstance(ch.tag, str):
                if ch.tag == "lb":
                    parts.append(" ")
                rec(ch)
            if ch.tail:
                parts.append(ch.tail)

    rec(el)
    return _norm("".join(parts))


class _XmlWalker:
    """Turn the TEI-style XML produced by trafilatura into ``TextBlock`` objects."""

    def __init__(self) -> None:
        self.blocks: list[TextBlock] = []
        self.section: str | None = None

    def emit(self, text: str) -> None:
        text = _norm(text)
        if text:
            self.blocks.append(TextBlock(text=text, page_number=None, section_title=self.section))

    def walk(self, el) -> None:
        self.emit(el.text or "")
        for child in el:
            tag = child.tag if isinstance(child.tag, str) else ""
            if tag == "head":
                heading = _el_text(child)
                if heading:
                    self.section = heading
            elif tag == "table":
                self.table(child)
            elif tag == "list":
                self.list_(child)
            elif tag in _XML_TEXT_TAGS or (tag and not len(child)):
                self.emit(_el_text(child))
            elif tag:
                self.walk(child)
            self.emit(child.tail or "")

    def list_(self, lst) -> None:
        for item in lst:
            if item.tag != "item":
                self.emit(_el_text(item))
                continue
            own = [item.text or ""]
            nested = []
            for ch in item:
                if ch.tag == "list":
                    nested.append(ch)
                else:
                    own.append(_el_text(ch))
                own.append(ch.tail or "")
            self.emit(" ".join(own))
            for sub in nested:
                self.list_(sub)

    def table(self, table) -> None:
        for row in table.iter("row"):
            cells = [_el_text(c) for c in row if c.tag == "cell"]
            cells = [c for c in cells if c]
            if cells:
                self.emit(" | ".join(cells))


def _trafilatura_blocks(body: bytes, encoding: str | None) -> list[TextBlock] | None:
    """Main-content blocks from trafilatura, or None when it fails / finds too little text.

    Only HTML content is passed (never a URL, so no network access), ``with_metadata`` stays off
    (so its date heuristics never run), comments are excluded and tables are included.
    """
    try:
        import trafilatura
        from lxml import etree

        html: str | bytes = body.decode(encoding, errors="replace") if encoding else body
        xml = trafilatura.extract(
            html,
            output_format="xml",
            include_tables=True,
            include_comments=False,
            include_links=False,
            include_images=False,
            with_metadata=False,
            deduplicate=False,
        )
        if not xml:
            return None
        walker = _XmlWalker()
        walker.walk(etree.fromstring(xml.encode("utf-8")))
    except Exception as exc:  # noqa: BLE001 - any trafilatura/lxml failure -> fallback extractor
        _log.debug("trafilatura extraction failed: %s", type(exc).__name__)
        return None
    if sum(len(b.text) for b in walker.blocks) < _MIN_TRAFILATURA_CHARS:
        return None
    return walker.blocks


def _merge_missing_table_rows(
    primary: list[TextBlock], fallback_rows: list[TextBlock], warnings: list[str]
) -> list[TextBlock]:
    """Re-insert table rows that trafilatura dropped but the BS4 walker saw."""
    have = {b.text for b in primary}
    missing = [b for b in fallback_rows if b.text not in have]
    if not missing:
        return primary
    merged = list(primary)
    for row in missing:
        pos = max(
            (i for i, b in enumerate(merged) if b.section_title == row.section_title), default=None
        )
        if pos is None:
            merged.append(row)
        else:
            merged.insert(pos + 1, row)  # after the section's last block; rows keep their order
    warnings.append(f"{len(missing)} table row(s) missing from main-content extraction were merged back")
    return merged


def _bs4_walk(soup: BeautifulSoup, warnings: list[str]) -> _Walker:
    """Fallback extractor: heuristic BeautifulSoup walk (mutates ``soup``)."""
    _clean(soup)
    root = _pick_root(soup, warnings)
    walker = _Walker()
    walker.walk(root)
    if not walker.blocks and root is not soup.body and soup.body is not None:
        walker = _Walker()
        walker.walk(soup.body)
        if walker.blocks:
            warnings.append("<main>/<article> had no text; fell back to <body>")
    return walker


def extract_html(body: bytes, *, url: str | None = None, encoding: str | None = None) -> ExtractedDocument:
    """Extract an ``ExtractedDocument`` from raw HTML bytes. Raises ``ExtractionError('no_text')``."""
    if isinstance(body, str):
        body = body.encode("utf-8")
    if not body or not body.strip():
        raise ExtractionError("no_text", "the document is empty")
    warnings: list[str] = []
    try:
        soup = BeautifulSoup(body, "lxml", from_encoding=encoding)
    except Exception as exc:  # parser failure on pathological input
        raise ExtractionError("no_text", f"HTML could not be parsed: {type(exc).__name__}") from exc

    ld = _json_ld_nodes(soup)
    title = _extract_title(soup)
    publisher = _extract_publisher(soup, ld)
    published_at = _extract_date(soup, ld, warnings)

    has_tables = soup.find("table") is not None
    blocks = _trafilatura_blocks(body, encoding)
    if blocks is None:
        blocks = _bs4_walk(soup, warnings).blocks
    elif has_tables:
        blocks = _merge_missing_table_rows(blocks, _bs4_walk(soup, []).rows, warnings)
    if not blocks:
        raise ExtractionError(
            "no_text",
            "no extractable text found (page may be empty, script-rendered or contain only navigation)",
        )
    if sum(len(b.text) for b in blocks) < _MIN_TEXT_WARN:
        warnings.append("very little text extracted; the page may be script-rendered")
    return ExtractedDocument(
        title=title,
        publisher=publisher,
        published_at=published_at,
        blocks=blocks,
        warnings=warnings,
    )
