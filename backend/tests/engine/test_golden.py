"""Golden dataset: every hand-labelled case must produce its expected classification(s)."""

from __future__ import annotations

import pytest

from app.engine import analyze

from .conftest import chunks_for_case, load_golden_cases

CASES = load_golden_cases()


def _describe(result, attribute):
    lines = []
    for c in result.claims:
        ctx = {k: v for k, v in c.context.items() if v}
        lines.append(f"  claim {c.temp_id}: {c.subject} | {c.attribute} | {c.value_original} | "
                     f"{c.value_normalized} {c.unit} | ctx={ctx} | {c.extraction_status}/"
                     f"{c.normalization_status} conf={c.extraction_confidence}")
    for f in result.findings:
        lines.append(f"  finding {f.finding_type} [{f.comparison_inputs.get('attribute')}]: "
                     f"{f.summary} | {f.reason} | {f.limitations}")
    return "\n".join(lines)


def test_golden_dataset_shape():
    cats = [c["category"] for c in CASES]
    assert len(CASES) >= 20
    assert cats.count("conflict") >= 5
    assert cats.count("consistent") >= 5
    assert cats.count("temporal") >= 4
    assert cats.count("context_mismatch") >= 3
    assert cats.count("insufficient_evidence") >= 3
    assert len({c["id"] for c in CASES}) == len(CASES)


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_golden_case(case):
    result = analyze(chunks_for_case(case), topic=case["topic"])
    attr = case["attribute"]
    findings = [f for f in result.findings if f.comparison_inputs.get("attribute") == attr]
    types = {f.finding_type for f in findings}
    got = types - {"unverified"}
    expected = set(case["expected"]) - {"unverified"}
    assert got == expected, f"{case['id']}: expected {expected}, got {got}\n" + _describe(
        result, attr)
    if "expect_unverified" in case:
        assert ("unverified" in types) == case["expect_unverified"], _describe(result, attr)
    if "expect_limitation_contains" in case:
        needle = case["expect_limitation_contains"]
        assert any(needle in lim for f in findings for lim in f.limitations), _describe(
            result, attr)
    # invariants that must hold for every case
    texts = {ch.chunk_id: ch.text for ch in chunks_for_case(case)}
    for c in result.claims:
        assert c.evidence_excerpt in texts[c.chunk_id]
    for f in findings:
        assert f.finding_type != "conflict" or "Human review required" in f.summary
