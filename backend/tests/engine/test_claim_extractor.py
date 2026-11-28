from __future__ import annotations

import re

import pytest

from app.engine import extract_claims
from app.engine.claim_extractor import resolve_subject
from app.engine.text_utils import entity_key, split_sentences

from .conftest import make_chunk

TOPIC = "Acme Model X"


def claims(text: str, topic: str = TOPIC, **kw):
    return extract_claims(make_chunk(text, **kw), topic=topic)


def by_attr(cs, attr):
    return [c for c in cs if c.attribute == attr]


def test_compound_sentence_split_into_two_claims():
    cs = claims("The Acme Model X weighs 4.8 kg and costs $499.")
    assert sorted(c.attribute for c in cs) == ["price", "weight"]
    w, p = by_attr(cs, "weight")[0], by_attr(cs, "price")[0]
    assert w.value_original == "4.8 kg" and w.value_normalized == 4.8 and w.unit == "kg"
    assert p.value_original == "$499" and p.value_normalized == 499.0
    assert w.subject == p.subject == TOPIC


def test_compound_with_two_noun_values():
    cs = claims("It has a 5,000 mAh battery and a 6.1-inch display.")
    assert {c.attribute for c in cs} == {"battery_capacity", "screen_size"}


def test_original_value_kept_alongside_normalized():
    c = claims("The Model X tips the scales at 4,800 g.")[0]
    assert c.value_original == "4,800 g"
    assert c.value_normalized == pytest.approx(4.8)
    assert c.unit == "kg"


SAMPLE_TEXTS = [
    "The Acme Model X weighs 4.8 kg and costs $499.",
    "As of April 2026, the Model X costs $499 in the US, while in the EU it costs €549.",
    "Specifications\nWeight: 4.8 kg (10.6 lb)\nShipping weight: 6.2 kg\nPrice (US): $499",
    ("| Model | Weight | Price |\n|---|---|---|\n| Model X | 4.8 kg | $499 |\n"
     "| Model X Pro | 5.2 kg | $699 |"),
    "In 2024, Springfield had a population of about 1.2 million residents.",
    "Acme Corp. is headquartered in Austin, Texas. Its CEO is Jane Doe.",
    "The Model X was released on 10 April 2026.   It weighs 4.8 kg.",
    "  Weight: 1.500 kg\n\n  Release date: 04/05/2026  ",
]


@pytest.mark.parametrize("text", SAMPLE_TEXTS)
def test_evidence_excerpt_is_exact_substring(text):
    cs = claims(text)
    assert cs
    for c in cs:
        assert c.evidence_excerpt
        assert c.evidence_excerpt in text
        assert c.value_original in c.evidence_excerpt
        assert c.extraction_status != "unsupported"


def test_no_fabricated_dates_or_periods():
    cs = claims("The Model X weighs 4.8 kg.")
    c = cs[0]
    assert c.valid_from is None and c.valid_to is None
    assert c.context["period"] is None
    assert c.published_at is None
    rel = claims("The Model X was released in April 2026.")[0]
    assert rel.attribute == "release_date"
    assert rel.value_normalized == "2026-04"  # no invented day
    assert rel.normalization_details["precision"] == "month"


def test_published_at_comes_only_from_source():
    c = claims("The Model X weighs 4.8 kg.", published_at="2026-01-02")[0]
    assert c.published_at == "2026-01-02"
    assert c.context["period"] is None  # publication date is not a stated period


def test_as_of_qualifier_and_geography():
    cs = claims("As of April 2026, the Model X costs $499 in the US, while in the EU it costs "
                "€549.")
    us = next(c for c in cs if c.unit == "$")
    eu = next(c for c in cs if c.unit == "EUR")
    assert us.context["geography"] == "US" and eu.context["geography"] == "EU"
    assert us.context["period"] == eu.context["period"] == "2026-04"
    assert us.valid_from == "2026-04"


def test_unknown_geography_stays_unknown():
    c = claims("The Model X costs $499.")[0]
    assert c.context["geography"] is None


def test_version_qualifier():
    c = claims("The Model X (revision 2) weighs 4.6 kg.")[0]
    assert c.context["version"] == "2"
    assert c.value_normalized == 4.6  # version number is not mistaken for a value


