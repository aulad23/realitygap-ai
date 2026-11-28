"""Coreference, active-voice objects, subject display, geography levels, fiscal periods."""

from __future__ import annotations

import pytest

from app.engine import analyze, extract_claims
from app.engine.matching import match_claims
from app.engine.normalization import compare_fiscal, fiscal_period, normalize_date
from app.engine.vocabulary import region_level

from .conftest import make_chunk

TOPIC = "Acme Model X"
PRO = "Acme Model X Pro"


def claims(text: str, topic: str = TOPIC, **kw):
    return extract_claims(make_chunk(text, **kw), topic=topic)


def one(text: str, attr: str, topic: str = TOPIC, **kw):
    cs = [c for c in claims(text, topic, **kw) if c.attribute == attr]
    assert len(cs) == 1, cs
    return cs[0]


# --- 1. cross-sentence coreference ---------------------------------------------------


@pytest.mark.parametrize("second", [
    "It has a 5,200 mAh battery.",
    "Its battery capacity is 5,200 mAh.",
    "The device has a 5,200 mAh battery.",
    "The phone has a 5,200 mAh battery.",
])
def test_unnamed_reference_resolves_to_previous_explicit_subject(second):
    c = one(f"The Model X Pro launched in May. {second}", "battery_capacity")
    assert c.subject == PRO
    assert c.extraction_status == "extracted"
    assert c.normalization_details.get("subject_resolution") == "coreference"


def test_coreference_chains_through_pronoun_sentences():
    assert one("The Model X Pro launched in May. It is thin. It weighs 230 g.",
               "weight").subject == PRO


def test_coreference_within_sentence_after_conjunction():
    c = one("The Model X Pro launched in May, and it has a 5,200 mAh battery.",
            "battery_capacity")
    assert c.subject == PRO


def test_most_recent_explicit_subject_wins():
    text = ("The Model X Pro has a 5,000 mAh battery. The Model X has a 4,500 mAh battery. "
            "It weighs 4.8 kg.")
    assert one(text, "weight").subject == TOPIC


def test_coreference_resets_at_heading_blank_line_and_chunk():
    assert one("The Model X Pro launched in May.\nSpecs\nIt weighs 230 g.",
               "weight").subject == TOPIC
    assert one("The Model X Pro launched in May.\n\nIt weighs 230 g.", "weight").subject == TOPIC
    # a new chunk starts without coreference state
    assert one("It weighs 230 g.", "weight").subject == TOPIC


def test_ambiguous_antecedent_falls_back_to_topic_and_needs_review():
    c = one("Acme launched the Model X Pro in May. It has a 5,200 mAh battery.",
            "battery_capacity")
    assert c.subject == TOPIC
    assert c.extraction_status == "needs_review"
    assert "Ambiguous reference" in c.normalization_details["review_reason"]
    assert set(c.normalization_details["coreference_candidates"]) == {"Acme", PRO}


def test_explicit_subject_never_overridden_by_coreference():
    c = one("Acme launched the Model X Pro in May. The Model X weighs 4.8 kg.", "weight")
    assert c.subject == TOPIC and c.extraction_status == "extracted"


@pytest.mark.parametrize("first", [
    "According to Gadget Review, the Model X Pro is great.",  # source is not an antecedent
    "Acme said the Model X Pro is coming.",  # speaker is not an antecedent
    "The Model X Pro is heavier than the Model X.",  # comparison target is not either
    "The Model X Pro runs Android 15 and has an OLED panel.",  # platform words
    "In California, the Model X Pro is popular.",  # places are not entities
])
def test_non_entity_mentions_do_not_make_reference_ambiguous(first):
    c = one(f"{first} It weighs 230 g.", "weight")
    assert c.subject == PRO and c.extraction_status == "extracted"


def test_relative_clause_entity_is_not_antecedent():
    c = one("The phone, which Acme unveiled in May, weighs 200 g.", "weight")
    assert c.subject == TOPIC


def test_values_are_not_mistaken_for_entities():
    cs = claims("Acme Corp. is headquartered in Austin, Texas. Its CEO is Jane Doe.",
                topic="Acme")
    assert {(c.attribute, c.subject, c.extraction_status) for c in cs} == {
        ("headquarters", "Acme", "extracted"), ("ceo", "Acme", "extracted")}


# --- 2. active voice with an object ----------------------------------------------------


