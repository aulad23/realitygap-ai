from __future__ import annotations

import re
from dataclasses import replace

import pytest

from app.engine import EngineConfig, classify, entity_relation, extract_claims, match_claims
from app.engine.conflict import compare_values

from .conftest import make_chunk

TOPIC = "Acme Model X"


def one(text: str, source: str, attr: str | None = None, topic: str = TOPIC, **kw):
    cs = extract_claims(make_chunk(text, source_id=source, label=f"Source {source}", **kw),
                        topic=topic)
    if attr:
        cs = [c for c in cs if c.attribute == attr]
    assert len(cs) == 1, cs
    return cs[0]


def judge(ta: str, tb: str, attr: str, topic: str = TOPIC, config: EngineConfig | None = None,
          **kw):
    a, b = one(ta, "A", attr, topic, **kw.get("a", {})), one(tb, "B", attr, topic,
                                                             **kw.get("b", {}))
    comp = match_claims(a, b, config=config, topic=topic)
    f = classify(a, b, comp, config=config, source_labels={"A": "Source A", "B": "Source B"})
    return comp, f


# --- matching -----------------------------------------------------------------

def test_model_x_vs_model_x_pro_not_matched():
    assert entity_relation("Acme Model X", "Acme Model X Pro", topic=TOPIC) == "related"
    assert entity_relation("Model X", "Acme Model X", topic=TOPIC) == "same"
    comp, f = judge("The Model X weighs 4.8 kg.", "The Model X Pro weighs 5.4 kg.", "weight")
    assert comp.match_status == "not_comparable"
    assert "Model X Pro" in comp.match_reason
    assert f.finding_type == "not_comparable"


def test_currency_never_converted():
    comp, f = judge("The Model X costs $499.", "The Model X costs €459.", "price")
    assert comp.match_status == "not_comparable"
    assert "currency conversion is never performed" in comp.match_reason
    assert f.finding_type == "not_comparable"
    assert "value_comparison" not in f.comparison_inputs  # no value comparison attempted


def test_mah_vs_wh_not_comparable():
    comp, _ = judge("It has a 4,000 mAh battery.", "It has a 15 Wh battery.", "battery_capacity")
    assert comp.match_status == "not_comparable"
    assert "voltage" in comp.match_reason


def test_shipping_vs_product_weight_not_comparable():
    comp, f = judge("Shipping weight: 6.2 kg", "The Model X weighs 4.8 kg.", "weight")
    assert comp.context_check["measure_basis"] == "different"
    assert f.finding_type == "not_comparable"


def test_geography_difference_not_comparable():
    comp, _ = judge("In the US, the Model X costs $499.", "In Canada, the Model X costs $499.",
                    "price")
    assert comp.match_status == "not_comparable"
    assert "Region differs" in comp.match_reason


def test_unknown_context_listed_in_limitations_and_conflict_wording():
    comp, f = judge("In the US, the Model X costs $499.", "The Model X costs $599.", "price")
    assert comp.match_status == "matched"
    assert comp.context_check["geography"] == "unknown"
    assert f.finding_type == "conflict"
    assert "Region: unknown in 'Source B'" in f.limitations
    assert f.summary.startswith("Potential price conflict")
    assert "Human review required." in f.summary


def test_same_source_never_compared():
    a = one("The Model X weighs 4.8 kg.", "A", "weight")
    b = replace(a, temp_id="other", value_normalized=5.0)
    assert match_claims(a, b).match_status == "not_comparable"


# --- value comparison -----------------------------------------------------------

@pytest.mark.parametrize("ta,tb,attr,expected", [
    ("Weight: 4.8 kg", "It weighs 4,800 g.", "weight", "consistent"),
    ("Weight: 4.8 kg", "It weighs 10.6 lb.", "weight", "consistent"),
    ("Weight: 4.8 kg", "It weighs 4.83 kg.", "weight", "consistent"),  # rounding
    ("Weight: 4.8 kg", "It weighs 4.9 kg.", "weight", "conflict"),
    ("Weight: 4-5 kg", "It weighs 4.6 kg.", "weight", "consistent"),  # range overlap
    ("Weight: 4-5 kg", "It weighs 5.5 kg.", "weight", "conflict"),
    ("Battery life: up to 20 hours", "Battery life: 18 hours", "battery_life", "consistent"),
    ("Price: $499", "Price: $599", "price", "conflict"),
    ("Release date: April 2026", "Release date: 2026-04-10", "release_date", "consistent"),
    ("Release date: April 2026", "Release date: 2026-05-02", "release_date", "conflict"),
])
def test_value_comparisons(ta, tb, attr, expected):
    _, f = judge(ta, tb, attr)
    assert f.finding_type == expected, (f.summary, f.reason, f.comparison_inputs)


