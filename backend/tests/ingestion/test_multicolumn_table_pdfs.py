"""Regression: multi-column and table-layout PDFs through extraction + engine (found 2026-11-28)."""
import pymupdf
import pytest

from app.engine import ChunkInput, analyze
from app.engine.claim_extractor import extract_claims
from app.ingestion import chunk_document, extract_pdf

LEFT = ("Model X Overview\nThe Model X is our flagship handheld device designed for field work in "
        "harsh conditions. The Model X has a 4,800 mAh battery. The Model X weighs 4.8 kg. "
        "The Model X was released on 10 April 2026.")
RIGHT = ("Model Y Notes\nThe Model Y is a smaller companion device for office use with a lighter "
         "frame. The Model Y has a 3,000 mAh battery. The Model Y weighs 2.1 kg. "
         "The Model Y was released on 2 March 2025.")
SIMPLE = ("Model X Review\nThe Model X has a 5,000 mAh battery.\nThe Model X weighs 4,800 g.\n"
          "The Model X has a 6.1-inch screen.\nThe Model X was released on 10 April 2026.")


def _two_column() -> bytes:
    d = pymupdf.open()
    p = d.new_page()
    p.insert_textbox(pymupdf.Rect(40, 60, 290, 400), LEFT, fontsize=10)
    p.insert_textbox(pymupdf.Rect(310, 60, 560, 400), RIGHT, fontsize=10)
    return d.tobytes()


def _table() -> bytes:
    d = pymupdf.open()
    p = d.new_page()
    p.insert_text((40, 50), "Model X Technical Specifications", fontsize=14)
    y = 90
    for k, v in [("Specification", "Value"), ("Battery capacity", "4,800 mAh"), ("Weight", "4.8 kg"),
                 ("Screen size", "6.1 in"), ("Release date", "10 April 2026")]:
        p.draw_rect(pymupdf.Rect(40, y - 14, 240, y + 6))
        p.draw_rect(pymupdf.Rect(240, y - 14, 440, y + 6))
        p.insert_text((45, y), k, fontsize=10)
        p.insert_text((245, y), v, fontsize=10)
        y += 20
    return d.tobytes()


def _simple() -> bytes:
    d = pymupdf.open()
    d.new_page().insert_text((72, 72), SIMPLE)
    return d.tobytes()


def _chunks(sid: str, data: bytes) -> list[ChunkInput]:
    return [ChunkInput(chunk_id=f"{sid}{c.chunk_index}", source_id=sid, snapshot_id=f"s{sid}", text=c.text,
                       page_number=c.page_number, section_title=c.section_title,
                       source_published_at=None, source_label=sid)
            for c in chunk_document(extract_pdf(data))]


def _by_type(result, attribute_word):
    return {f.finding_type for f in result.findings if attribute_word in f.summary.lower()}


def test_two_column_columns_not_interleaved():
    text = "\n".join(c.text for c in _chunks("t", _two_column()))
    assert text.index("Model X was released") < text.index("Model Y Notes")


def test_two_column_other_product_date_is_not_a_false_conflict():
    r = analyze(_chunks("twocol", _two_column()) + _chunks("simple", _simple()), topic="Model X")
    assert "conflict" not in _by_type(r, "release date")
    assert "consistent" in _by_type(r, "release date")
    assert "conflict" in _by_type(r, "battery")
    assert "consistent" in _by_type(r, "weight")


def test_table_pdf_rows_extracted_and_compared():
    r = analyze(_chunks("table", _table()) + _chunks("simple", _simple()), topic="Model X")
    got = {(c.source_id, c.attribute) for c in r.claims}
    for attr in ("battery_capacity", "weight", "screen_size", "release_date"):
        assert ("table", attr) in got, attr
    assert "consistent" in _by_type(r, "screen size")  # 6.1 in == 6.1-inch
    assert "conflict" in _by_type(r, "battery")


@pytest.mark.parametrize("sentence,subject", [
    ("The Model Y was released on 2 March 2025.", "Model Y"),
    ("Model Y was launched on 2 March 2025.", "Model Y"),
    ("The Model X Pro was released on 1 May 2026.", "Model X Pro"),
    ("Acme launched the Model Y on 2 March 2025.", "Model Y"),
])
def test_passive_release_sentences_keep_their_own_subject(sentence, subject):
    claims = extract_claims(ChunkInput("c", "s", "sn", sentence, 1, None, None, "s"), topic="Model X")
    assert [c.subject.removeprefix("The ") for c in claims] == [subject]


@pytest.mark.parametrize("text,expect", [
    ("Screen size 6.1 in", True), ("Screen size | 6.1 in", True),
    ("The box has 4 in the package.", False), ("Prices rose 5% in 2025.", False),
])
def test_bare_in_is_inch_only_at_end_of_value(text, expect):
    claims = extract_claims(ChunkInput("c", "s", "sn", text, 1, None, None, "s"), topic="Model X")
    assert any(c.attribute == "screen_size" and c.unit == "m" for c in claims) is expect
