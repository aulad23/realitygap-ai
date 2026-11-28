"""Value normalisation: numbers, ranges, approximations, units, currencies, dates.

Rules honoured here:
* the original text is always kept; normalised values are in canonical units;
* only valid, unambiguous unit conversions are performed (no currency conversion,
  mAh and Wh are different dimensions, ambiguous gallons/tons are not converted);
* ambiguous inputs (``1.000`` without a locale hint, ``04/05/2026``) are returned
  with ``status="needs_review"`` and the raw text, never a guessed value;
* dates keep their precision (year / quarter / month / day) -- a missing day is
  never fabricated.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .vocabulary import (
    AMBIGUOUS_CURRENCIES,
    BOOLEAN_FALSE,
    BOOLEAN_TRUE,
    CURRENCY_PREFIXES,
    CURRENCY_SUFFIXES,
    TEXT_SYNONYMS,
    UNITS_CASE_SENSITIVE,
    UNITS_WORDS,
    UnitDef,
)

# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class NormalizedValue:
    value_type: str  # number | date | boolean | text
    value: float | str | bool | None
    unit: str | None = None
    dimension: str | None = None
    status: str = "normalized"  # normalized | raw | needs_review
    raw: str = ""
    reason: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class NormalizedDate:
    raw: str
    value: str | None  # ISO-like with precision: 2026-04-10 | 2026-04 | 2026-Q2 | 2026
    precision: str | None  # day | month | quarter | half | year | fiscal_year
    start: str | None  # first day covered (ISO), None if unknown
    end: str | None  # last day covered (ISO)
    status: str = "normalized"
    reason: str | None = None

    def as_details(self) -> dict[str, Any]:
        return {"kind": "date", "precision": self.precision, "start": self.start,
                "end": self.end}


@dataclass(frozen=True)
class Mention:
    """A value found inside a text with exact character offsets."""

    start: int
    end: int
    raw: str
    kind: str  # amount | dims | date
    value: NormalizedValue


# ---------------------------------------------------------------------------
# Regex building blocks
# ---------------------------------------------------------------------------

NUM = (
    r"(?<![\d.,\w])(?:\d{1,3}(?:(?:,\d{3})+|(?:\.\d{3})+|(?:[   ]\d{3})+)"
    r"(?:[.,]\d+)?(?![\d])|\d+(?:[.,]\d+)?)"
)
_NUM_INNER = (
    r"(?:\d{1,3}(?:(?:,\d{3})+|(?:\.\d{3})+|(?:[   ]\d{3})+)(?:[.,]\d+)?(?!\d)"
    r"|\d+(?:[.,]\d+)?)"
)

QUAL_APPROX = (
    "approximately", "approx.", "approx", "about", "around", "roughly", "nearly", "almost",
    "circa", "ca.", "some", "an estimated", "estimated", "close to", "~", "≈",
)
QUAL_MIN = (
    "more than", "at least", "in excess of", "upwards of", "just over", "over", "above",
    "exceeding", "≥", ">=", ">",
)
QUAL_MAX = (
    "no more than", "as much as", "less than", "at most", "just under", "up to", "under",
    "below", "≤", "<=", "<",
)
_QUALIFIERS: dict[str, str] = {
    **{q: "approx" for q in QUAL_APPROX},
    **{q: "min" for q in QUAL_MIN},
    **{q: "max" for q in QUAL_MAX},
}


def _alt(tokens, *, ignore_case: bool = False) -> str:
    ordered = sorted(set(tokens), key=lambda t: (-len(t), t))
    body = "|".join(re.escape(t) for t in ordered)
    return f"(?i:{body})" if ignore_case else f"(?:{body})"


_QUAL_RE = (
    r"(?:(?<![\w])" + _alt([q for q in _QUALIFIERS if q[0].isalpha()], ignore_case=True)
    + r"\s+|" + _alt([q for q in _QUALIFIERS if not q[0].isalpha()]) + r"\s?)"
)
_CUR_PREFIX = _alt(CURRENCY_PREFIXES)
_CUR_SUFFIX = _alt(CURRENCY_SUFFIXES)
_SCALE_WORDS = {
    "thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12,
    "mn": 1e6, "mln": 1e6, "bn": 1e9, "tn": 1e12,
}
_SCALE_LETTERS = {"k": 1e3, "K": 1e3, "M": 1e6, "B": 1e9}
_SCALE_RE = (
    r"(?:\s?(?i:thousand|million|billion|trillion|mln|mn|bn|tn)(?![A-Za-z])"
    r"|(?:k|K|M|B)(?![A-Za-z0-9]))"
)
_UNIT_RE = (
    r"(?:" + _alt(UNITS_WORDS, ignore_case=True) + r"|" + _alt(UNITS_CASE_SENSITIVE) + r""
    # bare "in" = inch ONLY when it ends the value ("Screen size 6.1 in"), never "4 in the box"
    r"|in(?=[ \t]*(?:$|\n|[|,;)])))"
    r"(?![A-Za-z0-9])"
)
_RANGE_SEP = r"(?:\s*(?:–|—|-)\s*|\s+to\s+)"

AMOUNT_RE = re.compile(
    r"(?P<qual>" + _QUAL_RE + r")?"
    r"(?:(?P<between>(?i:between))\s+)?"
    r"(?:(?<![A-Za-z])(?P<cur>" + _CUR_PREFIX + r"))?\s?"
    r"(?P<num>" + _NUM_INNER + r")(?P<scale1>" + _SCALE_RE + r")?"
    r"(?:(?P<rsep>(?(between)(?:\s+and\s+|" + _RANGE_SEP + r")|" + _RANGE_SEP + r"))"
    r"(?P<cur2>" + _CUR_PREFIX + r")?\s?"
    r"(?P<num2>" + _NUM_INNER + r")(?P<scale2>" + _SCALE_RE + r")?)?"
    r"(?:(?:\s?-\s?|\s)?(?P<unit>" + _UNIT_RE + r"))?"
    r"(?:\s?(?P<cursuf>" + _CUR_SUFFIX + r")(?![A-Za-z]))?"
)
_NUM_START_GUARD = re.compile(r"[\d.,]$")

DIMS_RE = re.compile(
    r"(?<![\w.,])(?P<a>" + _NUM_INNER + r")\s?(?P<ua>" + _UNIT_RE + r")?\s*(?:x|×|by)\s*"
    r"(?P<b>" + _NUM_INNER + r")\s?(?P<ub>" + _UNIT_RE + r")?"
    r"(?:\s*(?:x|×|by)\s*(?P<c>" + _NUM_INNER + r")\s?(?P<uc>" + _UNIT_RE + r")?)?"
)

# ---------------------------------------------------------------------------
# Numbers
# ---------------------------------------------------------------------------

_EU_HINT = re.compile(r"\d\.\d{3},\d|(?<![\d.,])\d{1,3}(?:\.\d{3}){2,}(?![\d.])"
                      r"|(?<![\d,.])\d+,\d{1,2}(?![\d,])")
_EN_HINT = re.compile(r"\d,\d{3}\.\d|(?<![\d.,])\d{1,3}(?:,\d{3}){2,}(?![\d,])"
                      r"|(?<![\d.,])\d+\.\d{1,2}(?![\d.])")


def detect_number_locale(text: str) -> str | None:
    """Return ``"en"`` / ``"eu"`` when the text unambiguously uses one convention."""
    eu = bool(_EU_HINT.search(text))
    en = bool(_EN_HINT.search(text))
    if eu and not en:
        return "eu"
    if en and not eu:
        return "en"
    return None


@dataclass(frozen=True)
class ParsedNumber:
    value: float | None
    decimals: int  # number of decimal digits written (precision)
    trailing_zeros: int  # trailing zeros of the integer part (when no decimals)
    status: str
    reason: str | None = None


def parse_number(token: str, *, locale: str | None = None) -> ParsedNumber:
    """Parse a numeric token with locale-aware thousands/decimal separators."""
    t = token.strip().replace(" ", " ").replace(" ", " ")
    if " " in t:
        t = t.replace(" ", "")
        if "," in t and "." not in t:
            t = t.replace(",", ".")  # 1 000,5 -> eu decimal comma
    has_c, has_d = "," in t, "." in t
    ambiguous = False
    if has_c and has_d:
        if t.rfind(",") > t.rfind("."):  # 1.234,56
            int_part, dec_part = t.rsplit(",", 1)
            int_part = int_part.replace(".", "")
        else:  # 1,234.56
            int_part, dec_part = t.rsplit(".", 1)
            int_part = int_part.replace(",", "")
    elif has_c:
        groups = t.split(",")
        if len(groups) > 2 or (len(groups[1]) == 3 and locale != "eu"):
            int_part, dec_part = t.replace(",", ""), ""
        elif len(groups[1]) == 3:  # eu locale: "1,000" could still be thousands
            ambiguous = True
            int_part, dec_part = groups[0], groups[1]
        else:
            int_part, dec_part = groups
    elif has_d:
        groups = t.split(".")
        if len(groups) > 2:
            int_part, dec_part = t.replace(".", ""), ""
        elif len(groups[1]) == 3 and groups[0] != "0":
            if locale == "eu":
                int_part, dec_part = t.replace(".", ""), ""
            elif locale == "en":
                int_part, dec_part = groups
            else:
                ambiguous = True
                int_part, dec_part = groups
        else:
            int_part, dec_part = groups
    else:
        int_part, dec_part = t, ""
    if ambiguous:
        return ParsedNumber(None, 0, 0, "needs_review",
                            f"Ambiguous separator in '{token.strip()}' "
                            "(thousands separator or decimal point)")
    if not int_part.isdigit() or (dec_part and not dec_part.isdigit()):
        return ParsedNumber(None, 0, 0, "raw", f"Could not parse number '{token}'")
    value = float(f"{int_part}.{dec_part}") if dec_part else float(int_part)
    trailing = 0 if dec_part else len(int_part) - len(int_part.rstrip("0"))
    if int_part.strip("0") == "":
        trailing = 0
    return ParsedNumber(value, len(dec_part), trailing, "normalized")


def lookup_unit(token: str | None) -> UnitDef | None:
    if not token:
        return None
    token = token.strip()
    if token == "in":  # only reachable via the end-of-value rule in _UNIT_RE
        return UNITS_CASE_SENSITIVE["in."]
    if token in UNITS_CASE_SENSITIVE:
        return UNITS_CASE_SENSITIVE[token]
    return UNITS_WORDS.get(token.lower())


def _scale_of(token: str | None) -> float:
    if not token:
        return 1.0
    s = token.strip()
    if s in _SCALE_LETTERS:
        return _SCALE_LETTERS[s]
    return _SCALE_WORDS.get(s.lower(), 1.0)


def _currency_of(prefix: str | None, suffix: str | None) -> str | None:
    if prefix:
        return CURRENCY_PREFIXES.get(prefix.strip())
    if suffix:
        return CURRENCY_SUFFIXES.get(suffix.strip(), CURRENCY_SUFFIXES.get(suffix.strip().lower()))
    return None


def _amount_from_match(m: re.Match[str], *, locale: str | None,
                       attribute: str | None = None) -> NormalizedValue:
    raw = m.group(0).strip()
    qual_raw = (m.group("qual") or "").strip().lower()
    qualifier = _QUALIFIERS.get(qual_raw) if qual_raw else None
    is_range = m.group("num2") is not None
    if m.group("rsep") and m.group("rsep").strip().lower() == "and" and not m.group("between"):
        is_range = False  # "4 and 5" without "between" is a list, not a range
    n1 = parse_number(m.group("num"), locale=locale)
    n2 = parse_number(m.group("num2"), locale=locale) if is_range else None

    scale2 = _scale_of(m.group("scale2")) if is_range else 1.0
    scale1 = _scale_of(m.group("scale1"))
    if is_range and not m.group("scale1") and m.group("scale2"):
        scale1 = scale2  # "1.2-1.5 billion"
    if not is_range and m.group("scale2"):
        scale1 = _scale_of(m.group("scale2"))

    unit_tok = m.group("unit")
    currency = _currency_of(m.group("cur") or m.group("cur2"), m.group("cursuf"))
    udef = lookup_unit(unit_tok)
    # "pounds" after a number is mass unless the attribute is monetary.
    if unit_tok and unit_tok.lower() in ("pound", "pounds") and attribute in (
        "price", "revenue", "net_income"
    ):
        udef, currency = None, "GBP"
    details: dict[str, Any] = {"kind": "number", "qualifier": qualifier,
                               "unit_original": unit_tok or m.group("cur") or m.group("cursuf")}

    statuses = [n1.status] + ([n2.status] if n2 else [])
    if "needs_review" in statuses or "raw" in statuses:
        reason = n1.reason if n1.status != "normalized" else (n2.reason if n2 else None)
        status = "needs_review" if "needs_review" in statuses else "raw"
        return NormalizedValue("number", None, None, None, status, raw, reason, details)

    if currency:
        unit, dimension, factor = currency, "currency", 1.0
        if currency in AMBIGUOUS_CURRENCIES:
            details["currency_ambiguous"] = list(AMBIGUOUS_CURRENCIES[currency])
    elif udef:
        unit, dimension, factor = udef.canonical, udef.dimension, udef.factor
    else:
        unit, dimension, factor = None, "count", 1.0

    def scaled(p: ParsedNumber, scale: float) -> float:
        assert p.value is not None
        return p.value * scale * factor

    def half_unit(p: ParsedNumber, scale: float) -> float:
        # Precision implied by how the number is written.
        if p.decimals:
            return 0.5 * 10 ** (-p.decimals) * scale * factor
        if scale > 1.0:  # "5 million" -> written to the nearest million
            return 0.5 * scale * factor
        if qualifier == "approx" and p.trailing_zeros:
            return 0.5 * 10 ** p.trailing_zeros * factor
        return 0.0

    v1 = scaled(n1, scale1)
    rounding = half_unit(n1, scale1)
    if n2 is not None:
        v2 = scaled(n2, scale2 if m.group("scale2") else scale1)
        lo, hi = min(v1, v2), max(v1, v2)
        details.update(low=lo, high=hi, range=True, rounding_tolerance=max(
            rounding, half_unit(n2, scale2 if m.group("scale2") else scale1)))
        return NormalizedValue("number", f"{_fmt(lo)}–{_fmt(hi)}", unit, dimension,
                               "normalized", raw, None, details)
    lo = hi = v1
    if qualifier == "min":
        hi = float("inf")
    elif qualifier == "max":
        lo = float("-inf")
    details.update(low=lo, high=hi, range=False, rounding_tolerance=rounding)
    return NormalizedValue("number", v1, unit, dimension, "normalized", raw, None, details)


def _fmt(x: float) -> str:
    return f"{x:.10g}"


def _dims_from_match(m: re.Match[str], *, locale: str | None) -> NormalizedValue | None:
    raw = m.group(0).strip()
    nums = [m.group(k) for k in ("a", "b", "c") if m.group(k)]
    units = [m.group(k) for k in ("ua", "ub", "uc") if m.group(k)]
    if not units:
        return None
    defs = [lookup_unit(u) for u in units]
    if any(d is None or d.dimension != "length" for d in defs):
        return None
    final = defs[-1]
    assert final is not None
    comps: list[float] = []
    unit_for = {"a": m.group("ua"), "b": m.group("ub"), "c": m.group("uc")}
    for key, token in zip(("a", "b", "c"), nums):
        p = parse_number(token, locale=locale)
        if p.value is None:
            return NormalizedValue("text", None, None, "length", "needs_review", raw, p.reason,
                                   {"kind": "dims"})
        d = lookup_unit(unit_for[key]) or final
        comps.append(p.value * d.factor)
    mm = [round(c * 1000, 6) for c in comps]
    text = "x".join(_fmt(c) for c in mm) + " mm"
    return NormalizedValue("text", text, "mm", "length", "normalized", raw, None,
                           {"kind": "dims", "components_m": comps,
                            "unit_original": units[-1]})


def find_amounts(text: str, *, locale: str | None = None,
                 attribute: str | None = None) -> list[Mention]:
    """Find numeric amounts (with optional qualifier, currency, scale, unit, range)."""
    out: list[Mention] = []
    for m in DIMS_RE.finditer(text):
        nv = _dims_from_match(m, locale=locale)
        if nv is not None:
            out.append(Mention(m.start(), m.end(), m.group(0), "dims", nv))
    taken = [(x.start, x.end) for x in out]
    pos = 0
    while pos < len(text):
        m = AMOUNT_RE.search(text, pos)
        if not m:
            break
        start, end = m.start(), m.end()
        if m.group(0).strip() == "" or not m.group("num"):
            pos = end + 1
            continue
        num_start = m.start("num")
        # numbers glued to letters/digits (model names like "X100", "v2.1") are not amounts
        if num_start > 0 and (text[num_start - 1].isalnum() or text[num_start - 1] in "._"):
            pos = num_start + 1
            continue
        if any(not (end <= a or start >= b) for a, b in taken):
            pos = end
            continue
        # amounts glued to a following letter/digit ("5G", "4K", "X100b") are identifiers
        if end < len(text) and (text[end].isalnum() or text[end] == "_"):
            pos = end
            continue
        # strip trailing whitespace from the span
        raw = m.group(0)
        stripped = raw.rstrip()
        lead = len(raw) - len(raw.lstrip())
        start += lead
        end = start + len(stripped.strip())
        nv = _amount_from_match(m, locale=locale, attribute=attribute)
        out.append(Mention(start, end, text[start:end], "amount", nv))
        pos = m.end()
    out.sort(key=lambda x: x.start)
    return out


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------

MONTHS: dict[str, int] = {}
for _i, _name in enumerate(calendar.month_name):
    if _name:
        MONTHS[_name.lower()] = _i
        MONTHS[_name[:3].lower()] = _i
MONTHS["sept"] = 9
_MONTH_RE = r"(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")"
_ORD = r"(?:st|nd|rd|th)?"
_QUARTER_WORDS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "1st": 1, "2nd": 2,
                  "3rd": 3, "4th": 4}

#: "FY", "FY ", "FY'", "fiscal ", "fiscal year ", "financial year "
_FY = r"(?:FY\s?|(?:fiscal|financial)\s+(?:year\s+)?)'?"
_FY_NUM = r"(\d{4}|\d{2})"

_DATE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # fiscal periods first: they never map to calendar dates and must win overlaps
    # ("FY2025 Q3" is not calendar "2025 Q3")
    ("fiscal_span", re.compile(r"\b" + _FY + _FY_NUM + r"\s?[-/–]\s?" + _FY_NUM + r"(?![\d\w])",
                               re.IGNORECASE)),
    ("fiscal_quarter", re.compile(r"\bQ([1-4])\s*(?:of\s+)?" + _FY + _FY_NUM + r"(?!\d)",
                                  re.IGNORECASE)),
    ("fiscal_quarter_rev", re.compile(r"\b" + _FY + _FY_NUM + r"\s*[-/ ]?\s*Q([1-4])\b",
                                      re.IGNORECASE)),
    ("fiscal_quarter_mid", re.compile(r"\b(?:fiscal|financial)\s+Q([1-4])\s*(?:of\s+)?'?"
                                      + _FY_NUM + r"(?!\d)", re.IGNORECASE)),
    ("fiscal", re.compile(r"\b" + _FY + _FY_NUM + r"(?!\d)", re.IGNORECASE)),
    ("fiscal_rev", re.compile(r"(?<![\d.])((?:19|20)\d{2})\s+(?:fiscal|financial)\s+year\b",
                              re.IGNORECASE)),
    ("iso_day", re.compile(r"(?<![\d.])(\d{4})-(\d{1,2})-(\d{1,2})(?![\d])")),
    ("dmy", re.compile(r"(?<!\d)(\d{1,2})" + _ORD + r"\s+(?:of\s+)?(" + _MONTH_RE
                       + r")\.?,?\s+(\d{4})(?!\d)", re.IGNORECASE)),
    ("mdy", re.compile(r"\b(" + _MONTH_RE + r")\.?\s+(\d{1,2})" + _ORD + r",?\s+(\d{4})(?!\d)",
                       re.IGNORECASE)),
    ("numeric", re.compile(r"(?<![\d.])(\d{1,2})([/.\-])(\d{1,2})\2(\d{4})(?!\d)")),
    ("quarter", re.compile(r"\bQ([1-4])\s*[-/ ]?\s*(?:of\s+)?(\d{4})(?!\d)", re.IGNORECASE)),
    ("quarter_rev", re.compile(r"(?<!\d)(\d{4})\s*[-/ ]?\s*Q([1-4])\b", re.IGNORECASE)),
    ("quarter_words", re.compile(r"\b(?:the\s+)?(first|second|third|fourth|1st|2nd|3rd|4th)"
                                 r"\s+quarter\s+(?:of\s+)?(\d{4})(?!\d)", re.IGNORECASE)),
    ("half", re.compile(r"\bH([12])\s*[-/ ]?\s*(\d{4})(?!\d)", re.IGNORECASE)),
    ("half_words", re.compile(r"\b(?:the\s+)?(first|second)\s+half\s+(?:of\s+)?(\d{4})(?!\d)",
                              re.IGNORECASE)),
    ("my", re.compile(r"\b(" + _MONTH_RE + r")\.?,?\s+(?:of\s+)?(\d{4})(?!\d)", re.IGNORECASE)),
    ("iso_month", re.compile(r"(?<![\d.])(\d{4})-(\d{2})(?![\d-])")),
    ("fuzzy_year", re.compile(r"\b(early|mid|late|end of|beginning of|start of)[- ]"
                              r"((?:19|20)\d{2})(?!\d)", re.IGNORECASE)),
    ("year", re.compile(r"(?<![\d.,$€£#\w])((?:19|20)\d{2})(?![\d]|[.,]\d|\s?%)")),
]


def _iso(y: int, m: int, d: int) -> str:
    return f"{y:04d}-{m:02d}-{d:02d}"


def _month_end(y: int, m: int) -> int:
    return calendar.monthrange(y, m)[1]


def _valid_day(y: int, m: int, d: int) -> bool:
    try:
        date(y, m, d)
    except ValueError:
        return False
    return True


def _date_from(kind: str, g: tuple[str, ...], raw: str) -> NormalizedDate:
    bad = NormalizedDate(raw, None, None, None, None, "needs_review", f"Invalid date '{raw}'")
    if kind in ("iso_day", "dmy", "mdy"):
        if kind == "iso_day":
            y, mo, d = int(g[0]), int(g[1]), int(g[2])
        elif kind == "dmy":
            d, mo, y = int(g[0]), MONTHS[g[1].lower()], int(g[2])
        else:
            mo, d, y = MONTHS[g[0].lower()], int(g[1]), int(g[2])
        if not _valid_day(y, mo, d):
            return bad
        iso = _iso(y, mo, d)
        return NormalizedDate(raw, iso, "day", iso, iso)
    if kind == "numeric":
        a, b, y = int(g[0]), int(g[2]), int(g[3])
        if a > 12 and b <= 12:
            d, mo = a, b
        elif b > 12 and a <= 12:
            mo, d = a, b
        elif a == b:
            d = mo = a
        else:
            return NormalizedDate(raw, None, None, None, None, "needs_review",
                                  f"Ambiguous date '{raw}': day/month order cannot be "
                                  "determined")
        if not _valid_day(y, mo, d):
            return bad
        iso = _iso(y, mo, d)
        return NormalizedDate(raw, iso, "day", iso, iso)
    if kind in ("my", "iso_month"):
        if kind == "my":
            mo, y = MONTHS[g[0].lower()], int(g[1])
        else:
            y, mo = int(g[0]), int(g[1])
        if not 1 <= mo <= 12:
            return bad
        return NormalizedDate(raw, f"{y:04d}-{mo:02d}", "month", _iso(y, mo, 1),
                              _iso(y, mo, _month_end(y, mo)))
    if kind in ("quarter", "quarter_rev", "quarter_words"):
        if kind == "quarter":
            q, y = int(g[0]), int(g[1])
        elif kind == "quarter_rev":
            y, q = int(g[0]), int(g[1])
        else:
            q, y = _QUARTER_WORDS[g[0].lower()], int(g[1])
        m1, m3 = 3 * q - 2, 3 * q
        return NormalizedDate(raw, f"{y:04d}-Q{q}", "quarter", _iso(y, m1, 1),
                              _iso(y, m3, _month_end(y, m3)))
    if kind in ("half", "half_words"):
        h = int(g[0]) if kind == "half" else (1 if g[0].lower() == "first" else 2)
        y = int(g[1])
        m1, m6 = (1, 6) if h == 1 else (7, 12)
        return NormalizedDate(raw, f"{y:04d}-H{h}", "half", _iso(y, m1, 1),
                              _iso(y, m6, _month_end(y, m6)))
    if kind.startswith("fiscal"):
        # fiscal periods do not map to calendar dates without the organisation's FY
        # definition: a label is kept (FY2025, FY2025-Q3, FY2025/26), start/end stay None
        def year(tok: str) -> int:
            return int(tok) if len(tok) == 4 else 2000 + int(tok)
        if kind == "fiscal_span":
            y1, y2 = year(g[0]), year(g[1])
            if y2 != y1 + 1:
                return bad
            return NormalizedDate(raw, f"FY{y1:04d}/{y2 % 100:02d}", "fiscal_year", None, None)
        if kind in ("fiscal_quarter", "fiscal_quarter_mid"):
            q, y = int(g[0]), year(g[1])
            return NormalizedDate(raw, f"FY{y:04d}-Q{q}", "fiscal_quarter", None, None)
        if kind == "fiscal_quarter_rev":
            y, q = year(g[0]), int(g[1])
            return NormalizedDate(raw, f"FY{y:04d}-Q{q}", "fiscal_quarter", None, None)
        return NormalizedDate(raw, f"FY{year(g[0]):04d}", "fiscal_year", None, None)
    if kind == "fuzzy_year":
        y = int(g[1])
        return NormalizedDate(raw, f"{y:04d}", "year", _iso(y, 1, 1), _iso(y, 12, 31),
                              reason=f"Approximate period '{raw}'")
    if kind == "year":
        y = int(g[0])
        return NormalizedDate(raw, f"{y:04d}", "year", _iso(y, 1, 1), _iso(y, 12, 31))
    return bad


@dataclass(frozen=True)
class DateMention:
    start: int
    end: int
    raw: str
    kind: str
    date: NormalizedDate


def find_dates(text: str, *, include_bare_years: bool = True) -> list[DateMention]:
    """Find date expressions; longer / more specific matches win over overlaps."""
    found: list[DateMention] = []
    for kind, pat in _DATE_PATTERNS:
        if kind == "year" and not include_bare_years:
            continue
        for m in pat.finditer(text):
            s, e = m.start(), m.end()
            if any(not (e <= f.start or s >= f.end) for f in found):
                continue
            found.append(DateMention(s, e, m.group(0), kind,
                                     _date_from(kind, m.groups(), m.group(0))))
    found.sort(key=lambda x: x.start)
    return found


def _fullmatch_date(text: str) -> NormalizedDate | None:
    for kind, pat in _DATE_PATTERNS:
        m = pat.fullmatch(text) if kind != "year" else re.fullmatch(r"((?:19|20)\d{2})", text)
        if m:
            return _date_from(kind, m.groups(), text)
    return None


def normalize_date(raw: str) -> NormalizedDate:
    """Normalise a single date expression, preserving its precision."""
    text = raw.strip().rstrip(".")
    full = _fullmatch_date(text)
    if full is not None:
        return full
    # embedded single date (e.g. "on 10 April 2026")
    mentions = find_dates(text)
    if len(mentions) == 1:
        return mentions[0].date
    return NormalizedDate(text, None, None, None, None, "raw",
                          f"Unrecognised date expression '{text}'")


# ---------------------------------------------------------------------------
# Generic value normalisation
# ---------------------------------------------------------------------------


def normalize_text(raw: str) -> str:
    t = raw.casefold().replace("&", " and ")
    t = re.sub(r"[^\w\s]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return TEXT_SYNONYMS.get(t, t)


def normalize_boolean(raw: str) -> bool | None:
    t = raw.strip().strip(".").casefold()
    if t in BOOLEAN_TRUE:
        return True
    if t in BOOLEAN_FALSE:
        return False
    return None


def normalize_value(raw: str, *, value_type: str | None = None, attribute: str | None = None,
                    locale: str | None = None) -> NormalizedValue:
    """Normalise a standalone value string.

    ``value_type`` may force interpretation ("number" | "date" | "boolean" | "text");
    otherwise booleans, dates and amounts are tried in that order, then text.
    """
    text = raw.strip()
    if value_type in (None, "boolean"):
        b = normalize_boolean(text)
        if b is not None:
            return NormalizedValue("boolean", b, None, None, "normalized", text, None,
                                   {"kind": "boolean"})
        if value_type == "boolean":
            return NormalizedValue("boolean", None, None, None, "needs_review", text,
                                   f"Not a recognised boolean: '{text}'", {"kind": "boolean"})
    if value_type in (None, "date"):
        d = normalize_date(text) if value_type == "date" else _fullmatch_date(text.rstrip("."))
        if d is not None and (d.status != "raw" or value_type == "date"):
            return NormalizedValue("date", d.value, None, None,
                                   d.status if d.status != "raw" else "needs_review",
                                   text, d.reason, d.as_details())
    if value_type in (None, "number"):
        mentions = find_amounts(text, locale=locale, attribute=attribute)
        if mentions:
            mm = mentions[0]
            if mm.value.status != "normalized" or value_type == "number" or (
                mm.end - mm.start >= len(text) * 0.6
            ):
                return mm.value
        if value_type == "number":
            return NormalizedValue("number", None, None, None, "raw", text,
                                   f"No numeric value in '{text}'", {"kind": "number"})
    norm = normalize_text(text)
    return NormalizedValue("text", norm or None, None, None,
                           "normalized" if norm else "raw", text, None, {"kind": "text"})


_FISCAL_LABEL = re.compile(r"^FY(\d{4})(?:/(\d{2}))?(?:-Q([1-4]))?$")


def fiscal_period(label: str | None) -> tuple[int, bool, int | None] | None:
    """Parse a normalised fiscal label -> ``(year, is_span, quarter)``; None if not fiscal.

    Accepts the labels produced by :func:`normalize_date` (``FY2025``, ``FY2025-Q3``,
    ``FY2025/26``) or any raw fiscal expression ("fiscal 2025", "FY25").
    """
    if not label:
        return None
    m = _FISCAL_LABEL.match(label.strip())
    if m is None:
        d = normalize_date(label)
        if d.status != "normalized" or not (d.precision or "").startswith("fiscal") \
                or d.value is None:
            return None
        m = _FISCAL_LABEL.match(d.value)
        if m is None:
            return None
    return int(m.group(1)), m.group(2) is not None, int(m.group(3)) if m.group(3) else None


def is_fiscal_period(label: str | None) -> bool:
    return fiscal_period(label) is not None


def compare_fiscal(a: str, b: str) -> str:
    """``same`` / ``different`` / ``unknown`` for two fiscal labels.

    Labels in different conventions (single-year "FY2026" vs span "FY2025/26") cannot be
    related without the organisation's fiscal calendar -> ``unknown``.
    """
    fa, fb = fiscal_period(a), fiscal_period(b)
    if fa is None or fb is None:
        return "unknown"
    if fa[1] != fb[1]:
        return "unknown"
    if fa[0] != fb[0]:
        return "different"
    if fa[2] is not None and fb[2] is not None and fa[2] != fb[2]:
        return "different"
    return "same"


def date_interval(details: dict[str, Any]) -> tuple[date, date] | None:
    start, end = details.get("start"), details.get("end")
    if not start or not end:
        return None
    return date.fromisoformat(start), date.fromisoformat(end)