@pytest.mark.parametrize("text, subject", [
    ("Acme priced the Model X at $499.", TOPIC),
    ("Acme sells the Model X Pro for $699.", PRO),
    ("Acme launched the Model X at $499.", TOPIC),
    ("Acme charges $699 for the Model X Pro.", PRO),
])
def test_active_voice_price_subject_is_object(text, subject):
    c = one(text, "price")
    assert c.subject == subject
    assert c.value_normalized in (499.0, 699.0)


def test_active_voice_units_sold_subject_is_object():
    c = one("Acme sold 2 million units of the Model X in 2025.", "units_sold")
    assert c.subject == TOPIC
    assert c.value_normalized == 2_000_000
    assert c.context["period"] == "2025"
    d = one("Acme shipped 2.5 million units of the Model X Pro.", "units_sold")
    assert d.subject == PRO


def test_units_sold_without_object_keeps_agent_or_subject():
    assert one("Acme sold more than 2 million units last year.", "units_sold").subject == "Acme"
    assert one("The Model X sold 2.6 million units in 2025.", "units_sold").subject == TOPIC
    assert not [c for c in claims("The kit includes 4 units.") if c.attribute == "units_sold"]


def test_place_after_value_is_geography_not_object():
    c = one("The Model X costs $499 for US customers.", "price")
    assert c.subject == TOPIC and c.context["geography"] == "US"


# --- 3. subject display ----------------------------------------------------------------


def test_leading_article_stripped_from_subject():
    assert one("The Model Y weighs 4.2 kg.", "weight").subject == "Model Y"
    assert one("Price is $5.", "price", topic="The Widget Co").subject == "Widget Co"
    t = claims("| Model | Weight |\n|---|---|\n| The Model Z | 4.8 kg |")
    assert t[0].subject == "Model Z"
    assert t[0].claim_text.startswith("Model Z weight")


def test_attribute_noun_is_not_a_subject():
    c = one("Prices in Texas start at $479.", "price")
    assert c.subject == TOPIC and c.context["geography"] == "Texas"


def test_model_number_stays_part_of_subject():
    cs = claims("The Laptop 14 has a 60 Wh battery.", topic="Acme Model X")
    assert cs[0].subject == "Laptop 14"


# --- 4. geography ----------------------------------------------------------------------


@pytest.mark.parametrize("text, region", [
    ("In California, the Model X costs $549.", "California"),
    ("The Model X costs $529 in New York City.", "New York City"),
    ("In Tokyo, the Model X costs ¥80,000.", "Tokyo"),
    ("In the U.S., the Model X costs $499.", "US"),
    ("In the UK, the Model X costs £449.", "UK"),
    ("Across the EU, the Model X costs €549.", "EU"),
    ("In the United States, the Model X costs $499.", "US"),
    ("The Model X costs $499 in Mexico City.", "Mexico City"),
    ("The Model X costs $450 in Mexico.", "Mexico"),
    ("Price (California): $549", "California"),
])
def test_geography_vocabulary(text, region):
    assert one(text, "price").context["geography"] == region


def test_place_names_are_case_sensitive():
    c = one("In austin mode the Model X costs $499.", "price")
    assert c.context["geography"] is None


def test_region_levels():
    assert region_level("California") == ("state", "US")
    assert region_level("London") == ("city", "UK")
    assert region_level("US") == ("country", None)
    assert region_level("EU") == ("supranational", None)
    assert region_level("Global") == ("global", None)
    assert region_level("Gotham") == ("unknown", None)


@pytest.mark.parametrize("ga, gb, level", [
    ("In California, the Model X costs $549.", "In the US, the Model X costs $499.",
     "state vs country"),
    ("In London, the Model X costs £449.", "In the UK, the Model X costs £449.",
     "city vs country"),
    ("In the EU, the Model X costs €549.", "In Germany, the Model X costs €549.",
     "supranational vs country"),
])
def test_geography_across_levels_never_same(ga, gb, level):
    a = extract_claims(make_chunk(ga, source_id="A"), topic=TOPIC)[0]
    b = extract_claims(make_chunk(gb, source_id="B"), topic=TOPIC)[0]
    comp = match_claims(a, b, topic=TOPIC)
    assert comp.context_check["geography"] == "different"
    assert comp.match_status == "not_comparable"
    assert level in comp.match_reason


