from __future__ import annotations

import json
from dataclasses import replace

from app.engine import (
    AnalysisResult,
    ChunkInput,
    ClaimExtractor,
    EngineConfig,
    RuleBasedClaimExtractor,
    analyze,
)

from .conftest import chunks_for_case, load_golden_cases, make_chunk

TOPIC = "Acme Model X"


def _dump(r: AnalysisResult) -> str:
    return json.dumps(r.to_dict(), sort_keys=True, default=str)


def test_determinism_including_input_order():
    for case in load_golden_cases():
        chunks = chunks_for_case(case)
        r1 = analyze(chunks, topic=case["topic"])
        r2 = analyze(chunks, topic=case["topic"])
        r3 = analyze(list(reversed(chunks)), topic=case["topic"])
        assert _dump(r1) == _dump(r2) == _dump(r3), case["id"]


def test_only_cross_source_comparisons():
    chunks = [
        make_chunk("The Model X weighs 4.8 kg. Later the page says it weighs 5.0 kg.",
                   source_id="A"),
        make_chunk("Weight: 4.8 kg", source_id="B"),
    ]
    r = analyze(chunks, topic=TOPIC)
    by_id = {c.temp_id: c for c in r.claims}
    assert r.comparisons
    for comp in r.comparisons:
        assert by_id[comp.claim_a].source_id != by_id[comp.claim_b].source_id


def test_within_source_dedupe():
    chunks = [
        make_chunk("The Model X weighs 4.8 kg.", source_id="A", chunk_id="c0"),
        make_chunk("Recap: the Model X weighs 4.8 kg.", source_id="A", chunk_id="c1"),
        make_chunk("Weight: 4,800 g", source_id="B"),
    ]
    r = analyze(chunks, topic=TOPIC)
    weights_a = [c for c in r.claims if c.source_id == "A" and c.attribute == "weight"]
    assert len(weights_a) == 1
    assert [f.finding_type for f in r.findings if f.comparison_inputs.get("attribute") ==
            "weight"] == ["consistent"]


def test_unverified_when_no_counterpart():
    chunks = [
        make_chunk("The Model X weighs 4.8 kg and has a 5,000 mAh battery.", source_id="A"),
        make_chunk("Weight: 4.8 kg", source_id="B"),
    ]
    r = analyze(chunks, topic=TOPIC)
    unv = [f for f in r.findings if f.finding_type == "unverified"]
    assert len(unv) == 1
    assert unv[0].comparison_inputs["attribute"] == "battery_capacity"


def test_insufficient_evidence_single_source_and_empty_source():
    chunks = [
        make_chunk("The Model X weighs 4.8 kg.", source_id="A"),
        make_chunk("A delightful device with a premium feel.", source_id="B", label="Blog"),
    ]
    r = analyze(chunks, topic=TOPIC)
    types = [(f.finding_type, f.comparison_inputs.get("attribute")) for f in r.findings]
    assert ("insufficient_evidence", "weight") in types
    assert ("insufficient_evidence", None) in types  # source B produced no claims
    assert all(t != "unverified" for t, _ in types)


def test_needs_review_extraction_is_unverified_not_compared():
    chunks = [
        make_chunk("Rumours say the Model X might weigh 5.9 kg.", source_id="A"),
        make_chunk("Weight: 4.8 kg", source_id="B"),
    ]
    r = analyze(chunks, topic=TOPIC)
    assert not r.comparisons
    hedged = [c for c in r.claims if c.extraction_status == "needs_review"]
    assert hedged
    assert any(f.finding_type == "unverified" and f.claim_ids == [hedged[0].temp_id]
               for f in r.findings)
    assert not any(f.finding_type == "conflict" for f in r.findings)


def test_finding_references_and_invariants():
    for case in load_golden_cases():
        chunks = chunks_for_case(case)
        r = analyze(chunks, topic=case["topic"])
        ids = {c.temp_id for c in r.claims}
        texts = {(ch.source_id, ch.chunk_id): ch.text for ch in chunks}
        for c in r.claims:
            assert c.evidence_excerpt in texts[(c.source_id, c.chunk_id)]
        for comp in r.comparisons:
            assert comp.claim_a in ids and comp.claim_b in ids
        for f in r.findings:
            assert set(f.claim_ids) <= ids
            assert f.finding_type in {"conflict", "consistent", "outdated_or_temporal_change",
                                      "not_comparable", "unverified", "insufficient_evidence"}
            if f.finding_type == "conflict":
                assert "Potential" in f.summary and "Human review required." in f.summary


class _BadExcerptExtractor:
    """A plug-in extractor that returns an excerpt not present in the chunk."""

    name = "bad"

    def extract(self, chunk: ChunkInput, *, topic: str, config: EngineConfig,
                locale: str | None = None):
        good = RuleBasedClaimExtractor().extract(chunk, topic=topic, config=config,
                                                 locale=locale)
        return [replace(c, evidence_excerpt=c.evidence_excerpt + " (paraphrased)")
                for c in good]


def test_plugin_extractor_protocol_and_excerpt_enforcement():
    ext = _BadExcerptExtractor()
    assert isinstance(ext, ClaimExtractor)
    assert isinstance(RuleBasedClaimExtractor(), ClaimExtractor)
    chunks = [make_chunk("The Model X weighs 4.8 kg.", source_id="A"),
              make_chunk("Weight: 5.6 kg", source_id="B")]
    r = analyze(chunks, topic=TOPIC, extractor=ext)
    assert r.claims and all(c.extraction_status == "unsupported" for c in r.claims)
    assert not r.comparisons
    assert not any(f.finding_type == "conflict" for f in r.findings)


def test_multi_source_pairwise():
    chunks = [
        make_chunk("Weight: 4.8 kg", source_id="A"),
        make_chunk("The Model X weighs 4,800 g.", source_id="B"),
        make_chunk("The Model X weighs 5.5 kg.", source_id="C"),
    ]
    r = analyze(chunks, topic=TOPIC)
    types = sorted(f.finding_type for f in r.findings)
    assert types == ["conflict", "conflict", "consistent"]


def test_result_is_serialisable():
    r = analyze([make_chunk("Weight: 4.8 kg", source_id="A"),
                 make_chunk("It weighs 4.8 kg.", source_id="B")], topic=TOPIC)
    data = json.loads(_dump(r))
    assert set(data) == {"claims", "comparisons", "findings"}
    claim = data["claims"][0]
    for key in ("temp_id", "subject", "attribute", "value_original", "value_normalized", "unit",
                "value_type", "valid_from", "valid_to", "published_at", "context", "claim_text",
                "evidence_excerpt", "chunk_id", "source_id", "snapshot_id", "page_number",
                "extraction_method", "extraction_confidence", "extraction_status",
                "normalization_status"):
        assert key in claim
