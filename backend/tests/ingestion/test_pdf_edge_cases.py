"""PDF edge cases (fixtures generated with pymupdf, a dev-only dependency)."""

from __future__ import annotations

import pymupdf

from app.ingestion import chunk_document, extract_pdf

BODY = "The Model Z has a 4,800 mAh battery and weighs 4.8 kg. It was released on 10 April 2026."

COLS = [
    [
        "Alpha Heading",
        "Alpha column text begins here.",
        "The Alpha unit has a 100 Wh battery.",
        "The Alpha unit weighs 1.0 kg.",
        "Alpha ends with a final line.",
    ],
    [
        "Bravo Heading",
        "Bravo column text begins here.",
        "The Bravo unit has a 200 Wh battery.",
        "The Bravo unit weighs 2.0 kg.",
        "Bravo ends with a final line.",
    ],
    [
        "Charlie Heading",
        "Charlie column text begins here.",
        "The Charlie unit has a 300 Wh battery.",
        "The Charlie unit weighs 3.0 kg.",
        "Charlie ends with a final line.",
    ],
]


def _full_text(doc) -> str:
    return "\n".join(b.text for b in doc.blocks)


def _three_columns(*, row_major: bool, extras: bool = False) -> bytes:
    d = pymupdf.open()
    p = d.new_page()
    if extras:
        p.insert_text((30, 40), "Quarterly Device Report 2026 covering all three product lines", fontsize=12)
    top = 70
    if row_major:  # content stream goes line by line ACROSS the columns
        for r in range(5):
            for i, col in enumerate(COLS):
                p.insert_text((30 + i * 190, top + r * 14), col[r], fontsize=9)
    else:  # content stream goes column by column
        for i, col in enumerate(COLS):
            for r, line in enumerate(col):
                p.insert_text((30 + i * 190, top + r * 14), line, fontsize=9)
    if extras:
        p.insert_text((285, 800), "Page 1", fontsize=9)  # page number sitting in a gutter
    return d.tobytes()


def _assert_columns_in_order(doc) -> None:
    text = _full_text(doc)
    for col in COLS:
        pos = [text.index(line) for line in col]
        assert pos == sorted(pos)  # a column's lines stay together, top to bottom
    # nothing from the next column appears before a column has finished
    assert text.index("Alpha ends") < text.index("Bravo Heading")
    assert text.index("Bravo ends") < text.index("Charlie Heading")
    for block in doc.blocks:  # no block mixes two columns
        names = {n for n in ("Alpha", "Bravo", "Charlie") if n in block.text}
        assert len(names) <= 1, block.text


def test_rotated_page_text_and_page_number() -> None:
    d = pymupdf.open()
    d.new_page().insert_text((72, 72), "Page one plain text. " + BODY)
    p = d.new_page()
    p.insert_text((72, 72), "Page two rotated text. " + BODY)
    p.set_rotation(90)
    d.new_page().insert_text((72, 72), "Page three plain text. " + BODY)
    doc = extract_pdf(d.tobytes())
    pages = {b.page_number: b.text for b in doc.blocks}
    assert sorted(pages) == [1, 2, 3]
    assert pages[2].startswith("Page two rotated text.")
    assert "4,800 mAh" in pages[2]
    assert doc.warnings == []


def test_rotated_text_on_unrotated_page() -> None:
    d = pymupdf.open()
    d.new_page().insert_text((300, 700), "Sideways text. " + BODY, rotate=90)
    doc = extract_pdf(d.tobytes())
    assert doc.blocks[0].page_number == 1
    assert "Sideways text. The Model Z has a 4,800 mAh battery" in doc.blocks[0].text


def test_three_columns_column_major_stream_not_interleaved() -> None:
    _assert_columns_in_order(extract_pdf(_three_columns(row_major=False)))


def test_three_columns_row_major_stream_is_reordered() -> None:
    _assert_columns_in_order(extract_pdf(_three_columns(row_major=True)))


def test_three_columns_with_title_and_gutter_page_number() -> None:
    doc = extract_pdf(_three_columns(row_major=True, extras=True))
    _assert_columns_in_order(doc)
    text = _full_text(doc)
    assert text.index("Quarterly Device Report") < text.index("Alpha Heading")
    assert "Page 1" in text


def test_three_column_chunks_keep_sentences_intact() -> None:
    chunks = chunk_document(extract_pdf(_three_columns(row_major=True)))
    joined = "\n".join(c.text for c in chunks)
    for sentence in ("The Alpha unit has a 100 Wh battery.", "The Bravo unit weighs 2.0 kg."):
        assert sentence in joined


def test_table_with_merged_header_cell_keeps_all_text_and_rows() -> None:
    d = pymupdf.open()
    p = d.new_page()
    p.insert_text((40, 50), "Merged header table", fontsize=14)
    p.draw_rect(pymupdf.Rect(40, 70, 440, 90))  # one cell spanning all three columns
    p.insert_text((200, 85), "Performance", fontsize=10)
    y = 110
    for row in [("Metric", "Model A", "Model B"), ("Battery", "10 h", "12 h"), ("Weight", "1 kg", "2 kg")]:
        for j, value in enumerate(row):
            x = 40 + j * 133
            p.draw_rect(pymupdf.Rect(x, y - 10, x + 133, y + 6))
            p.insert_text((x + 5, y), value, fontsize=10)
        y += 20
    doc = extract_pdf(d.tobytes())
    text = _full_text(doc)
    lines = [ln for b in doc.blocks for ln in b.text.splitlines()]
    assert "Performance" in lines  # merged header stays its own line, not glued to a data row
    assert lines.index("Performance") < lines.index("Metric Model A Model B")
    assert "Battery 10 h 12 h" in lines and "Weight 1 kg 2 kg" in lines  # rows not split by column
    assert text.index("Battery 10 h") < text.index("Weight 1 kg")


def test_image_only_page_warns_but_other_pages_extracted() -> None:
    d = pymupdf.open()
    d.new_page().insert_text((72, 72), "Page one text. " + BODY)
    p = d.new_page()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 200), False)
    pix.set_rect(pix.irect, (200, 30, 30))
    p.insert_image(pymupdf.Rect(50, 50, 300, 300), pixmap=pix)
    d.new_page().insert_text((72, 72), "Page three text. " + BODY)
    doc = extract_pdf(d.tobytes())
    assert sorted({b.page_number for b in doc.blocks}) == [1, 3]
    assert doc.warnings == ["page 2 has no extractable text"]


def test_very_long_single_line_is_extracted_and_chunked() -> None:
    d = pymupdf.open()
    p = d.new_page(width=14000, height=200)
    words = " ".join(f"word{i}" for i in range(500))
    p.insert_text((10, 100), words + " The Model Z weighs 4.8 kg.", fontsize=5)
    doc = extract_pdf(d.tobytes())
    assert len(doc.blocks) == 1
    assert doc.blocks[0].text.startswith("word0 word1 ")
    assert doc.blocks[0].text.endswith("The Model Z weighs 4.8 kg.")
    assert "word499" in doc.blocks[0].text
    chunks = chunk_document(doc, max_chars=1500)
    assert len(chunks) >= 3
    assert all(len(c.text) <= 1500 for c in chunks)
    assert chunks[-1].text.endswith("The Model Z weighs 4.8 kg.")
    assert " ".join(c.text for c in chunks).split() == doc.blocks[0].text.split()
