"""Blueprint §9 finding card: context keys nobody stated must be surfaced as unknown."""
from app.engine import ChunkInput, analyze
from app.engine.matching import CONTEXT_LABELS


def _chunk(sid: str, text: str) -> ChunkInput:
    return ChunkInput(chunk_id=f"c-{sid}", source_id=sid, snapshot_id=f"s-{sid}", text=text,
                      page_number=1, section_title=None, source_published_at=None, source_label=sid)


def test_unstated_context_is_reported_unknown_with_limitations():
    result = analyze([_chunk("a", "The Model X has a 4,800 mAh battery."),
                      _chunk("b", "The Model X has a 5,000 mAh battery.")], topic="Model X")
    conflict = next(f for f in result.findings if f.finding_type == "conflict")
    assert conflict.context_check, "context check must not be empty"
    assert all(conflict.context_check[k] == "unknown" for k in conflict.context_check)
    assert any("not stated in either source" in lim for lim in conflict.limitations)
    assert set(conflict.context_check) <= set(CONTEXT_LABELS)


def test_stated_difference_still_blocks_comparison():
    result = analyze([_chunk("a", "In the US, the Model X is priced at $499."),
                      _chunk("b", "In Germany, the Model X is priced at $549.")], topic="Model X")
    assert not any(f.finding_type == "conflict" for f in result.findings)
