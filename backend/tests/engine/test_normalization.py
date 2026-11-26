from __future__ import annotations

import pytest

from app.engine.normalization import (
    detect_number_locale,
    find_amounts,
    find_dates,
    normalize_date,
    normalize_value,
    parse_number,
)


def amount(text: str, **kw):
    ms = find_amounts(text, **kw)
    assert ms, f"no amount in {text!r}"
    return ms[0].value


# --- numbers & separators ---------------------------------------------------

@pytest.mark.parametrize("token,locale,expected", [
    ("1,000", None, 1000.0),
    ("1,000,000", None, 1_000_000.0),
    ("1.000.000", None, 1_000_000.0),
    ("1 000", None, 1000.0),
    ("1,234.56", None, 1234.56),
    ("1.234,56", None, 1234.56),
    ("4,8", None, 4.8),
    ("4.8", None, 4.8),
    ("0.500", None, 0.5),
    ("1.000", "eu", 1000.0),
    ("1.000", "en", 1.0),
])
def test_parse_number_separators(token, locale, expected):
    p = parse_number(token, locale=locale)
    assert p.status == "normalized"
    assert p.value == pytest.approx(expected)


def test_ambiguous_thousands_separator_needs_review():
    p = parse_number("1.500")
    assert p.status == "needs_review" and p.value is None
    nv = amount("1.500 kg")
    assert nv.status == "needs_review" and nv.value is None
    assert nv.raw == "1.500 kg"  # raw text kept


def test_locale_detection():
    assert detect_number_locale("It weighs 4.8 kg and costs $1,299.99") == "en"
    assert detect_number_locale("Gewicht 4,8 kg, Preis 1.299,99 EUR") == "eu"
    assert detect_number_locale("no numbers here") is None


def test_scale_words_and_letters():
    assert amount("$1.2 billion").value == pytest.approx(1.2e9)
    assert amount("1.2 million people").value == pytest.approx(1.2e6)
    assert amount("5k").value == pytest.approx(5000)
    assert amount("$4.2B").value == pytest.approx(4.2e9)


def test_ranges_kept_as_range():
    nv = amount("4–5 kg")
    assert nv.details["range"] is True
    assert (nv.details["low"], nv.details["high"]) == (4.0, 5.0)
    nv2 = amount("between 4 and 5 kg")
    assert (nv2.details["low"], nv2.details["high"]) == (4.0, 5.0)
    # "3 and 4 kg" without "between" is a list, not a range
    assert len(find_amounts("3 and 4 kg")) == 2


def test_approximations_and_bounds():
    nv = amount("about 5,000")
    assert nv.details["qualifier"] == "approx"
    assert nv.details["rounding_tolerance"] == 500.0
    assert amount("up to 20 hours").details["qualifier"] == "max"
    assert amount("over 5,000").details["qualifier"] == "min"


# --- units ------------------------------------------------------------------

def test_unit_conversions_mass_length_data():
    assert amount("4,800 g").value == pytest.approx(4.8)
    assert amount("4,800 g").unit == "kg"
    assert amount("10.6 lb").value == pytest.approx(4.808, abs=1e-3)
    assert amount("6.1-inch").value == pytest.approx(0.15494)
    assert amount("256GB").value == pytest.approx(256e9)
    assert amount("1 GiB").value == pytest.approx(1024**3)
    assert amount("90 min").value == pytest.approx(5400)


def test_battery_mah_and_wh_are_different_dimensions():
    a, b = amount("5,000 mAh"), amount("60 Wh")
    assert a.dimension == "charge" and b.dimension == "energy"
    assert a.unit == "mAh" and b.unit == "Wh"


def test_ambiguous_units_not_converted():
    assert amount("5 gallons").unit == "gal"
    assert amount("3 tons").unit == "ton"


def test_currency_never_converted():
    eur = amount("€549")
    assert eur.unit == "EUR" and eur.value == 549.0
    usd = amount("USD 499")
    assert usd.unit == "USD" and usd.value == 499.0
    assert amount("499 euros").unit == "EUR"
    assert amount("$499").unit == "$"  # bare $ does not identify a currency


def test_identifiers_are_not_amounts():
    assert find_amounts("supports 5G networks") == []
    assert find_amounts("the X100 model") == []


# --- dates ------------------------------------------------------------------

@pytest.mark.parametrize("raw,value,precision", [
    ("2026-04-10", "2026-04-10", "day"),
    ("10 April 2026", "2026-04-10", "day"),
    ("April 10, 2026", "2026-04-10", "day"),
    ("10th of April 2026", "2026-04-10", "day"),
    ("2026-04", "2026-04", "month"),
    ("April 2026", "2026-04", "month"),
    ("Q2 2026", "2026-Q2", "quarter"),
    ("the second quarter of 2026", "2026-Q2", "quarter"),
    ("H1 2026", "2026-H1", "half"),
    ("2026", "2026", "year"),
    ("13/04/2026", "2026-04-13", "day"),
    ("04/13/2026", "2026-04-13", "day"),
    ("FY2025", "FY2025", "fiscal_year"),
])
def test_date_formats_keep_precision(raw, value, precision):
    d = normalize_date(raw)
    assert d.status == "normalized"
    assert (d.value, d.precision) == (value, precision)


def test_no_fabricated_day_or_month():
    d = normalize_date("April 2026")
    assert d.value == "2026-04" and d.precision == "month"
    assert d.start == "2026-04-01" and d.end == "2026-04-30"  # interval, not a day
    y = normalize_date("2026")
    assert y.value == "2026" and y.precision == "year"
    fy = normalize_date("FY2025")
    assert fy.start is None and fy.end is None  # fiscal year not mapped to calendar


def test_ambiguous_numeric_date_needs_review():
    d = normalize_date("04/05/2026")
    assert d.status == "needs_review"
    assert d.value is None
    assert "Ambiguous" in (d.reason or "")


def test_invalid_date_needs_review():
    assert normalize_date("31 February 2026").status == "needs_review"


def test_find_dates_prefers_specific_matches():
    ds = find_dates("As of March 2026 it was released on 10 April 2026.")
    assert [d.date.value for d in ds] == ["2026-03", "2026-04-10"]


# --- generic values -----------------------------------------------------------

def test_normalize_value_types():
    assert normalize_value("Yes").value is True
    assert normalize_value("not supported").value is False
    assert normalize_value("2026-04-10").value_type == "date"
    nv = normalize_value("2000 mAh")
    assert nv.value_type == "number" and nv.unit == "mAh"  # not mistaken for a year
    t = normalize_value("Austin, Texas")
    assert t.value_type == "text" and t.value == "austin texas"
