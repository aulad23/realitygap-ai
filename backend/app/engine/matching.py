"""Claim matching: entity -> attribute -> context -> unit compatibility.

``match_claims`` decides whether two claims (from different sources) are comparable at
all. Value comparison and the temporal check happen in :mod:`app.engine.conflict`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .config import EngineConfig
from .normalization import compare_fiscal, date_interval, is_fiscal_period, normalize_date
from .text_utils import contains_seq, entity_tokens, topic_aliases
from .types import CONTEXT_KEYS, ClaimCandidate, ComparisonResult, ContextState
from .vocabulary import AMBIGUOUS_CURRENCIES, MARKED_BASES, region_level

CONTEXT_LABELS: dict[str, str] = {
    "geography": "Region",
    "version": "Version/model",
    "condition": "Condition",
    "period": "Period",
    "method": "Method",
    "measure_basis": "Measure basis",
}

_DIMENSION_NAMES = {
    "charge": "electric charge (mAh)",
    "energy": "energy (Wh)",
    "mass": "mass",
    "mass_ton": "tons (unspecified short/long/metric)",
    "length": "length",
    "volume": "volume",
    "volume_gallon": "gallons (unspecified US/imperial)",
    "data": "data size",
    "duration": "duration",
    "duration_calendar": "calendar duration",
    "percentage": "percentage",
    "percentage_points": "percentage points",
    "count": "unitless count",
    "currency": "currency",
}


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------


def entity_relation(a: str, b: str, *, topic: str | None = None) -> str:
    """Return ``"same"``, ``"related"`` (variant: Model X vs Model X Pro) or ``"different"``."""
    ta, tb = entity_tokens(a), entity_tokens(b)
    if ta == tb:
        return "same"
    if topic:
        aliases = topic_aliases(topic)
        ka, kb = " ".join(ta), " ".join(tb)
        if ka in aliases and kb in aliases:
            return "same"
    if not ta or not tb:
        return "different"
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if contains_seq(long_, short) >= 0:
        return "related"
    if topic:
        for alias in topic_aliases(topic):
            at = alias.split()
            if contains_seq(ta, at) >= 0 and contains_seq(tb, at) >= 0:
                return "related"
    return "different"


# ---------------------------------------------------------------------------
# Context
# ---------------------------------------------------------------------------


def _norm_ctx(key: str, v: str) -> str:
    v = v.strip().casefold()
    if key == "version":
        v = v.lstrip("v")
    return v


def _period_state(a: str, b: str) -> ContextState:
    fa, fb = is_fiscal_period(a), is_fiscal_period(b)
    if fa or fb:
        if fa and fb:
            state = compare_fiscal(a, b)
            return "same" if state == "same" else "different"
        return "different"  # fiscal vs calendar period: never assumed to coincide
    da, db = normalize_date(a), normalize_date(b)
    ia = date_interval(da.as_details()) if da.status == "normalized" else None
    ib = date_interval(db.as_details()) if db.status == "normalized" else None
    if ia and ib:
        return "same" if ia[0] <= ib[1] and ib[0] <= ia[1] else "different"
    return "same" if a.strip().casefold() == b.strip().casefold() else "different"


def _geography_note(a: str, b: str) -> str:
    """Explain a geography mismatch across region levels ("California" vs "US")."""
    (la, pa), (lb, pb) = region_level(a), region_level(b)
    if "unknown" in (la, lb) or la == lb:
        return ""
    note = f": different region levels ({la} vs {lb})"
    if pa == b or pb == a:
        inner, outer = (a, b) if pa == b else (b, a)
        note += (f"; {inner} is part of {outer}, so a value for one does not establish the "
                 "value for the other")
    return note


def _fiscal_period_issue(pa: str | None, pb: str | None) -> tuple[str, str] | None:
    """Fiscal vs calendar periods are never compared; mixed fiscal conventions need review."""
    if not pa or not pb:
        return None
    fa, fb = is_fiscal_period(pa), is_fiscal_period(pb)
    if fa != fb:
        fiscal, cal = (pa, pb) if fa else (pb, pa)
        reason = (f"Period mismatch: fiscal period {fiscal} vs calendar period {cal}; a "
                  "fiscal year cannot be mapped to calendar dates without the "
                  "organisation's fiscal-year definition")
        return "not_comparable", reason
    if fa and fb and compare_fiscal(pa, pb) == "unknown":
        reason = (f"Fiscal periods use different labelling conventions ({pa} vs {pb}); "
                  "they cannot be aligned without the organisation's fiscal calendar")
        return "needs_review", reason
    return None


def context_check(a: ClaimCandidate, b: ClaimCandidate,
                  *, ignore_period: bool = False) -> dict[str, ContextState]:
    """Per context key: same / different / unknown (unknown also when neither side states it).

    A *marked* measure basis (shipping, package, gross, sale, quarterly ...) against an
    unstated basis is "different": "shipping weight" is not the same quantity as "weight".
    """
    out: dict[str, ContextState] = {}
    for key in CONTEXT_KEYS:
        if key == "period" and ignore_period:
            continue
        va, vb = a.context.get(key), b.context.get(key)
        if va is None and vb is None:
            out[key] = "unknown"  # not stated by either source: surfaced, never assumed same
            continue
        if va is not None and vb is not None:
            if key == "period":
                out[key] = _period_state(va, vb)
            else:
                out[key] = "same" if _norm_ctx(key, va) == _norm_ctx(key, vb) else "different"
        else:
            present = va if va is not None else vb
            if key == "measure_basis" and present in MARKED_BASES:
                out[key] = "different"
            else:
                out[key] = "unknown"
    return out


# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class UnitCheck:
    status: str  # matched | not_comparable | needs_review
    reason: str
    limitations: list[str] = field(default_factory=list)


def unit_check(a: ClaimCandidate, b: ClaimCandidate) -> UnitCheck:
    if a.value_type != b.value_type:
        return UnitCheck("not_comparable",
                         f"Different value types ({a.value_type} vs {b.value_type})")
    for c in (a, b):
        if c.normalization_status != "normalized":
            why = c.normalization_details.get("reason") or "value could not be normalised"
            return UnitCheck("needs_review", f"Ambiguous value '{c.value_original}': {why}")
    if a.value_type != "number":
        da, db = a.normalization_details.get("kind"), b.normalization_details.get("kind")
        if a.value_type == "text" and (da == "dims") != (db == "dims"):
            return UnitCheck("not_comparable", "Dimension triple vs single text value")
        return UnitCheck("matched", "Compatible value types")
    dim_a = a.normalization_details.get("dimension")
    dim_b = b.normalization_details.get("dimension")
    if dim_a == "currency" and dim_b == "currency":
        if a.unit == b.unit:
            lim = []
            if a.unit in AMBIGUOUS_CURRENCIES:
                lim.append(f"Currency symbol '{a.unit}' does not identify a single currency.")
            return UnitCheck("matched", "Same currency", lim)
        for x, y in ((a.unit, b.unit), (b.unit, a.unit)):
            if x in AMBIGUOUS_CURRENCIES and y in AMBIGUOUS_CURRENCIES[x]:
                return UnitCheck("matched", f"Currency '{x}' assumed compatible with {y}",
                                 [(f"Currency symbol '{x}' does not identify a single "
                                   f"currency; compared against {y} without conversion.")])
        return UnitCheck("not_comparable",
                         f"Different currencies ({a.unit} vs {b.unit}); currency conversion is "
                         "never performed")
    if dim_a != dim_b:
        if {dim_a, dim_b} == {"charge", "energy"}:
            return UnitCheck("not_comparable",
                             "Battery capacity in mAh (charge) and Wh (energy) cannot be "
                             "converted without the nominal voltage")
        if "count" in (dim_a, dim_b):
            return UnitCheck("needs_review",
                             f"Unit missing on one side ('{a.value_original}' vs "
                             f"'{b.value_original}')")
        return UnitCheck("not_comparable",
                         f"Incompatible units: {_DIMENSION_NAMES.get(str(dim_a), dim_a)} vs "
                         f"{_DIMENSION_NAMES.get(str(dim_b), dim_b)}")
    if a.unit != b.unit:
        return UnitCheck("not_comparable", f"No unambiguous conversion between {a.unit} and "
                         f"{b.unit}")
    return UnitCheck("matched", f"Comparable in canonical unit {a.unit or '(unitless)'}")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def match_claims(a: ClaimCandidate, b: ClaimCandidate, *, config: EngineConfig | None = None,
                 topic: str | None = None) -> ComparisonResult:
    """Decide whether two claims can be compared (entity, attribute, context, unit)."""
    config = config or EngineConfig()
    ignore_period = a.attribute in config.time_invariant_attributes
    ctx = context_check(a, b, ignore_period=ignore_period)

    def result(status: str, reason: str) -> ComparisonResult:
        return ComparisonResult(a.temp_id, b.temp_id, status, reason, ctx)  # type: ignore[arg-type]

    if a.source_id == b.source_id:
        return result("not_comparable", "Claims come from the same source; only cross-source "
                                        "comparisons are made")
    rel = entity_relation(a.subject, b.subject, topic=topic)
    if rel != "same":
        kind = "Different entities/variants" if rel == "related" else "Unrelated entities"
        return result("not_comparable", f"{kind}: '{a.subject}' vs '{b.subject}'")
    if a.attribute != b.attribute:
        return result("not_comparable", f"Different attributes ({a.attribute} vs {b.attribute})")
    diffs = [k for k, s in ctx.items() if s == "different" and k != "period"]
    if diffs:
        parts = []
        for k in diffs:
            va = a.context.get(k) or "unstated"
            vb = b.context.get(k) or "unstated"
            part = f"{CONTEXT_LABELS[k]} differs ({va} vs {vb})"
            if k == "geography":
                part += _geography_note(va, vb)
            parts.append(part)
        return result("not_comparable", "; ".join(parts))
    if not ignore_period:
        period = _fiscal_period_issue(a.context.get("period"), b.context.get("period"))
        if period is not None:
            return result(*period)
    uc = unit_check(a, b)
    if uc.status != "matched":
        return result(uc.status, uc.reason)
    return result("matched", "Same entity and attribute; context and units compatible")
