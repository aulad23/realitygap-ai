"""Conflict engine: temporal check, value comparison and classification.

Outputs are *findings for human review*, never true/false verdicts. Conflicts are
always phrased "Potential ... conflict ... Human review required."
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .config import EngineConfig
from .matching import CONTEXT_LABELS, unit_check
from .normalization import (
    compare_fiscal,
    date_interval,
    is_fiscal_period,
    normalize_date,
    normalize_text,
)
from .text_utils import jaccard
from .types import ClaimCandidate, ComparisonResult, FindingResult
from .vocabulary import ATTRIBUTES_BY_NAME


def attribute_label(attribute: str) -> str:
    adef = ATTRIBUTES_BY_NAME.get(attribute)
    return adef.label if adef else attribute.replace("_", " ")


@dataclass
class ValueComparison:
    outcome: str  # equal | different | needs_review
    reason: str
    details: dict[str, Any] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Value comparison
# ---------------------------------------------------------------------------


def _center(c: ClaimCandidate) -> float:
    d = c.normalization_details
    if isinstance(c.value_normalized, (int, float)) and not isinstance(c.value_normalized, bool):
        return float(c.value_normalized)
    lo, hi = d.get("low"), d.get("high")
    if lo is not None and hi is not None and math.isfinite(lo) and math.isfinite(hi):
        return (lo + hi) / 2
    return float(lo if lo is not None and math.isfinite(lo) else hi)


def numeric_interval(c: ClaimCandidate, config: EngineConfig) -> tuple[float, float]:
    """Interval of values compatible with how the number is written."""
    d = c.normalization_details
    center = _center(c)
    lo = d.get("low", center)
    hi = d.get("high", center)
    tol = float(d.get("rounding_tolerance") or 0.0)
    tol = min(tol, config.max_rounding_relative_tolerance * abs(center))
    if d.get("qualifier") == "approx":
        tol = max(tol, config.approximate_relative_tolerance * abs(center))
    # each side contributes half of the configured relative tolerance
    tol = max(tol, config.relative_tolerance * abs(center) / 2)
    return lo - tol, hi + tol


def compare_numbers(a: ClaimCandidate, b: ClaimCandidate,
                    config: EngineConfig) -> ValueComparison:
    la, ha = numeric_interval(a, config)
    lb, hb = numeric_interval(b, config)
    ca, cb = _center(a), _center(b)
    scale = max(abs(ca), abs(cb))
    diff = abs(ca - cb)
    rel = diff / scale if scale else 0.0
    details = {"interval_a": [la, ha], "interval_b": [lb, hb], "difference": diff,
               "relative_difference": rel, "relative_tolerance": config.relative_tolerance,
               "unit": a.unit}
    lims: list[str] = []
    for c in (a, b):
        q = c.normalization_details.get("qualifier")
        if q in ("min", "max"):
            lims.append(f"'{c.value_original}' is a {'lower' if q == 'min' else 'upper'} bound; "
                        "agreement does not confirm an exact value.")
        if c.normalization_details.get("range"):
            lims.append(f"'{c.value_original}' is a range; compared by overlap.")
        if q == "approx":
            lims.append(f"'{c.value_original}' is approximate; rounding tolerance applied.")
    # strict overlap: "4.8" (4.75-4.85) and "4.9" (4.85-4.95) only touch -> different
    if ca == cb or max(la, lb) < min(ha, hb):
        return ValueComparison("equal", "Values agree within tolerance/rounding", details, lims)
    return ValueComparison("different", "Values differ beyond tolerance and rounding", details,
                           lims)


def compare_dates(a: ClaimCandidate, b: ClaimCandidate) -> ValueComparison:
    ia = date_interval(a.normalization_details)
    ib = date_interval(b.normalization_details)
    pa = a.normalization_details.get("precision")
    pb = b.normalization_details.get("precision")
    details = {"date_a": a.value_normalized, "date_b": b.value_normalized,
               "precision_a": pa, "precision_b": pb}
    if ia is None or ib is None:
        if a.value_normalized == b.value_normalized:
            return ValueComparison("equal", "Identical period labels", details)
        return ValueComparison("needs_review", "Periods cannot be mapped to calendar dates "
                               f"({a.value_normalized} vs {b.value_normalized})", details)
    lims = []
    if pa != pb:
        lims.append(f"Date precision differs ({pa} vs {pb}); agreement only at the coarser "
                    "precision.")
    if ia[0] <= ib[1] and ib[0] <= ia[1]:
        return ValueComparison("equal", "Dates agree (overlapping at stated precision)",
                               details, lims)
    gap = min(abs((ia[0] - ib[1]).days), abs((ib[0] - ia[1]).days))
    details["gap_days"] = gap
    return ValueComparison("different", f"Dates differ by at least {gap} day(s)", details, lims)


def compare_text(a: ClaimCandidate, b: ClaimCandidate, config: EngineConfig) -> ValueComparison:
    if a.normalization_details.get("kind") == "dims" and \
            b.normalization_details.get("kind") == "dims":
        ca = a.normalization_details.get("components_m") or []
        cb = b.normalization_details.get("components_m") or []
        details = {"components_a_m": ca, "components_b_m": cb}
        if len(ca) != len(cb):
            return ValueComparison("needs_review", "Different number of dimensions", details)

        def close(x: list[float], y: list[float]) -> bool:
            return all(abs(p - q) <= max(config.relative_tolerance * max(abs(p), abs(q)),
                                         0.0005) for p, q in zip(x, y))
        if close(ca, cb):
            return ValueComparison("equal", "Dimensions agree", details)
        if close(sorted(ca), sorted(cb)):
            return ValueComparison("equal", "Dimensions agree (different order)", details,
                                   ["Dimension order differs between sources."])
        return ValueComparison("different", "Dimensions differ", details)
    na = normalize_text(str(a.value_normalized or a.value_original))
    nb = normalize_text(str(b.value_normalized or b.value_original))
    details = {"text_a": na, "text_b": nb}
    if na == nb:
        return ValueComparison("equal", "Normalised text identical", details)
    return ValueComparison("needs_review", "Text values differ; text is only compared by "
                           "conservative normalised equality", details)


def compare_values(a: ClaimCandidate, b: ClaimCandidate,
                   config: EngineConfig | None = None) -> ValueComparison:
    config = config or EngineConfig()
    if a.value_type == "number":
        return compare_numbers(a, b, config)
    if a.value_type == "date":
        return compare_dates(a, b)
    if a.value_type == "boolean":
        same = a.value_normalized == b.value_normalized
        return ValueComparison("equal" if same else "different",
                               "Boolean values agree" if same else "Boolean values differ",
                               {"a": a.value_normalized, "b": b.value_normalized})
    return compare_text(a, b, config)


# ---------------------------------------------------------------------------
# Temporal check
# ---------------------------------------------------------------------------


def _period_interval(p: str | None):
    if not p:
        return None
    d = normalize_date(p)
    return date_interval(d.as_details()) if d.status == "normalized" else None


def _temporal_state(a: ClaimCandidate, b: ClaimCandidate) -> tuple[str, str | None]:
    """Return (state, description): state in explicit_different | explicit_same |
    one_sided_different | published_different | none."""
    pa, pb = a.context.get("period"), b.context.get("period")
    if pa and pb and (is_fiscal_period(pa) or is_fiscal_period(pb)):
        # fiscal labels are compared as labels (never mapped to calendar dates); mixed
        # fiscal/calendar pairs are already not_comparable in matching
        state = compare_fiscal(pa, pb)
        if state == "different":
            return "explicit_different", f"{pa} vs {pb}"
        return ("explicit_same", None) if state == "same" else ("none", None)
    if pa and pb:
        ia, ib = _period_interval(pa), _period_interval(pb)
        if ia and ib:
            if ia[0] <= ib[1] and ib[0] <= ia[1]:
                return "explicit_same", None
            return "explicit_different", f"{pa} vs {pb}"
        return ("explicit_same", None) if pa == pb else ("explicit_different", f"{pa} vs {pb}")
    if pa or pb:
        explicit, other = (a, b) if pa else (b, a)
        ie = _period_interval(explicit.context.get("period"))
        io = _period_interval(other.published_at[:10]) if other.published_at else None
        if ie and io and not (ie[0] <= io[1] and io[0] <= ie[1]):
            return "one_sided_different", (f"{explicit.context.get('period')} (stated) vs "
                                           f"published {other.published_at[:10]}")
        return "none", None
    if a.published_at and b.published_at and a.published_at[:10] != b.published_at[:10]:
        return "published_different", f"published {a.published_at[:10]} vs {b.published_at[:10]}"
    return "none", None


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def _label(c: ClaimCandidate, labels: dict[str, str] | None) -> str:
    return (labels or {}).get(c.source_id) or c.source_id


def _claim_inputs(c: ClaimCandidate) -> dict[str, Any]:
    return {"temp_id": c.temp_id, "source_id": c.source_id, "subject": c.subject,
            "value_original": c.value_original, "value_normalized": c.value_normalized,
            "unit": c.unit, "value_type": c.value_type, "context": dict(c.context),
            "valid_from": c.valid_from, "valid_to": c.valid_to,
            "published_at": c.published_at,
            "extraction_confidence": c.extraction_confidence}


def lineage_limitation(a: ClaimCandidate, b: ClaimCandidate,
                       config: EngineConfig) -> str | None:
    sim = jaccard(a.evidence_excerpt, b.evidence_excerpt)
    if sim >= config.lineage_jaccard_threshold:
        return (f"Sources may be copied/derived (near-identical wording, similarity "
                f"{sim:.2f}); they should not be treated as independent corroboration.")
    return None


def classify(a: ClaimCandidate, b: ClaimCandidate, comparison: ComparisonResult, *,
             config: EngineConfig | None = None,
             source_labels: dict[str, str] | None = None) -> FindingResult:
    """Classify a compared claim pair into one finding."""
    config = config or EngineConfig()
    label = attribute_label(a.attribute)
    la, lb = _label(a, source_labels), _label(b, source_labels)
    inputs: dict[str, Any] = {"attribute": a.attribute, "subject": a.subject,
                              "claim_a": _claim_inputs(a), "claim_b": _claim_inputs(b),
                              "match_status": comparison.match_status,
                              "match_reason": comparison.match_reason}
    limitations: list[str] = []
    for key, state in comparison.context_check.items():
        if state == "unknown":
            if a.context.get(key) is None and b.context.get(key) is None:
                limitations.append(f"{CONTEXT_LABELS[key]}: not stated in either source")
            else:
                missing = la if a.context.get(key) is None else lb
                limitations.append(f"{CONTEXT_LABELS[key]}: unknown in '{missing}'")
    lin = lineage_limitation(a, b, config)
    if lin:
        limitations.append(lin)
    ids = [a.temp_id, b.temp_id]
    ctx = dict(comparison.context_check)

    def finding(ftype: str, severity: str, summary: str, reason: str) -> FindingResult:
        return FindingResult(ftype, severity, summary, ids, reason, inputs,  # type: ignore[arg-type]
                             list(dict.fromkeys(limitations)), ctx)

    if comparison.match_status == "not_comparable":
        return finding("not_comparable", "info",
                       f"{label.capitalize()} values from '{la}' ({a.value_original}) and "
                       f"'{lb}' ({b.value_original}) are not comparable.",
                       comparison.match_reason)
    if comparison.match_status == "needs_review":
        limitations.append("Human review required.")
        return finding("insufficient_evidence", "info",
                       f"{label.capitalize()} values from '{la}' and '{lb}' could not be "
                       "compared reliably. Human review required.",
                       comparison.match_reason)
    limitations.extend(unit_check(a, b).limitations)
    weak = [c for c in (a, b) if c.extraction_confidence < config.min_comparison_confidence]
    if weak:
        limitations.append("Extraction confidence below comparison threshold "
                           f"({config.min_comparison_confidence}).")
        return finding("insufficient_evidence", "info",
                       f"Evidence for {label} is too weak to compare '{la}' and '{lb}'. "
                       "Human review required.",
                       "Excerpt(s) matched only a generic low-confidence pattern: "
                       + ", ".join(f"'{c.evidence_excerpt}'" for c in weak))

    vc = compare_values(a, b, config)
    inputs["value_comparison"] = {"outcome": vc.outcome, "reason": vc.reason, **vc.details}
    limitations.extend(vc.limitations)

    temporal, tdesc = ("none", None)
    if a.attribute not in config.time_invariant_attributes:
        temporal, tdesc = _temporal_state(a, b)
    inputs["temporal_check"] = {"state": temporal, "description": tdesc}

    va, vb = a.value_original, b.value_original
    if vc.outcome == "needs_review":
        limitations.append("Human review required.")
        return finding("insufficient_evidence", "info",
                       f"{label.capitalize()} values '{va}' ('{la}') and '{vb}' ('{lb}') cannot "
                       "be compared automatically. Human review required.", vc.reason)
    if temporal in ("explicit_different", "one_sided_different"):
        if vc.outcome == "different":
            return finding("outdated_or_temporal_change", "low",
                           f"{label.capitalize()} differs between periods: '{la}' states {va} "
                           f"and '{lb}' states {vb} ({tdesc}). The difference may reflect a "
                           "change over time.",
                           f"{vc.reason}; values refer to different periods ({tdesc})")
        limitations.append(f"Values are stated for different periods ({tdesc}).")
        return finding("consistent", "info",
                       f"{label.capitalize()} is consistent across '{la}' ({va}) and '{lb}' "
                       f"({vb}) despite different periods.", vc.reason)
    if vc.outcome == "equal":
        return finding("consistent", "info",
                       f"{label.capitalize()} is consistent across '{la}' ({va}) and '{lb}' "
                       f"({vb}).", vc.reason)
    # different values, same or unknown period -> potential conflict
    if temporal == "published_different":
        limitations.append(f"Sources were published at different times ({tdesc}); the "
                           "difference may reflect a change over time.")
    rel = vc.details.get("relative_difference")
    if isinstance(rel, (int, float)):
        severity = ("high" if rel >= config.high_severity_relative_difference else
                    "medium" if rel >= config.medium_severity_relative_difference else "low")
    else:
        severity = "medium"
    return finding("conflict", severity,
                   f"Potential {label} conflict: '{la}' states {va} while '{lb}' states {vb}. "
                   "Human review required.", vc.reason)
