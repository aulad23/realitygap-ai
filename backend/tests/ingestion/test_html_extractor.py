from __future__ import annotations

import pytest

from app.ingestion import ExtractionError, extract_html


def load(fixtures_dir, name: str) -> bytes:
    return (fixtures_dir / name).read_bytes()


def texts(doc) -> list[str]:
    return [b.text for b in doc.blocks]


def test_product_page_metadata_and_cleaning(fixtures_dir) -> None:
    doc = extract_html(load(fixtures_dir, "product_page.html"), url="https://example.com/p")
    assert doc.title == "Acme Widget 3000 Specifications"  # og:title beats <title>
    assert doc.publisher == "Acme Corp"
    assert doc.published_at == "2024-03-05"  # article:published_time beats JSON-LD, date only
    joined = " ".join(texts(doc))
    for dropped in ("SHOULD NOT APPEAR", "Shop menu item", "Cookie notice", "Related products", "Copyright footer", "Buy now"):
        assert dropped not in joined


def test_main_preferred_over_body(fixtures_dir) -> None:
    doc = extract_html(load(fixtures_dir, "product_page.html"))
    assert not any("Cookie notice outside main" in t for t in texts(doc))
    assert "The Widget 3000 is our flagship device. Battery life is up to 12 hours." in texts(doc)


def test_table_rows_rendered_with_pipes(fixtures_dir) -> None:
    doc = extract_html(load(fixtures_dir, "product_page.html"))
    t = texts(doc)
    assert "Model | Battery life | Price" in t
    assert "Widget 3000 | 12 hours | $199" in t
    assert "Widget 3000 Pro | 18 hours | $299" in t


def test_section_titles_follow_headings(fixtures_dir) -> None:
    doc = extract_html(load(fixtures_dir, "product_page.html"))
    by_text = {b.text: b.section_title for b in doc.blocks}
    assert by_text["The Widget 3000 is our flagship device. Battery life is up to 12 hours."] == "Acme Widget 3000"
    assert by_text["Widget 3000 | 12 hours | $199"] == "Specifications"
    assert by_text["USB-C charging"] == "Features"
    assert all(b.page_number is None for b in doc.blocks)


def test_nested_list_items_are_separate_blocks(fixtures_dir) -> None:
    t = texts(extract_html(load(fixtures_dir, "product_page.html")))
    assert "Water resistant" in t and "IP67 rated" in t


def test_no_metadata_means_no_date_and_article_fallback(fixtures_dir) -> None:
    doc = extract_html(load(fixtures_dir, "article_no_date.html"))
    assert doc.title == "Plain Article"
    assert doc.publisher is None
    assert doc.published_at is None  # "Updated recently" text must never be guessed into a date
    assert "First paragraph with some text. Second sentence here." in texts(doc)
    assert any("multiple <article>" in w for w in doc.warnings)


def test_single_article_preferred_without_main() -> None:
    html = b"<body><div>Sidebar junk</div><article><h1>T</h1><p>Real content here.</p></article></body>"
    assert texts(extract_html(html)) == ["Real content here."]


def test_main_without_text_falls_back_to_body() -> None:
    html = b"<body><main></main><div><p>Body only text</p></div></body>"
    assert texts(extract_html(html)) == ["Body only text"]


def test_malformed_html_is_tolerated(fixtures_dir) -> None:
    doc = extract_html(load(fixtures_dir, "malformed.html"))
    t = texts(doc)
    assert "Unclosed paragraph one" in t
    assert "Paragraph two with bold nested tags" in t
    assert "item a" in t and "item b" in t
    assert "x | y" in t


@pytest.mark.parametrize("body", [b"", b"   \n\t ", b"<html></html>", b"<html><body>  </body></html>"])
def test_empty_documents_raise_no_text(body: bytes) -> None:
    with pytest.raises(ExtractionError) as exc:
        extract_html(body)
    assert exc.value.code == "no_text"


def test_script_only_shell_raises_no_text(fixtures_dir) -> None:
    with pytest.raises(ExtractionError) as exc:
        extract_html(load(fixtures_dir, "empty_shell.html"))
    assert exc.value.code == "no_text"


@pytest.mark.parametrize(
    "head,expected",
    [
        ('<meta property="article:published_time" content="2023-11-02T08:00:00Z">', "2023-11-02"),
        ('<meta itemprop="datePublished" content="2022-01-31">', "2022-01-31"),
        ('<script type="application/ld+json">{"@graph":[{"@type":"WebPage"},{"@type":"NewsArticle","datePublished":"2021-07-04T10:00:00+00:00"}]}</script>', "2021-07-04"),
        ('<script type="application/ld+json">[{"datePublished":"2020-02-29"}]</script>', "2020-02-29"),
        ('<meta name="dc.date.issued" content="2019-05-06">', "2019-05-06"),
    ],
)
def test_published_at_from_explicit_metadata(head: str, expected: str) -> None:
    html = f"<html><head>{head}</head><body><p>Content text here.</p></body></html>".encode()
    assert extract_html(html).published_at == expected


def test_time_element_datetime_used() -> None:
    html = b'<body><article><time datetime="2024-06-15T12:00:00Z">June</time><p>Body text.</p></article></body>'
    assert extract_html(html).published_at == "2024-06-15"


def test_qualified_time_preferred_among_several() -> None:
    html = (
        b'<body><article><time datetime="2030-01-01">Launch</time>'
        b'<time itemprop="datePublished" datetime="2024-02-02">Feb</time><p>Body.</p></article></body>'
    )
    assert extract_html(html).published_at == "2024-02-02"


def test_ambiguous_multiple_time_elements_are_not_guessed() -> None:
    html = b'<body><p>Body.</p><time datetime="2030-01-01">a</time><time datetime="2031-01-01">b</time></body>'
    assert extract_html(html).published_at is None


@pytest.mark.parametrize("bad", ["March 3rd, 2024", "2024-13-45", "yesterday", "2024"])
def test_non_iso_or_invalid_date_is_none_with_warning(bad: str) -> None:
    html = f'<head><meta property="article:published_time" content="{bad}"></head><body><p>x text</p></body>'.encode()
    doc = extract_html(html)
    assert doc.published_at is None
    assert any("not ISO" in w for w in doc.warnings)


def test_title_fallback_to_title_tag_and_publisher_from_json_ld() -> None:
    html = (
        b'<html><head><title>  Spaced   Title </title><script type="application/ld+json">'
        b'{"publisher":{"@type":"Organization","name":"Pub Co"}}</script></head><body><p>text</p></body></html>'
    )
    doc = extract_html(html)
    assert doc.title == "Spaced Title"
    assert doc.publisher == "Pub Co"


def test_invalid_json_ld_is_ignored() -> None:
    html = b'<head><script type="application/ld+json">{not json</script></head><body><p>text</p></body>'
    assert extract_html(html).published_at is None


def test_charset_from_meta_is_honoured() -> None:
    html = '<html><head><meta charset="iso-8859-1"></head><body><p>caf\xe9 price</p></body></html>'.encode("latin-1")
    assert texts(extract_html(html)) == ["café price"]


def test_br_and_inline_whitespace_normalised() -> None:
    html = b"<body><p>Line one<br>line   two <b>bold</b>text</p></body>"
    assert texts(extract_html(html)) == ["Line one line two boldtext"]