def test_state_within_country_reason_mentions_containment():
    a = extract_claims(make_chunk("In California, the Model X costs $549.", source_id="A"),
                       topic=TOPIC)[0]
    b = extract_claims(make_chunk("In the US, the Model X costs $549.", source_id="B"),
                       topic=TOPIC)[0]
    assert "California is part of US" in match_claims(a, b, topic=TOPIC).match_reason


# --- 5. fiscal years -------------------------------------------------------------------


@pytest.mark.parametrize("raw, value, precision", [
    ("FY2025", "FY2025", "fiscal_year"),
    ("FY25", "FY2025", "fiscal_year"),
    ("FY 2025", "FY2025", "fiscal_year"),
    ("FY'25", "FY2025", "fiscal_year"),
    ("fiscal 2025", "FY2025", "fiscal_year"),
    ("fiscal year 2025", "FY2025", "fiscal_year"),
    ("financial year 2025", "FY2025", "fiscal_year"),
    ("2025 fiscal year", "FY2025", "fiscal_year"),
    ("FY2024/25", "FY2024/25", "fiscal_year"),
    ("Q3 FY2025", "FY2025-Q3", "fiscal_quarter"),
    ("FY2025 Q3", "FY2025-Q3", "fiscal_quarter"),
    ("fiscal Q3 2025", "FY2025-Q3", "fiscal_quarter"),
])
def test_fiscal_period_forms(raw, value, precision):
    d = normalize_date(raw)
    assert (d.value, d.precision) == (value, precision)
    assert d.start is None and d.end is None  # never mapped to calendar dates


def test_fiscal_helpers():
    assert fiscal_period("FY2025-Q3") == (2025, False, 3)
    assert fiscal_period("fiscal 2025") == (2025, False, None)
    assert fiscal_period("2025") is None
    assert compare_fiscal("FY2025", "FY25") == "same"
    assert compare_fiscal("FY2025", "FY2025-Q3") == "same"
    assert compare_fiscal("FY2025-Q2", "FY2025-Q3") == "different"
    assert compare_fiscal("FY2024", "FY2025") == "different"
    assert compare_fiscal("FY2026", "FY2025/26") == "unknown"


@pytest.mark.parametrize("text", [
    "In FY2025, Globex reported revenue of $4.2 billion.",
    "Globex's FY25 revenue was $4.2 billion.",
    "In fiscal 2025, Globex generated revenue of $4.2 billion.",
    "Revenue (FY2025): $4.2 billion",
])
def test_fiscal_period_qualifier_has_no_calendar_bounds(text):
    c = one(text, "revenue", topic="Globex Corporation")
    assert c.context["period"] == "FY2025"
    assert c.valid_from is None and c.valid_to is None


def test_fiscal_year_is_never_a_release_date():
    assert not [c for c in claims("The Model X was released in FY2025.")
                if c.attribute == "release_date"]


def _revenue_findings(text_a: str, text_b: str):
    res = analyze([make_chunk(text_a, source_id="A"), make_chunk(text_b, source_id="B")],
                  topic="Globex Corporation")
    return [f for f in res.findings if f.comparison_inputs.get("attribute") == "revenue"
            and f.finding_type != "unverified"]


def test_different_fiscal_years_are_temporal_change():
    fs = _revenue_findings("In FY2024, Globex reported revenue of $4.2 billion.",
                           "In FY2025, Globex reported revenue of $5.0 billion.")
    assert [f.finding_type for f in fs] == ["outdated_or_temporal_change"]


def test_fiscal_vs_calendar_year_not_comparable_with_reason():
    fs = _revenue_findings("In fiscal 2025, Globex generated revenue of $5.0 billion.",
                           "In 2025, Globex generated revenue of $5.4 billion.")
    assert [f.finding_type for f in fs] == ["not_comparable"]
    assert "fiscal period FY2025 vs calendar period 2025" in fs[0].reason


def test_fiscal_quarters_differ_and_conventions_need_review():
    fs = _revenue_findings("In Q2 FY2025, Globex reported revenue of $1.1 billion.",
                           "In Q3 FY2025, Globex reported revenue of $1.3 billion.")
    assert [f.finding_type for f in fs] == ["outdated_or_temporal_change"]
    fs = _revenue_findings("In FY2026, Globex reported revenue of $5.0 billion.",
                           "In FY2025/26, Globex reported revenue of $5.2 billion.")
    assert [f.finding_type for f in fs] == ["insufficient_evidence"]
    assert "labelling conventions" in fs[0].reason
