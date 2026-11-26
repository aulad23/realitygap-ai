"""HTML -> structured text blocks (BeautifulSoup + lxml). Scripts are never executed.

Output blocks are paragraph / list-item / table-row sized and carry the nearest preceding
heading as ``section_title``. Table rows are rendered as ``"cell | cell"``.
``published_at`` is taken ONLY from explicit metadata and is never guessed.
"""

from __future__ import annotations

import json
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
        for nested in table.find_all("table"):
            if nested.find_parent("table") is table:
                self.table(nested)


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

    _clean(soup)
    root = _pick_root(soup, warnings)
    walker = _Walker()
    walker.walk(root)
    if not walker.blocks and root is not soup.body and soup.body is not None:
        walker = _Walker()
        walker.walk(soup.body)
        if walker.blocks:
            warnings.append("<main>/<article> had no text; fell back to <body>")
    if not walker.blocks:
        raise ExtractionError(
            "no_text",
            "no extractable text found (page may be empty, script-rendered or contain only navigation)",
        )
    if sum(len(b.text) for b in walker.blocks) < _MIN_TEXT_WARN:
        warnings.append("very little text extracted; the page may be script-rendered")
    return ExtractedDocument(
        title=title,
        publisher=publisher,
        published_at=published_at,
        blocks=walker.blocks,
        warnings=warnings,
    )