def test_shipping_weight_basis():
    cs = claims("Shipping weight: 6.2 kg\nWeight: 4.8 kg")
    ship = next(c for c in cs if c.value_normalized == 6.2)
    prod = next(c for c in cs if c.value_normalized == 4.8)
    assert ship.attribute == prod.attribute == "weight"
    assert ship.context["measure_basis"] == "shipping"
    assert prod.context["measure_basis"] is None


def test_model_x_pro_is_a_different_subject():
    cs = claims("The Model X weighs 4.8 kg. The Model X Pro weighs 5.4 kg.")
    subjects = {c.value_normalized: c.subject for c in cs}
    assert subjects[4.8] == TOPIC
    assert subjects[5.4] == "Acme Model X Pro"


def test_pronoun_and_generic_subject_resolve_to_topic():
    for text in ("It weighs 4.8 kg.", "The device weighs 4.8 kg.", "Its weight is 4.8 kg."):
        assert claims(text)[0].subject == TOPIC


def test_unrelated_subject_kept_separate():
    c = claims("The charger weighs 200 g.")[0]
    assert c.subject != TOPIC


def test_entity_name_normalisation():
    assert entity_key("Acme Inc.") == entity_key("ACME") == "acme"
    assert entity_key("The Globex Corporation") == "globex"
    assert entity_key("Model X") != entity_key("Model X Pro")
    assert resolve_subject("the new Model X", topic=TOPIC)[0] == TOPIC
    assert resolve_subject("Acme's Model X Pro", topic=TOPIC)[0] == "Acme Model X Pro"


def test_spec_lines_and_tables():
    cs = claims("Weight: 4.8 kg\n- Price: $499\nRelease date: 2026-04-10")
    assert {c.attribute for c in cs} == {"weight", "price", "release_date"}
    assert all(c.extraction_method.startswith("rule:spec_line") for c in cs)
    t = claims("| Model | Weight |\n|---|---|\n| Model X | 4.8 kg |\n| Model X Pro | 5.2 kg |")
    assert {(c.subject, c.value_normalized) for c in t} == {(TOPIC, 4.8), ("Acme Model X Pro", 5.2)}


def test_section_heading_sets_subject():
    cs = claims("Model X Pro\nWeight: 5.2 kg")
    assert cs[0].subject == "Acme Model X Pro"
    cs2 = claims("Weight: 4.8 kg", section_title="Specifications")
    assert cs2[0].subject == TOPIC


def test_ambiguous_values_kept_raw_needs_review():
    cs = claims("Weight: 1.500 kg\nRelease date: 04/05/2026")
    assert {c.normalization_status for c in cs} == {"needs_review"}
    assert all(c.value_normalized is None for c in cs)
    assert {c.value_original for c in cs} == {"1.500 kg", "04/05/2026"}


def test_hedged_statement_needs_review():
    c = claims("The Model X may cost $599 at launch.")[0]
    assert c.extraction_status == "needs_review"
    # the month "May" is not a hedge
    d = claims("The Model X was released on 4 May 2026.")[0]
    assert d.extraction_status == "extracted"


def test_boolean_feature_claims():
    neg = claims("The Model X does not support wireless charging.")[0]
    pos = claims("Wireless charging: Yes")[0]
    assert neg.attribute == pos.attribute == "wireless_charging"
    assert neg.value_normalized is False and pos.value_normalized is True


def test_generic_fallback_has_low_confidence():
    c = claims("Its footprint is 30 cm.")[0]
    assert c.attribute == "footprint"
    assert c.extraction_confidence < 0.6


def test_text_attributes():
    cs = claims("Acme Corp. is headquartered in Austin, Texas. Its CEO is Jane Doe.",
                topic="Acme")
    assert {(c.attribute, c.value_original) for c in cs} == {
        ("headquarters", "Austin, Texas"), ("ceo", "Jane Doe")}


def test_sentence_splitter_keeps_decimals_and_abbreviations():
    s = split_sentences("Acme Inc. sells it. It weighs 4.8 kg. Price is $5.")
    assert [x.text for x in s] == ["Acme Inc. sells it.", "It weighs 4.8 kg.", "Price is $5."]


def test_temp_ids_unique_and_deterministic():
    text = "The Acme Model X weighs 4.8 kg and costs $499. It has a 5,000 mAh battery."
    a, b = claims(text), claims(text)
    assert [c.temp_id for c in a] == [c.temp_id for c in b]
    assert len({c.temp_id for c in a}) == len(a)
    assert all(re.match(r"S1:c0:\d+$", c.temp_id) for c in a)