def test_approximation_rounding_awareness():
    _, f = judge("Millbrook is home to about 5,000 people.", "Population: 4,980", "population",
                 topic="Millbrook")
    assert f.finding_type == "consistent"
    _, f2 = judge("Population: 5,000", "Population: 4,950", "population", topic="Millbrook")
    assert f2.finding_type == "conflict"  # exact numbers 1 % apart, no approximation
    assert f2.severity == "low"


def test_tolerance_is_configurable():
    strict = EngineConfig(relative_tolerance=0.0)
    loose = EngineConfig(relative_tolerance=0.05)
    _, f1 = judge("Price: $499", "Price: $500", "price", config=strict)
    _, f2 = judge("Price: $499", "Price: $520", "price", config=loose)
    assert f1.finding_type == "conflict"
    assert f2.finding_type == "consistent"


def test_severity_scales_with_difference():
    _, f = judge("Weight: 4.0 kg", "It weighs 6.0 kg.", "weight")
    assert f.finding_type == "conflict" and f.severity == "high"


def test_text_values_only_conservative_equality():
    _, same = judge("Headquarters: Austin, Texas", "Globex is headquartered in Austin, Texas.",
                    "headquarters", topic="Globex")
    _, diff = judge("Headquarters: Austin", "Globex is headquartered in Dallas.",
                    "headquarters", topic="Globex")
    assert same.finding_type == "consistent"
    assert diff.finding_type == "insufficient_evidence"
    assert "Human review required" in diff.summary


def test_ambiguous_value_is_insufficient_evidence_not_conflict():
    comp, f = judge("Release date: 04/05/2026", "The Model X was released on 4 May 2026.",
                    "release_date")
    assert comp.match_status == "needs_review"
    assert f.finding_type == "insufficient_evidence"


def test_weak_extraction_is_insufficient_evidence():
    _, f = judge("Its footprint is 30 cm.", "Its footprint is 34 cm.", "footprint")
    assert f.finding_type == "insufficient_evidence"


# --- temporal ---------------------------------------------------------------------

def test_temporal_change_with_as_of():
    _, f = judge("As of March 2026, the Model X costs $499.",
                 "As of October 2026, the Model X costs $449.", "price")
    assert f.finding_type == "outdated_or_temporal_change"


def test_same_value_different_periods_is_consistent_with_limitation():
    _, f = judge("As of 2024, the Model X costs $499.", "As of 2026, the Model X costs $499.",
                 "price")
    assert f.finding_type == "consistent"
    assert any("different periods" in lim for lim in f.limitations)


def test_published_dates_without_qualifiers_stay_potential_conflict():
    _, f = judge("The Model X costs $549.", "The Model X costs $499.", "price",
                 a={"published_at": "2023-01-01"}, b={"published_at": "2026-01-01"})
    assert f.finding_type == "conflict"
    assert any("published at different times" in lim for lim in f.limitations)


def test_release_date_is_time_invariant():
    _, f = judge("As of 2025, the release date was 10 April 2026.",
                 "Release date: 2026-04-10", "release_date")
    assert f.finding_type == "consistent"


# --- lineage & wording ------------------------------------------------------------

def test_lineage_limitation_for_near_identical_text():
    text = "The Acme Model X weighs 4.8 kg and ships with a 65 W charger."
    _, f = judge(text, text.replace("charger.", "charger!"), "weight")
    assert f.finding_type == "consistent"
    assert any("copied/derived" in lim for lim in f.limitations)
    _, g = judge("The Model X weighs 4.8 kg.", "Weight: 4.8 kg", "weight")
    assert not any("copied/derived" in lim for lim in g.limitations)


@pytest.mark.parametrize("ta,tb,attr", [
    ("Weight: 4.8 kg", "It weighs 5.6 kg.", "weight"),
    ("Wireless charging: Yes", "The Model X does not support wireless charging.",
     "wireless_charging"),
])
def test_no_truth_verdicts_in_wording(ta, tb, attr):
    _, f = judge(ta, tb, attr)
    text = f"{f.summary} {f.reason}".lower()
    assert f.finding_type == "conflict"
    assert not re.search(r"\b(is (true|false)|incorrect|wrong|lie|verdict)\b", text)
    assert "potential" in text and "human review required" in text


def test_compare_values_direct():
    a = one("Weight: 4.8 kg", "A", "weight")
    b = one("It weighs 4,800 g.", "B", "weight")
    assert compare_values(a, b).outcome == "equal"
