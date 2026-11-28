"""Rule-based claim extraction (deterministic, no LLM).

One claim = one verifiable proposition: a (subject, attribute, value, context) tuple
backed by an ``evidence_excerpt`` that is an exact substring of the chunk text.

Handled structures:
* prose sentences: "<subject> weighs/costs/is priced at/has a <value> <attribute>",
  "<subject>'s <attribute> is <value>", "<attribute> of <subject> is <value>",
  "<subject> was released on <date>", compound sentences ("... weighs 4.8 kg and
  costs $499" -> two claims);
* spec lines ("Weight: 4.8 kg"), key-value bullet lists and table rows
  ("Weight | 4.8 kg" or multi-column tables with a header row);
* qualifiers: "As of <date>", "in <year>", "in <Region>", "(version X)", method and
  condition phrases, measure basis ("shipping weight" vs "weight").

Nothing is invented: if a date, unit, region or subject is not in the text it stays
unknown; ambiguous values are kept raw with ``normalization_status="needs_review"``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .config import EngineConfig
from .normalization import (
    DateMention,
    Mention,
    NormalizedValue,
    detect_number_locale,
    find_amounts,
    find_dates,
    normalize_boolean,
    normalize_text,
    normalize_value,
)
from .text_utils import (
    Span,
    contains_seq,
    entity_tokens,
    iter_lines,
    snake_case,
    split_sentences,
    topic_aliases,
)
from .types import CONTEXT_KEYS, ChunkInput, ClaimCandidate
from .vocabulary import (
    ATTRIBUTES,
    ATTRIBUTES_BY_NAME,
    DETERMINERS,
    GENERIC_HEADINGS,
    GENERIC_SUBJECT_HEADS,
    HEDGE_PATTERN,
    NEGATION_PATTERN,
    OBSERVER_WORDS,
    PRONOUNS,
    REGION_ADJECTIVES,
    REGIONS,
    UNIT_IMPLIED_ATTRIBUTE,
    AttributeDef,
)

# ---------------------------------------------------------------------------
# Confidence levels per extraction method
# ---------------------------------------------------------------------------

CONF_STRUCTURED = 0.9
CONF_LEFT_CUE = 0.85
CONF_RIGHT_NOUN = 0.8
CONF_CARRYOVER = 0.75
CONF_TEXT_PATTERN = 0.8
CONF_UNIT_IMPLIED = 0.65
CONF_STRUCTURED_GENERIC = 0.65
CONF_GENERIC = 0.5
CONF_GENERIC_UNITLESS = 0.45
HEDGE_FACTOR = 0.6

# ---------------------------------------------------------------------------
# Cue index
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Cue:
    phrase: str
    attribute: str
    kind: str  # noun | verb
    basis: str | None


def _build_cues() -> tuple[dict[str, _Cue], re.Pattern[str]]:
    cues: dict[str, _Cue] = {}
    for a in ATTRIBUTES:
        for v in a.verbs:
            cues.setdefault(v.lower(), _Cue(v.lower(), a.name, "verb", a.basis.get(v)))
        for n in a.nouns:
            cues.setdefault(n.lower(), _Cue(n.lower(), a.name, "noun", a.basis.get(n)))
    alt = "|".join(re.escape(p).replace(r"\ ", r"\s+")
                   for p in sorted(cues, key=lambda p: (-len(p), p)))
    return cues, re.compile(r"(?<![\w\-])(?:" + alt + r")(?![\w\-])", re.IGNORECASE)


_CUES, _CUE_RE = _build_cues()


def _cue_for(text: str) -> _Cue | None:
    return _CUES.get(re.sub(r"\s+", " ", text.lower()))


def _right_noun_regexes() -> list[tuple[re.Pattern[str], str]]:
    out: list[tuple[re.Pattern[str], str, int]] = []
    for a in ATTRIBUTES:
        for n in a.right_nouns:
            pat = re.compile(r"^[\s\-]*(?:(?!and\b|or\b|but\b|with\b)[\w\-]+[\s\-]+){0,2}?"
                             + re.escape(n).replace(r"\ ", r"\s+") + r"(?![\w])", re.IGNORECASE)
            out.append((pat, a.name, len(n)))
    out.sort(key=lambda t: -t[2])
    return [(p, n) for p, n, _ in out]


_RIGHT_NOUNS = _right_noun_regexes()

# ---------------------------------------------------------------------------
# Qualifier patterns
# ---------------------------------------------------------------------------

_REGION_CS = ["US", "U.S.", "USA", "U.S.A.", "EU", "UK", "U.K.", "APAC", "EMEA"]
_REGION_CI = sorted((r for r in REGIONS if r not in {"us", "eu", "uk", "usa", "u.s.", "u.k.",
                                                     "u.s.a.", "apac", "emea"}),
                    key=lambda r: (-len(r), r))
_REGION_ALT = ("(?:" + "|".join(re.escape(r) for r in sorted(_REGION_CS, key=len, reverse=True))
               + "|(?i:" + "|".join(re.escape(r).replace(r"\ ", r"\s+") for r in _REGION_CI)
               + "))")
_ADJ_CS = ["US", "U.S.", "EU", "UK"]
_ADJ_CI = [a for a in REGION_ADJECTIVES if a not in {"us", "u.s.", "eu", "uk"}]
_ADJ_ALT = ("(?:" + "|".join(re.escape(a) for a in _ADJ_CS) + "|(?i:"
            + "|".join(re.escape(a) for a in _ADJ_CI) + "))")

_GEO_PATTERNS = [
    re.compile(r"(?<![\w])(?i:in|across|throughout|within|for)\s+(?i:the\s+)?(?P<r>"
               + _REGION_ALT + r")(?![\w])(?:\s+(?i:market|region))?"),
    re.compile(r"\(\s*(?P<r>" + _REGION_ALT + r")(?:\s+(?i:only|market|version|model|price|"
               r"pricing))?\s*\)"),
    re.compile(r"(?<![\w.])(?P<r>" + _ADJ_ALT + r")(?=\s+(?i:retail\s+price|list\s+price|price|"
               r"pricing|market|version|model|launch|release|edition|variant|customers|buyers|"
               r"msrp)\b)"),
]

_VERSION_PATTERNS = [
    re.compile(r"\((?i:version|ver\.|revision|rev\.?|edition|gen(?:eration)?|variant|model)\s+"
               r"(?P<v>[\w.\-]+(?:\s[\w.\-]+)?)\)"),
    re.compile(r"\((?P<v>(?:19|20)\d{2})\s+(?i:model|edition|version)\)"),
    re.compile(r"(?<![\w])(?i:the\s+)?(?P<v>(?:19|20)\d{2})\s+(?i:model\s+year|model|edition)\b"),
    re.compile(r"(?<![\w])(?i:version|revision|rev\.|firmware|software\s+version)\s+"
               r"(?P<v>v?\d[\w.\-]*|[A-Z][\w.\-]*)"),
    re.compile(r"(?<![\w])(?P<v>\d+(?:st|nd|rd|th))[- ](?i:gen(?:eration)?)\b"),
    re.compile(r"(?<![\w.])(?P<v>v\d+(?:\.\d+)*)(?![\w.])"),
]

_CONDITION_PATTERNS = [
    re.compile(r"(?<![\w])(?i:under)\s+(?P<c>(?:[\w\-]+\s+){0,3}?(?i:load|conditions|use|usage|"
               r"testing|stress))\b"),
    re.compile(r"(?<![\w])(?i:in|with)\s+(?P<c>[\w\-]+(?:\s+[\w\-]+)?)\s+(?i:mode)\b"),
    re.compile(r"(?<![\w])(?i:at)\s+(?P<c>-?\d+(?:\.\d+)?\s?°\s?[CF])"),
    re.compile(r"(?<![\w])(?i:with)\s+(?P<c>(?:the\s+)?(?:[\w\-]+\s+){0,2}?(?i:keyboard|case|"
               r"stand|cover|charger|accessories|attachment|battery\s+pack))\s+"
               r"(?i:attached|included|installed|on)\b"),
]

_METHOD_PATTERNS = [
    re.compile(r"(?<![\w])(?P<m>EPA|WLTP|NEDC|CLTC|JC08|JIS|IEC\s?\d+|ISO\s?\d+)(?![\w])"),
    re.compile(r"(?<![\w])(?i:measured|tested|calculated|estimated|rated)\s+(?i:using|with|by|"
               r"under|per|according\s+to)\s+(?P<m>(?:the\s+)?[\w\-]+(?:\s+[\w\-]+){0,2})"),
    re.compile(r"\((?P<m>(?i:estimated|est\.|estimate|projected|forecast|preliminary))\)"),
]

_DATE_LEFT_CUE = re.compile(
    r"(?P<cue>" + "|".join(
        re.escape(p).replace(r"\ ", r"\s+")
        for p in sorted((c.phrase for c in _CUES.values()
                         if ATTRIBUTES_BY_NAME[c.attribute].value_type == "date"),
                        key=lambda p: (-len(p), p))) + r")"
    r"(?:\s+(?:officially|first|globally|initially|worldwide|publicly))?"
    # object must really be capitalised: (?-i:...) stops IGNORECASE turning "on"/"in" into a name
    r"(?P<obj>\s+(?:the\s+|its\s+|their\s+)?(?-i:[A-Z])[\w\-]*(?:\s+(?-i:[A-Z0-9])[\w\-]*){0,4})?"
    r"\s*(?:(?:is|was|of|:|-|on|in|at|from|since|during|by)\s*)*(?:the\s+)?$",
    re.IGNORECASE,
)
_DATE_AFTER_ACTIVE = re.compile(
    r"^\s*,\s*(?P<org>[^,]+?)\s+(?:released|launched|unveiled|introduced|debuted|announced)\s+"
    r"(?:the\s+|its\s+|their\s+)?(?P<obj>[A-Z][\w\-]*(?:\s+[A-Z0-9][\w\-]*){0,4})"
)
_PERIOD_FROM = re.compile(r"(?i:as\s+of|as\s+at|since|starting|effective)\s*(?:the\s+end\s+of\s+)?"
                          r"(?:the\s+)?$")
_PERIOD_IN = re.compile(r"(?i:in|during|for|throughout|over)\s+(?:the\s+)?"
                        r"(?:(?:fiscal|calendar|financial)\s+(?:year\s+)?|year\s+)?$")
_PERIOD_TO = re.compile(r"(?i:until|through|till|up\s+to)\s*$")
_PERIOD_PAREN = re.compile(r"\(\s*(?:est\.?\s*)?$")
_PERIOD_NOUN_AFTER = re.compile(r"^\s*(?:est\.?\s*\)|\)|(?:figures?|data|estimates?|census|"
                                r"report|results)\b)", re.IGNORECASE)

_CLAUSE_SEP = re.compile(r";|,?\s+(?:and|but|while|whereas)\s+|,\s+|\s+[—–]\s+")

_TEXT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("headquarters", re.compile(
        r"(?:is\s+|are\s+)?(?:headquartered|based)\s+in\s+(?P<val>[A-Z][\w.\-]*"
        r"(?:(?:,\s*|\s+)[A-Z][\w.\-]*){0,3})")),
    ("headquarters", re.compile(
        r"(?i:headquarters|head\s+office|hq)\s+(?:is|are)\s+(?:located\s+)?in\s+"
        r"(?P<val>[A-Z][\w.\-]*(?:(?:,\s*|\s+)[A-Z][\w.\-]*){0,3})")),
    ("ceo", re.compile(
        r"(?i:ceo|chief\s+executive(?:\s+officer)?)\s+(?:(?i:of)\s+[^,]+?\s+)?(?:is|was)\s+"
        r"(?P<val>[A-Z][\w.\-']*(?:\s+[A-Z][\w.\-']*){0,3})")),
    ("ceo", re.compile(r"(?:is|are)\s+led\s+by\s+(?:(?i:ceo|chief\s+executive)\s+)?"
                       r"(?P<val>[A-Z][\w.\-']*(?:\s+[A-Z][\w.\-']*){0,3})")),
    ("processor", re.compile(
        r"(?:is\s+|are\s+)?powered\s+by\s+(?:an?\s+|the\s+)?(?P<val>[A-Z][\w\-]*"
        r"(?:\s+[A-Z0-9][\w\-]*){0,4})")),
]
_LEAD_STOP = frozenset({"and", "but", "while", "whereas", "meanwhile", "however", "also",
                        "then", "so", "both", "plus", "additionally", "moreover", "overall"})
_TRAIL_STOP = frozenset({
    "is", "was", "are", "were", "has", "have", "had", "will", "would", "be", "been", "being",
    "currently", "now", "also", "officially", "only", "just", "still", "a", "an", "the", "of",
    "at", "with", "that", "which", "for", "to", "reportedly", "comes", "come", "offers",
    "offer", "features", "feature", "packs", "includes", "include", "boasts", "sports",
    "ships", "carries", "uses", "gets", "provides", "measured", "rated", "listed", "quoted",
    "nominally", "total", "totals", "totaled", "totalled", "reached", "reaches", "stands",
    "stood", "sits", "retails", "sells", "starts", "priced", "roughly", "approximately",
    "nearly", "over", "more", "than", "up", "under", "less", "some", "estimated", "about",
    "around", "almost", "having", "get", "got", "contains", "holds", "houses", "its",
    "their", "in", "on", "by", "from", "as", "equipped", "fitted", "standard",
    "shipping", "boasting", "featuring", "offering", "packing", "putting", "puts",
    "claims", "claimed", "advertised", "advertises", "lists", "quotes", "says", "said",
    "may", "might", "could", "should", "can", "expected", "likely", "set", "supposedly",
    "allegedly", "apparently", "does", "did", "do", "not", "never",
    "reported", "reports", "posted", "posts", "recorded", "records", "booked", "achieved",
    "announced", "delivered", "generated", "generates", "earned", "earns", "saw", "sees",
})
_RELATIVE_START = re.compile(r"^\s*(?:which|that|who|according\s+to|per|as\s+per)\b", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Internal draft representation
# ---------------------------------------------------------------------------


@dataclass
class _Qualifier:
    start: int
    end: int
    key: str
    value: str
    valid_from: str | None = None
    valid_to: str | None = None


@dataclass
class _Draft:
    subject: str
    attribute: str
    value_original: str
    nv: NormalizedValue
    excerpt_start: int
    excerpt_end: int
    method: str
    confidence: float
    context: dict[str, str | None] = field(default_factory=lambda: dict.fromkeys(CONTEXT_KEYS))
    valid_from: str | None = None
    valid_to: str | None = None
    status: str = "extracted"
    notes: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Ctx:
    chunk: ChunkInput
    topic: str
    aliases: list[str]
    locale: str | None
    heading_subject: str
    config: EngineConfig


# ---------------------------------------------------------------------------
# Subject resolution
# ---------------------------------------------------------------------------

_WORD = re.compile(r"[A-Za-z0-9À-ɏ][\w\-À-ɏ]*")


def _clean_phrase(text: str) -> str:
    """Strip leading conjunctions and trailing verbs/function words from a phrase."""
    t = re.sub(r"[\"“”()\[\]]", " ", text)
    t = re.sub(r"'s\b|’s\b", "", t)
    words = _WORD.findall(t)
    while words and words[0].lower() in _LEAD_STOP:
        words = words[1:]
    changed = True
    while changed:
        changed = False
        while words and words[-1].lower() in _TRAIL_STOP:
            words, changed = words[:-1], True
        # trailing verb cue ("Globex generated" + "revenue of ...")
        for n in (3, 2, 1):
            if len(words) > n:
                c = _cue_for(" ".join(words[-n:]))
                if c is not None and c.kind == "verb":
                    words, changed = words[:-n], True
                    break
    return " ".join(words)


def resolve_subject(raw: str | None, *, topic: str, aliases: list[str] | None = None,
                    default: str | None = None) -> tuple[str, bool]:
    """Resolve a raw subject phrase to an entity name.

    Returns ``(subject, explicit)``. Pronouns, generic heads ("the device") and aliases
    of the topic resolve to the topic (or ``default`` -- e.g. the section heading entity).
    A topic alias followed by extra tokens ("Model X Pro") is a *different* entity.
    """
    fallback = default or topic
    aliases = aliases if aliases is not None else topic_aliases(topic)
    if not raw:
        return fallback, False
    phrase = _clean_phrase(raw)
    words = _WORD.findall(phrase)
    if not words:
        return fallback, False
    low = [w.lower() for w in words]
    if low[-1] in PRONOUNS or low[-1] in OBSERVER_WORDS or all(
            w in PRONOUNS or w in GENERIC_SUBJECT_HEADS or
                                  w in ("the", "a", "an", "this", "that", "our", "their")
                                  for w in low):
        return fallback, False
    toks = entity_tokens(" ".join(words))
    if not toks:
        return fallback, False
    for alias in sorted(aliases, key=lambda a: -len(a)):
        at = alias.split()
        idx = contains_seq(toks, at)
        if idx < 0:
            continue
        extra = toks[idx + len(at):]
        extra = [t for t in extra if t not in GENERIC_SUBJECT_HEADS]
        if not extra:
            return topic, True
        # variant of the topic entity ("Model X Pro"): canonicalise as topic + variant
        # tokens so "Acme Model X Pro" and "Model X Pro" are the same entity.
        orig = entity_tokens_original(words)
        variant = orig[idx + len(at):]
        return f"{topic} {' '.join(variant)}", True
    has_proper = any(w[0].isupper() or any(ch.isdigit() for ch in w) for w in words)
    if has_proper:
        trimmed = words[-6:]
        # drop leading lowercase words before the proper noun ("reviewers said Acme")
        while trimmed and not (trimmed[0][0].isupper() or trimmed[0][0].isdigit()):
            trimmed = trimmed[1:]
        return " ".join(trimmed), True
    if len(words) <= 3:
        return " ".join(w for w in words if w.lower() not in ("the", "a", "an")), True
    return fallback, False


def entity_tokens_original(words: list[str]) -> list[str]:
    """Original-case words aligned with :func:`entity_tokens` (determiners removed)."""
    out: list[str] = []
    for w in words:
        out.extend(re.findall(r"[A-Za-z0-9À-ɏ]+", w))
    while out and out[0].lower() in DETERMINERS:
        out = out[1:]
    return out


def _heading_subject(heading: str | None, topic: str, aliases: list[str]) -> str:
    if not heading:
        return topic
    h = heading.strip().strip("#").strip()
    words = _WORD.findall(h)
    while words and (words[-1].lower() in GENERIC_HEADINGS or words[-1].lower() in
                     {"specs", "specifications", "pricing", "overview", "details", "and",
                      "review", "data", "facts", "comparison", "info", "information"}):
        words = words[:-1]
    if not words or " ".join(words).lower() in GENERIC_HEADINGS:
        return topic
    toks = entity_tokens(" ".join(words))
    if any(contains_seq(toks, a.split()) >= 0 for a in aliases):
        subj, _ = resolve_subject(" ".join(words), topic=topic, aliases=aliases)
        return subj
    return topic


# ---------------------------------------------------------------------------
# Qualifier extraction
# ---------------------------------------------------------------------------


def _region_value(raw: str) -> str:
    key = re.sub(r"\s+", " ", raw.strip()).lower()
    return REGIONS.get(key) or REGION_ADJECTIVES.get(key) or raw.strip()


def _find_qualifiers(text: str, masked: list[tuple[int, int]]) -> list[_Qualifier]:
    out: list[_Qualifier] = []

    def free(s: int, e: int) -> bool:
        return all(e <= a or s >= b for a, b in masked) and all(
            e <= q.start or s >= q.end for q in out)

    for pat in _VERSION_PATTERNS:
        for m in pat.finditer(text):
            if free(m.start(), m.end()):
                v = m.group("v").strip().lower()
                out.append(_Qualifier(m.start(), m.end(), "version", v))
    for pat in _GEO_PATTERNS:
        for m in pat.finditer(text):
            if free(m.start(), m.end()):
                out.append(_Qualifier(m.start(), m.end(), "geography", _region_value(m.group("r"))))
    for pat in _METHOD_PATTERNS:
        for m in pat.finditer(text):
            if free(m.start(), m.end()):
                v = m.group("m").strip().lower().rstrip(".")
                v = "estimate" if v in ("est", "estimated", "estimate") else v
                out.append(_Qualifier(m.start(), m.end(), "method", v))
    for pat in _CONDITION_PATTERNS:
        for m in pat.finditer(text):
            if free(m.start(), m.end()):
                out.append(_Qualifier(m.start(), m.end(), "condition",
                                      re.sub(r"\s+", " ", m.group("c").strip().lower())))
    return out


def _period_qualifier(text: str, dm: DateMention) -> _Qualifier | None:
    left = text[:dm.start]
    right = text[dm.end:]
    d = dm.date
    if d.status != "normalized" or d.value is None:
        return None
    m = _PERIOD_FROM.search(left)
    if m:
        return _Qualifier(m.start(), dm.end, "period", d.value, valid_from=d.value)
    m = _PERIOD_TO.search(left)
    if m:
        return _Qualifier(m.start(), dm.end, "period", d.value, valid_to=d.value)
    m = _PERIOD_IN.search(left)
    if m:
        return _Qualifier(m.start(), dm.end, "period", d.value, valid_from=d.value,
                          valid_to=d.value)
    # "the 2024 revenue", "2025 population": a date directly before an attribute noun
    na = _CUE_RE.match(right.lstrip()) if right[:1].isspace() else None
    na_cue = _cue_for(na.group(0)) if na else None
    if _PERIOD_PAREN.search(left) or _PERIOD_NOUN_AFTER.match(right) or (
        na_cue is not None and na_cue.kind == "noun"
    ):
        return _Qualifier(dm.start, dm.end, "period", d.value, valid_from=d.value,
                          valid_to=d.value)
    return None


# ---------------------------------------------------------------------------
# Attribute detection helpers
# ---------------------------------------------------------------------------


def _dimension_fits(attr: AttributeDef, nv: NormalizedValue) -> bool:
    if attr.value_type != "number" and attr.name != "dimensions":
        return False
    kind = nv.details.get("kind")
    if attr.name == "dimensions":
        return kind == "dims"
    if kind == "dims":
        return False
    if nv.status != "normalized" or nv.dimension is None:
        # ambiguous value: accept if the attribute could plausibly take any unit
        return True
    return not attr.dimensions or nv.dimension in attr.dimensions


def _mask(text: str, spans: list[tuple[int, int]], base: int = 0) -> str:
    chars = list(text)
    for s, e in spans:
        for i in range(max(s - base, 0), min(e - base, len(chars))):
            chars[i] = " "
    return "".join(chars)


@dataclass
class _CueHit:
    cue: _Cue
    start: int
    end: int


def _left_cues(local: str) -> list[_CueHit]:
    hits = []
    for m in _CUE_RE.finditer(local):
        c = _cue_for(m.group(0))
        if c:
            hits.append(_CueHit(c, m.start(), m.end()))
    return hits


def _choose_left_cue(local: str, nv: NormalizedValue, *,
                     allow_separated: bool = False) -> _CueHit | None:
    """Nearest compatible attribute cue to the left of a value.

    Cues separated from the value by a clause boundary ("8 GB of RAM and 256 GB ...")
    are only used when ``allow_separated`` (i.e. no right-hand noun names the value).
    """
    hits = _left_cues(local)
    if not allow_separated:
        hits = [h for h in hits if not _CLAUSE_SEP.search(local[h.end:])]
    if not hits:
        return None
    ordered = sorted(hits, key=lambda h: (-h.end, -(h.end - h.start)))
    nearest = ordered[0]
    if nearest.cue.kind == "verb":
        # "The display measures 6.1 inches": the noun subject names the attribute
        for h in ordered[1:]:
            if h.cue.kind != "noun":
                continue
            between = local[h.end:nearest.start]
            if _CLAUSE_SEP.search(between):
                break
            if _dimension_fits(ATTRIBUTES_BY_NAME[h.cue.attribute], nv):
                return h
            break
    for h in ordered:
        if _dimension_fits(ATTRIBUTES_BY_NAME[h.cue.attribute], nv):
            between = local[h.end:]
            # a cue separated from the value by another clause is not about this value
            if h is not nearest and _CLAUSE_SEP.search(between) and h.cue.kind == "verb":
                continue
            return h
    return None


def _right_noun(right: str, nv: NormalizedValue) -> str | None:
    found: list[str] = []
    for pat, name in _RIGHT_NOUNS:
        if pat.match(right) and _dimension_fits(ATTRIBUTES_BY_NAME[name], nv):
            if name not in found:
                found.append(name)
    if not found:
        return None
    # "people" is shared by population/employee_count: ambiguous without a left cue
    if len(found) > 1 and re.match(r"^[\s\-]*(?:[\w\-]+[\s\-]+){0,2}?people\b", right,
                                   re.IGNORECASE):
        return None
    return found[0]


_GENERIC_NP = re.compile(
    r"(?P<np>[A-Za-z][\w\-'’]*(?:\s+[A-Za-z][\w\-'’]*){0,5})\s+"
    r"(?:is|was|are|were|of|stands\s+at|totals|totaled|totalled|measures|equals|reached|"
    r"comes\s+to|amounts\s+to)\s*$"
)


def _generic_attribute(local: str, ctx: _Ctx) -> tuple[str, str | None] | None:
    m = _GENERIC_NP.search(local)
    if not m:
        return None
    np = m.group("np").strip()
    subj_raw: str | None = None
    pm = re.match(r"^(?P<s>.+?)(?:'s|’s)\s+(?P<a>.+)$", np)
    if pm:
        subj_raw, attr_text = pm.group("s"), pm.group("a")
    else:
        attr_text = np
        toks = entity_tokens(np)
        for alias in ctx.aliases:
            idx = contains_seq(toks, alias.split())
            if idx >= 0:
                attr_text = " ".join(toks[idx + len(alias.split()):])
                subj_raw = alias
                break
    words = [w for w in _WORD.findall(attr_text)
             if w.lower() not in PRONOUNS and w.lower() not in ("the", "a", "an", "this")]
    words = words[-4:]
    if not words or all(w.lower() in _TRAIL_STOP or w.lower() in GENERIC_SUBJECT_HEADS
                        for w in words):
        return None
    return snake_case(" ".join(words)), subj_raw


# ---------------------------------------------------------------------------
# Context assembly
# ---------------------------------------------------------------------------


def _clause_index(text: str, pos: int, seps: list[tuple[int, int]]) -> int:
    return sum(1 for s, _ in seps if s < pos)


def _clause_separators(text: str, protected: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out = []
    for m in _CLAUSE_SEP.finditer(text):
        if all(m.end() <= a or m.start() >= b for a, b in protected):
            out.append((m.start(), m.end()))
    return out


def _assign_qualifiers(drafts_pos: list[tuple[_Draft, int]], quals: list[_Qualifier],
                       text: str, seps: list[tuple[int, int]]) -> None:
    if not drafts_pos:
        return
    value_clauses = {_clause_index(text, p, seps) for _, p in drafts_pos}
    first_pos = min(p for _, p in drafts_pos)
    sentence_level: list[_Qualifier] = []
    per_clause: dict[int, list[_Qualifier]] = {}
    for q in quals:
        c = _clause_index(text, q.start, seps)
        if c in value_clauses:
            per_clause.setdefault(c, []).append(q)
        elif q.start < first_pos:
            sentence_level.append(q)
        else:
            prev = [vc for vc in value_clauses if vc < c]
            target = max(prev) if prev else min(value_clauses)
            per_clause.setdefault(target, []).append(q)
    for d, p in drafts_pos:
        c = _clause_index(text, p, seps)
        own = per_clause.get(c, [])
        for q in sentence_level + own:  # own qualifiers override sentence-level ones
            _apply_qualifier(d, q)


def _apply_qualifier(d: _Draft, q: _Qualifier) -> None:
    if q.key == "period":
        if d.attribute in ("release_date", "founding_date") and d.nv.value_type == "date":
            return
        d.context["period"] = q.value
        d.valid_from = q.valid_from
        d.valid_to = q.valid_to
    else:
        d.context[q.key] = q.value


# ---------------------------------------------------------------------------
# Sentence extraction
# ---------------------------------------------------------------------------


def _extract_sentence(sent: Span, ctx: _Ctx, *, fixed_attribute: str | None = None,
                      fixed_subject: str | None = None, base_method: str = "sentence",
                      base_context: dict[str, str | None] | None = None,
                      text_override: str | None = None,
                      excerpt_span: tuple[int, int] | None = None) -> list[_Draft]:
    """Extract drafts from one sentence (or the value part of a spec line).

    ``sent.start`` is the offset of ``sent.text`` inside the chunk text.
    """
    text = text_override if text_override is not None else sent.text
    ex_s, ex_e = excerpt_span or (sent.start, sent.end)
    hedged = bool(HEDGE_PATTERN.search(text))
    drafts: list[_Draft] = []
    masked: list[tuple[int, int]] = []
    subjects_default = fixed_subject or ctx.heading_subject

    def new_draft(subject: str, attribute: str, raw: str, nv: NormalizedValue, method: str,
                  conf: float) -> _Draft:
        d = _Draft(subject, attribute, raw, nv, ex_s, ex_e, method, conf)
        if base_context:
            for k, v in base_context.items():
                if v is not None:
                    d.context[k] = v
        return d

    # --- text-valued patterns -------------------------------------------------
    if fixed_attribute is None:
        for attr, pat in _TEXT_PATTERNS:
            for m in pat.finditer(text):
                if any(not (m.end() <= a or m.start() >= b) for a, b in masked):
                    continue
                val = m.group("val").strip().rstrip(".,")
                subj, _ = resolve_subject(_subject_text(text[:m.start()]), topic=ctx.topic,
                                          aliases=ctx.aliases, default=subjects_default)
                nv = NormalizedValue("text", normalize_text(val), None, None, "normalized",
                                     val, None, {"kind": "text"})
                d = new_draft(subj, attr, val, nv, "pattern:text", CONF_TEXT_PATTERN)
                drafts.append(d)
                masked.append((m.start(), m.end()))

    # --- dates: values after date cues, otherwise temporal qualifiers --------
    quals: list[_Qualifier] = []
    date_drafts: list[tuple[_Draft, int]] = []
    dates = [dm for dm in find_dates(text)
             if all(dm.end <= a or dm.start >= b for a, b in masked)]
    version_spans = [(m.start(), m.end()) for pat in _VERSION_PATTERNS for m in pat.finditer(text)]
    dates = [dm for dm in dates
             if all(dm.end <= a or dm.start >= b for a, b in version_spans)]
    prev_date_end = 0
    for dm in dates:
        left = _mask(text, masked + [(q.start, q.end) for q in quals])[prev_date_end:dm.start]
        attr_name: str | None = None
        subj_raw: str | None = None
        conf = CONF_LEFT_CUE
        method = f"{base_method}:date_cue"
        if fixed_attribute and ATTRIBUTES_BY_NAME.get(fixed_attribute, None) is not None and \
                ATTRIBUTES_BY_NAME[fixed_attribute].value_type == "date":
            attr_name, conf, method = fixed_attribute, CONF_STRUCTURED, base_method
        elif fixed_attribute is None:
            m = _DATE_LEFT_CUE.search(left)
            if m and dm.kind != "fiscal":
                cue = _cue_for(m.group("cue"))
                if cue:
                    attr_name = cue.attribute
                    pre = left[:m.start()]
                    obj = m.group("obj")
                    passive = re.search(r"\b(?:was|were|is|are|been|be|will)\s*$", pre,
                                        re.IGNORECASE) or re.match(
                        r"(?:was|were|is|are|been|be|will)\b", m.group("cue"), re.IGNORECASE)
                    if obj and cue.kind == "verb" and not passive:
                        subj_raw = obj  # "Acme launched the Model X on ..."
                    else:
                        subj_raw = _subject_text(pre) or None
            if attr_name is None and dm.date.status == "normalized":
                m2 = _DATE_AFTER_ACTIVE.match(text[dm.end:])
                if m2 and re.search(r"(?i)\b(?:in|on)\s*$", left) and left.strip().lower() in (
                        "in", "on"):
                    attr_name, subj_raw = "release_date", m2.group("obj")
        if attr_name:
            subj, explicit = resolve_subject(subj_raw, topic=ctx.topic, aliases=ctx.aliases,
                                             default=subjects_default)
            if fixed_subject and not subj_raw:
                subj = fixed_subject
            nv = NormalizedValue("date", dm.date.value, None, None,
                                 "normalized" if dm.date.status == "normalized" else
                                 dm.date.status, dm.raw, dm.date.reason,
                                 dm.date.as_details())
            d = new_draft(subj, attr_name, dm.raw, nv, method, conf)
            drafts.append(d)
            date_drafts.append((d, dm.start))
            masked.append((dm.start, dm.end))
            prev_date_end = dm.end
            continue
        q = _period_qualifier(text, dm)
        if q is not None:
            quals.append(q)
        masked.append((dm.start, dm.end))
    masked.extend((q.start, q.end) for q in quals)

    # --- other qualifiers ----------------------------------------------------
    quals.extend(_find_qualifiers(text, masked))
    q_spans = [(q.start, q.end) for q in quals]

    # --- amounts -------------------------------------------------------------
    amounts: list[Mention] = [
        a for a in find_amounts(text, locale=ctx.locale, attribute=fixed_attribute)
        if all(a.end <= s or a.start >= e for s, e in masked + q_spans)
    ]
    amounts = _drop_alternates(text, amounts)
    view = _mask(text, masked + q_spans)

    amount_drafts: list[tuple[_Draft, int]] = []
    prev_end = 0
    prev: _Draft | None = None
    for am in amounts:
        local = view[prev_end:am.start]
        right_limit = min([a.start for a in amounts if a.start > am.start] + [len(text)])
        right = view[am.end:right_limit]
        nv = am.value
        attr_name = None
        subj_raw = None
        conf = CONF_LEFT_CUE
        method = f"{base_method}:cue"
        basis: str | None = None
        if fixed_attribute:
            attr_name, conf, method = fixed_attribute, CONF_STRUCTURED, base_method
            if not _dimension_fits(ATTRIBUTES_BY_NAME[fixed_attribute], nv) \
                    if fixed_attribute in ATTRIBUTES_BY_NAME else False:
                conf = 0.7
        else:
            hit = _choose_left_cue(local, nv)
            if hit is None and _right_noun(right, nv) is None:
                hit = _choose_left_cue(local, nv, allow_separated=True)
            if hit:
                attr_name, basis = hit.cue.attribute, hit.cue.basis
                pre = local[:hit.start]
                post = local[hit.end:]
                pm = re.match(r"^\s+(?:of|for)\s+(?P<s>.+?)\s*(?:is|was|are|were|stands\s+at|"
                              r"totals|totaled|reached|comes\s+to|amounts\s+to|:)?\s*$", post)
                if pm and _clean_phrase(pm.group("s")):
                    subj_raw = pm.group("s")
                else:
                    subj_raw = _subject_text(pre)
            if attr_name is None:
                rn = _right_noun(right, nv)
                if rn:
                    attr_name, conf, method = rn, CONF_RIGHT_NOUN, f"{base_method}:right_noun"
                    subj_raw = _subject_text(local)
            if attr_name is None and prev is not None and _is_carryover(local):
                if prev.nv.value_type == "number" and (
                    prev.nv.dimension == nv.dimension or prev.nv.dimension is None
                    or nv.dimension is None
                ):
                    attr_name, conf, method = prev.attribute, CONF_CARRYOVER, \
                        f"{base_method}:carryover"
                    basis = prev.context.get("measure_basis")
                    subj_raw = None
            if attr_name is None and nv.dimension in UNIT_IMPLIED_ATTRIBUTE:
                attr_name, conf, method = UNIT_IMPLIED_ATTRIBUTE[nv.dimension], \
                    CONF_UNIT_IMPLIED, f"{base_method}:unit_implied"
                subj_raw = _subject_text(local)
            if attr_name is None:
                g = _generic_attribute(local, ctx)
                if g:
                    attr_name, subj_raw = g
                    conf = CONF_GENERIC if nv.unit else CONF_GENERIC_UNITLESS
                    method = f"{base_method}:generic"
        if attr_name is None:
            prev_end = am.end
            continue
        if subj_raw is None and prev is not None and method.endswith("carryover"):
            subj = prev.subject
        elif fixed_subject is not None and not subj_raw:
            subj = fixed_subject
        else:
            subj, _ = resolve_subject(subj_raw, topic=ctx.topic, aliases=ctx.aliases,
                                      default=prev.subject if prev and not subj_raw
                                      else subjects_default)
        d = new_draft(subj, attr_name, am.raw, nv, method, conf)
        if basis:
            d.context["measure_basis"] = basis
        rb = _right_basis(right)
        if rb and attr_name == "weight":
            d.context["measure_basis"] = rb
        drafts.append(d)
        amount_drafts.append((d, am.start))
        prev_end = am.end
        prev = d

    # --- booleans ("supports X" / "does not support X") ----------------------
    if fixed_attribute is None and not amounts:
        for m in re.finditer(r"(?P<neg>\b(?:does\s+not|doesn't|do\s+not|don't|no\s+longer)\s+"
                             r"|\black(?:s)?\s+)?\bsupports?\s+(?P<feat>(?:[\w\-]+\s+){0,3}?"
                             r"[\w\-]+)(?=\s*(?:[.,;)]|$|\s+(?:and|but|while|or|via|with)\b))",
                             view, re.IGNORECASE):
            feat = m.group("feat")
            if not feat:
                continue
            subj, _ = resolve_subject(_subject_text(view[:m.start()]), topic=ctx.topic,
                                      aliases=ctx.aliases, default=subjects_default)
            val = not bool(m.group("neg"))
            raw = m.group(0).strip()
            nv = NormalizedValue("boolean", val, None, None, "normalized", raw, None,
                                 {"kind": "boolean"})
            d = new_draft(subj, snake_case(feat), raw, nv,
                          f"{base_method}:boolean", CONF_LEFT_CUE)
            d.notes["negation_is_value"] = True
            drafts.append(d)
            amount_drafts.append((d, m.start()))

    # --- qualifier assignment -----------------------------------------------
    protected = [(a.start, a.end) for a in amounts] + masked
    seps = _clause_separators(text, protected)
    _assign_qualifiers(amount_drafts + date_drafts, quals, text, seps)

    # --- status: hedging & negation -----------------------------------------
    for d, pos in amount_drafts + date_drafts:
        clause_no = _clause_index(text, pos, seps)
        bounds = [0] + [e for _, e in seps] + [len(text)]
        c_start = bounds[clause_no] if clause_no < len(bounds) else 0
        c_end = seps[clause_no][0] if clause_no < len(seps) else len(text)
        clause = view[c_start:c_end]
        if not d.notes.get("negation_is_value") and NEGATION_PATTERN.search(clause):
            d.status = "needs_review"
            d.confidence = round(d.confidence * HEDGE_FACTOR, 3)
            d.notes["review_reason"] = "Negated statement"
    for d in drafts:
        if hedged and d.status == "extracted":
            d.status = "needs_review"
            d.confidence = round(d.confidence * HEDGE_FACTOR, 3)
            d.notes["review_reason"] = "Hedged / speculative wording"
    return drafts


def _subject_text(pre: str) -> str:
    """Pick the phrase nearest to the cue that can name a subject.

    Returns "" when the cue directly follows a conjunction ("... and costs") so the
    caller inherits the previous subject.
    """
    pieces = re.split(r"([,;:]|\s+(?:and|but|while|whereas)\s+|\s[—–]\s)", pre)
    parts = pieces[0::2]
    seps = pieces[1::2]
    for idx in range(len(parts) - 1, -1, -1):
        part = parts[idx]
        if not _clean_phrase(part):
            sep_before = seps[idx - 1].strip() if idx >= 1 else ""
            if sep_before.isalpha():
                # nothing (or only function words) right after a conjunction -> inherit
                return ""
            continue
        if _RELATIVE_START.match(part):
            continue
        return _clean_phrase(part)
    return ""


def _is_carryover(local: str) -> bool:
    words = _WORD.findall(local)
    return len(words) <= 3 and all(
        w.lower() in {"and", "or", "but", "while", "whereas", "the", "a", "an", "it", "its",
                      "costs", "is", "was", "at", "for", "then", "vs", "versus", "compared",
                      "to", "with", "respectively", "rising", "falling", "from"}
        for w in words)


def _right_basis(right: str) -> str | None:
    if re.match(r"^\s*(?:\(?\s*)(?:when\s+)?(?:packed|boxed|packaged|in\s+(?:the|its)\s+"
                r"(?:box|packaging)|with\s+packaging|including\s+packaging|shipping)\b",
                right, re.IGNORECASE):
        return "package"
    return None


def _drop_alternates(text: str, amounts: list[Mention]) -> list[Mention]:
    """Drop parenthesised / slash alternates of the same quantity ("4.8 kg (10.6 lb)")."""
    out: list[Mention] = []
    for a in amounts:
        if out:
            p = out[-1]
            between = text[p.end:a.start]
            if (re.fullmatch(r"\s*[(\[/]\s*(?:approx\.?|about|~|or|ca\.)?\s*", between)
                    and p.value.dimension == a.value.dimension
                    and p.value.dimension not in (None, "currency", "count")):
                continue
        out.append(a)
    return out


# ---------------------------------------------------------------------------
# Structured lines (spec lines, tables)
# ---------------------------------------------------------------------------

_SPEC_LINE = re.compile(
    r"^\s*(?:[-*•·]\s*)?(?P<key>[A-Za-z][^:|]{0,60}?)\s*[:：]\s*(?P<val>\S.*?)\s*$"
)
_KEY_PAREN = re.compile(r"\((?P<q>[^)]{1,30})\)")
_KEY_VALUE_CELL = re.compile(
    r"^(?P<key>[A-Za-z][A-Za-z \-/()]*?)\s*[:=]?\s+(?P<val>(?:[$€£~≈<>]|"
    r"(?:about|approx\.?|over|under|up to)\s)?[\d].*)$", re.IGNORECASE)


@dataclass(frozen=True)
class _KeyInfo:
    attribute: str | None
    generic: bool
    subject_raw: str | None
    basis: str | None
    context: dict[str, str | None]
    unit_hint: str | None


def _parse_key(key: str, ctx: _Ctx) -> _KeyInfo:
    context: dict[str, str | None] = {}
    unit_hint: str | None = None
    basis: str | None = None
    for m in _KEY_PAREN.finditer(key):
        q = m.group("q").strip()
        ql = q.lower()
        if ql in REGIONS or q in ("US", "EU", "UK"):
            context["geography"] = _region_value(q)
        elif ql in ("shipping", "packaged", "package", "boxed", "gross"):
            basis = {"packaged": "package", "boxed": "package"}.get(ql, ql)
        elif ql in ("net", "product", "unit"):
            basis = "product"
        elif re.fullmatch(r"(?:version|revision|rev\.?|model)\s+\S+", ql):
            context["version"] = ql.split(None, 1)[1]
        elif ql in ("est.", "estimated", "estimate"):
            context["method"] = "estimate"
        else:
            unit_hint = q
    key_clean = _KEY_PAREN.sub(" ", key).strip()
    hits = _left_cues(key_clean)
    if hits:
        h = sorted(hits, key=lambda h: (-h.end, -(h.end - h.start)))[0]
        subject_raw = key_clean[:h.start].strip() or None
        return _KeyInfo(h.cue.attribute, False, subject_raw, basis or h.cue.basis, context,
                        unit_hint)
    words = _WORD.findall(key_clean)
    if not words or len(words) > 6:
        return _KeyInfo(None, True, None, basis, context, unit_hint)
    return _KeyInfo(snake_case(key_clean), True, None, basis, context, unit_hint)


def _structured_drafts(key: str, val: str, val_offset: int, line: Span, ctx: _Ctx,
                       subject_override: str | None, method: str) -> list[_Draft]:
    info = _parse_key(key, ctx)
    if info.attribute is None:
        return []
    subject = subject_override or ctx.heading_subject
    if info.subject_raw:
        subject, _ = resolve_subject(info.subject_raw, topic=ctx.topic, aliases=ctx.aliases,
                                     default=subject)
    base_context = dict(info.context)
    if info.basis:
        base_context["measure_basis"] = info.basis
    adef = ATTRIBUTES_BY_NAME.get(info.attribute)
    vtext = val
    if info.unit_hint and re.fullmatch(r"[\d.,\s]+", vtext.strip()):
        vtext = f"{vtext.strip()} {info.unit_hint}"
    if adef is not None and adef.value_type == "text" or (
        adef is None and not re.search(r"\d", val) and normalize_boolean(val) is None
    ):
        if adef is None:
            return []  # unknown key with free text -> not a verifiable structured claim
        raw = val.strip().rstrip(".")
        nv = NormalizedValue("text", normalize_text(raw), None, None, "normalized", raw, None,
                             {"kind": "text"})
        d = _Draft(subject, info.attribute, raw, nv, line.start, line.end, method,
                   CONF_STRUCTURED)
        d.context.update({k: v for k, v in base_context.items() if v is not None})
        return [d]
    b = normalize_boolean(val)
    if b is not None:
        # boolean spec values name a feature: the whole key is the attribute
        key_clean = _KEY_PAREN.sub(" ", key).strip()
        key_clean = re.sub(r"^(?:supports?|support\s+for|has|have|includes?)\s+", "",
                           key_clean, flags=re.IGNORECASE)
        attr = snake_case(key_clean)
        if not attr:
            return []
        nv = NormalizedValue("boolean", b, None, None, "normalized", val.strip(), None,
                             {"kind": "boolean"})
        d = _Draft(subject_override or ctx.heading_subject, attr, val.strip(), nv,
                   line.start, line.end, method, CONF_STRUCTURED)
        d.context.update({k: v for k, v in base_context.items() if v is not None})
        return [d]
    if vtext != val:
        # value with a unit taken from the key, e.g. "Weight (kg): 4.8"
        nv = normalize_value(vtext, value_type="number", attribute=info.attribute,
                             locale=ctx.locale)
        d = _Draft(subject, info.attribute, val.strip(), nv, line.start, line.end,
                   method + ":unit_from_key", CONF_STRUCTURED - 0.05)
        d.notes["unit_from_key"] = info.unit_hint
        d.context.update({k: v for k, v in base_context.items() if v is not None})
        return [d]
    fixed = info.attribute if (adef is not None) else None
    drafts = _extract_sentence(
        Span(val_offset, val_offset + len(val), val), ctx, fixed_attribute=fixed,
        fixed_subject=subject, base_method=method, base_context=base_context,
        excerpt_span=(line.start, line.end),
    )
    if adef is None:
        # unknown attribute key: accept numeric/date values with generic confidence
        if not drafts:
            nv = normalize_value(val, attribute=None, locale=ctx.locale)
            if nv.value_type in ("number", "date") and (nv.value is not None or
                                                        nv.status == "needs_review"):
                d = _Draft(subject, info.attribute, val.strip(), nv, line.start, line.end,
                           method + ":generic_key", CONF_STRUCTURED_GENERIC)
                d.context.update({k: v for k, v in base_context.items() if v is not None})
                drafts = [d]
        else:
            for d in drafts:
                d.attribute = info.attribute
                d.confidence = min(d.confidence, CONF_STRUCTURED_GENERIC)
    elif not drafts and adef.value_type in ("number", "date"):
        nv = normalize_value(val, value_type=adef.value_type, attribute=info.attribute,
                             locale=ctx.locale)
        if nv.status != "normalized" or nv.value is not None:
            d = _Draft(subject, info.attribute, val.strip(), nv, line.start, line.end, method,
                       CONF_STRUCTURED)
            d.context.update({k: v for k, v in base_context.items() if v is not None})
            drafts = [d]
    return drafts


def _split_cells(line: str, offset: int) -> list[Span]:
    cells: list[Span] = []
    pos = 0
    body = line
    for part in body.split("|"):
        s = part.strip()
        if s:
            lead = len(part) - len(part.lstrip())
            cells.append(Span(offset + pos + lead, offset + pos + lead + len(s), s))
        pos += len(part) + 1
    return cells


def _table_drafts(rows: list[Span], ctx: _Ctx) -> list[_Draft]:
    out: list[_Draft] = []
    parsed = []
    for r in rows:
        if re.fullmatch(r"[\s|:\-+=]+", r.text):
            continue  # separator row
        parsed.append((r, _split_cells(r.text, r.start)))
    if not parsed:
        return out
    first_cells = parsed[0][1]
    header: list[str] | None = None
    if len(first_cells) >= 2 and not any(re.search(r"\d", c.text) for c in first_cells[1:]) \
            and len(parsed) > 1:
        infos = [_parse_key(c.text, ctx) for c in first_cells[1:]]
        if any(i.attribute and not i.generic for i in infos):
            header = [c.text for c in first_cells]
    body = parsed[1:] if header else parsed
    for row, cells in body:
        if not header and re.search(r"\d", cells[0].text):
            # "Weight 4.8 kg | Price $499": every cell is a "key value" pair
            for cell in cells:
                m = _KEY_VALUE_CELL.match(cell.text)
                if m:
                    out.extend(_structured_drafts(m.group("key"), m.group("val"),
                                                  cell.start + m.start("val"), row, ctx, None,
                                                  "table"))
            continue
        if len(cells) < 2:
            continue
        if header and len(header) == len(cells) and len(cells) >= 2 and not (
            len(cells) == 2 and _parse_key(header[1], ctx).generic
        ):
            subj, _ = resolve_subject(cells[0].text, topic=ctx.topic, aliases=ctx.aliases,
                                      default=ctx.heading_subject)
            for h, cell in zip(header[1:], cells[1:]):
                out.extend(_structured_drafts(h, cell.text, cell.start, row, ctx, subj,
                                              "table"))
        elif len(cells) == 2:
            out.extend(_structured_drafts(cells[0].text, cells[1].text, cells[1].start, row,
                                          ctx, None, "table"))
    return out


def _is_heading(line: Span) -> bool:
    t = line.text.strip()
    if t.startswith("#"):
        return True
    if len(t) > 80 or t.endswith((".", ":", ";", ",", "!", "?")) or "|" in t or ":" in t:
        return False
    words = t.split()
    if not 1 <= len(words) <= 8:
        return False
    if find_amounts(t) or find_dates(t, include_bare_years=False):
        return False
    caps = sum(1 for w in words if w[0].isupper() or w[0].isdigit())
    return caps >= max(1, len(words) - 2)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def extract_claims(chunk: ChunkInput, *, topic: str, config: EngineConfig | None = None,
                   locale: str | None = None) -> list[ClaimCandidate]:
    """Extract claim candidates from one chunk. Deterministic; never invents values."""
    config = config or EngineConfig()
    aliases = topic_aliases(topic)
    loc = locale or detect_number_locale(chunk.text) or config.default_number_locale
    ctx = _Ctx(chunk, topic, aliases, loc, _heading_subject(chunk.section_title, topic, aliases),
               config)
    drafts: list[_Draft] = []
    lines = iter_lines(chunk.text)
    i = 0
    while i < len(lines):
        line = lines[i]
        if "|" in line.text and line.text.count("|") >= 1 and not _SPEC_LINE.match(line.text):
            block = [line]
            while i + 1 < len(lines) and "|" in lines[i + 1].text:
                i += 1
                block.append(lines[i])
            drafts.extend(_table_drafts(block, ctx))
            i += 1
            continue
        if _is_heading(line):
            ctx.heading_subject = _heading_subject(line.text, topic, aliases)
            i += 1
            continue
        m = _SPEC_LINE.match(line.text)
        if m and len(m.group("key").split()) <= 6 and not _looks_like_prose_key(m.group("key")):
            key, val = m.group("key"), m.group("val")
            drafts.extend(_structured_drafts(key, val, line.start + m.start("val"), line, ctx,
                                             None, "spec_line"))
            i += 1
            continue
        for sent in split_sentences(line.text, offset=line.start):
            drafts.extend(_extract_sentence(sent, ctx))
        i += 1
    return _finalize(drafts, chunk, config)


def _looks_like_prose_key(key: str) -> bool:
    k = key.strip().lower()
    return bool(re.match(r"^(?:as of|in|on|note|update|updated|source|according to)\b", k))


def _fmt_context(ctx: dict[str, str | None]) -> str:
    parts = [f"{k}: {v}" for k, v in ctx.items() if v]
    return f" ({'; '.join(parts)})" if parts else ""


def _finalize(drafts: list[_Draft], chunk: ChunkInput, config: EngineConfig
              ) -> list[ClaimCandidate]:
    out: list[ClaimCandidate] = []
    seen: set[tuple[Any, ...]] = set()
    drafts = sorted(drafts, key=lambda d: (d.excerpt_start, _value_pos(d, chunk)))
    for n, d in enumerate(drafts):
        excerpt = chunk.text[d.excerpt_start:d.excerpt_end]
        status = d.status
        # Invariant: evidence excerpt must be an exact substring of the chunk text and
        # must contain the original value text (or its key/value line).
        if not excerpt or excerpt not in chunk.text or (
            d.value_original and d.value_original not in excerpt
        ):
            status = "unsupported"
        key = (d.subject, d.attribute, d.value_original, repr(d.nv.value), d.nv.unit,
               tuple(sorted((k, v) for k, v in d.context.items() if v)), d.excerpt_start)
        if key in seen:
            continue
        seen.add(key)
        label = ATTRIBUTES_BY_NAME[d.attribute].label if d.attribute in ATTRIBUTES_BY_NAME \
            else d.attribute.replace("_", " ")
        claim_text = f"{d.subject} {label}: {d.value_original}{_fmt_context(d.context)}"
        details = dict(d.nv.details)
        if d.nv.reason:
            details["reason"] = d.nv.reason
        if d.nv.dimension:
            details["dimension"] = d.nv.dimension
        details.update(d.notes)
        out.append(ClaimCandidate(
            temp_id=f"{chunk.source_id}:{chunk.chunk_id}:{n}",
            subject=d.subject,
            attribute=d.attribute,
            value_original=d.value_original,
            value_normalized=d.nv.value if d.nv.status == "normalized" else None,
            unit=d.nv.unit,
            value_type=d.nv.value_type,  # type: ignore[arg-type]
            valid_from=d.valid_from,
            valid_to=d.valid_to,
            published_at=chunk.source_published_at,
            context={k: d.context.get(k) for k in CONTEXT_KEYS},
            claim_text=claim_text,
            evidence_excerpt=excerpt,
            chunk_id=chunk.chunk_id,
            source_id=chunk.source_id,
            snapshot_id=chunk.snapshot_id,
            page_number=chunk.page_number,
            extraction_method=f"rule:{d.method}",
            extraction_confidence=round(d.confidence, 3),
            extraction_status=status,  # type: ignore[arg-type]
            normalization_status=d.nv.status,  # type: ignore[arg-type]
            normalization_details=details,
        ))
    return out


def _value_pos(d: _Draft, chunk: ChunkInput) -> int:
    seg = chunk.text[d.excerpt_start:d.excerpt_end]
    idx = seg.find(d.value_original) if d.value_original else -1
    return max(idx, 0)
