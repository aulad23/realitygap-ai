"""Regression: PDF heading lines must not be glued onto the following sentence."""
import pymupdf

from app.engine import ChunkInput, analyze
from app.ingestion import chunk_document, extract_pdf
from app.ingestion.pdf_extractor import _join_block_lines


def _pdf(text: str) -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), text)
    return doc.tobytes()


def test_heading_kept_on_own_line():
    assert _join_block_lines("Model X Specifications\nThe Model X has a 4,800 mAh battery.") == (
        "Model X Specifications\nThe Model X has a 4,800 mAh battery."
    )


def test_wrapped_paragraph_lines_are_joined():
    text = ("The Model X is a compact device that ships with a large\n"
            "battery and a bright display for everyday use.")
    assert "\n" not in _join_block_lines(text)


def test_hyphen_comma_and_lowercase_continuations_join():
    assert _join_block_lines("Short line,\nnext") == "Short line, next"
    assert _join_block_lines("Ends here\ncontinues lower") == "Ends here continues lower"


def _chunks(source_id: str, text: str) -> list[ChunkInput]:
    doc = extract_pdf(_pdf(text))
    return [ChunkInput(chunk_id=f"{source_id}-{c.chunk_index}", source_id=source_id, snapshot_id=f"s-{source_id}",
                       text=c.text, page_number=c.page_number, section_title=c.section_title,
                       source_published_at=None, source_label=source_id)
            for c in chunk_document(doc)]


def test_blueprint_battery_example_is_a_conflict_end_to_end():
    chunks = _chunks("a", "Model X Specifications\nThe Model X has a 4,800 mAh battery.") + \
             _chunks("b", "Model X Review\nThe Model X has a 5,000 mAh battery.")
    result = analyze(chunks, topic="Model X")
    battery = [f for f in result.findings if "battery" in f.summary.lower()]
    assert any(f.finding_type == "conflict" for f in battery), [f.summary for f in battery]
