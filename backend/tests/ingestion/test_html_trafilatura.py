"""trafilatura-primary HTML extraction with BeautifulSoup fallback."""

from __future__ import annotations

import socket

import pytest

from app.ingestion import extract_html, html_extractor


def load(fixtures_dir, name: str) -> bytes:
    return (fixtures_dir / name).read_bytes()


def texts(doc) -> list[str]:
    return [b.text for b in doc.blocks]


@pytest.fixture
def no_network(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("network access attempted during extraction")

    monkeypatch.setattr(socket, "socket", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(socket, "getaddrinfo", boom)


def test_news_article_boilerplate_excluded(fixtures_dir, no_network) -> None:
    raw = load(fixtures_dir, "news_article.html")
    assert html_extractor._trafilatura_blocks(raw, None) is not None  # primary path was used
    doc = extract_html(raw, url="https://news.example/harbor")
    joined = " ".join(texts(doc))
    for dropped in (
        "HARBOR DAILY MASTHEAD",
        "News menu",
        "cookies",
        "newsletter",
        "Related articles",
        "Ten things to do",
        "Comments (3)",
        "taxpayer money",
        "sailor42",
        "Post comment",
        "Most read",
        "Copyright 2024",
        "SHOULD NOT APPEAR",
    ):
        assert dropped not in joined, dropped
    assert any("voted 7-2" in t for t in texts(doc))
    assert any("public hearing" in t for t in texts(doc))


def test_news_article_metadata_and_sections(fixtures_dir) -> None:
    doc = extract_html(load(fixtures_dir, "news_article.html"))
    assert doc.title == "Harbor Council approves new ferry terminal"
    assert doc.publisher == "Harbor Daily"
    assert doc.published_at == "2024-06-12"
    by_start = {b.text[:20]: b.section_title for b in doc.blocks}
    assert by_start["The Harbor City Coun"] == "Harbor Council approves new ferry terminal"
    assert by_start["Roughly 60 percent o"] == "Funding and timeline"
    assert by_start["The council will hol"] == "What happens next"
    assert all(b.page_number is None for b in doc.blocks)


def test_spec_table_rows_kept_as_pipes(fixtures_dir) -> None:
    raw = load(fixtures_dir, "spec_table_page.html")
    assert html_extractor._trafilatura_blocks(raw, None) is not None
    doc = extract_html(raw)
    t = texts(doc)
    assert "Specification | Orion X1 | Orion X1 Pro" in t
    assert "Battery life | 14 hours | 18 hours" in t
    assert "Price | $1,099 | $1,499" in t
    by_text = {b.text: b.section_title for b in doc.blocks}
    assert by_text["Weight | 1.2 kg | 1.4 kg"] == "Technical specifications"
    assert not any("Privacy policy link" in x or "Support menu" in x for x in t)
    assert doc.published_at is None


def test_little_trafilatura_text_falls_back_to_bs4(fixtures_dir) -> None:
    raw = load(fixtures_dir, "thin_trafilatura.html")
    assert html_extractor._trafilatura_blocks(raw, None) is None
    doc = extract_html(raw)
    assert texts(doc) == ["Quick facts", "Range: 400 km", "Top speed: 180 km/h"]
    assert any("very little text" in w for w in doc.warnings)


def test_trafilatura_exception_falls_back_to_bs4(fixtures_dir, monkeypatch) -> None:
    import trafilatura

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(trafilatura, "extract", boom)
    doc = extract_html(load(fixtures_dir, "product_page.html"))
    assert "Widget 3000 | 12 hours | $199" in texts(doc)


def test_trafilatura_never_enables_metadata_or_receives_url(fixtures_dir, monkeypatch) -> None:
    import trafilatura

    seen: dict = {}
    real = trafilatura.extract

    def spy(*args, **kwargs):
        seen["args"] = args
        seen["kwargs"] = kwargs
        return real(*args, **kwargs)

    monkeypatch.setattr(trafilatura, "extract", spy)
    extract_html(load(fixtures_dir, "news_article.html"), url="https://news.example/2020/01/01/x")
    assert seen["kwargs"].get("with_metadata") is False
    assert seen["kwargs"].get("url") is None
    assert not seen["kwargs"].get("only_with_metadata")


def test_no_explicit_date_stays_none_even_with_url_and_text_dates() -> None:
    para = "<p>" + "Updated on 5 May 2023, this page describes the product in detail. " * 6 + "</p>"
    html = f"<html><body><article><h1>Guide</h1>{para}{para}</article></body></html>"
    doc = extract_html(html.encode(), url="https://example.com/2021/02/03/guide")
    assert doc.published_at is None


def test_table_rows_dropped_by_trafilatura_are_merged_back() -> None:
    para = "<p>" + "This is a reasonably long paragraph of article text used for testing. " * 6 + "</p>"
    html = (
        f"<html><body><div class='post'><h1>T</h1>{para}{para}</div>"
        "<div id='specs'><h2>Specs</h2><table class='specs'><tr><th>Model</th><th>Weight</th></tr>"
        "<tr><td>A</td><td>1 kg</td></tr></table></div></body></html>"
    )
    raw = html.encode()
    primary = html_extractor._trafilatura_blocks(raw, None)
    assert primary is not None
    if any(b.text == "A | 1 kg" for b in primary):
        pytest.skip("installed trafilatura keeps this table itself")
    doc = extract_html(raw)
    assert "Model | Weight" in texts(doc) and "A | 1 kg" in texts(doc)
    assert any("merged back" in w for w in doc.warnings)


def test_declared_encoding_is_honoured_on_trafilatura_path() -> None:
    para = "<p>" + "Café menu prices and opening hours are listed below for visitors. " * 6 + "</p>"
    html = f"<html><body><article><h1>Café</h1>{para}{para}</article></body></html>"
    doc = extract_html(html.encode("latin-1"), encoding="latin-1")
    assert any("Café menu" in t for t in texts(doc))
