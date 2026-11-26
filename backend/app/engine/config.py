"""Engine configuration: tolerances and thresholds (all deterministic)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class EngineConfig:
    #: Base relative tolerance for numeric equality (0.005 = 0.5 %).
    relative_tolerance: float = 0.005
    #: Minimum relative half-width for values marked as approximate ("about", "~").
    approximate_relative_tolerance: float = 0.02
    #: Cap for tolerance derived from rounding precision (e.g. "about 5,000" -> +/-500).
    max_rounding_relative_tolerance: float = 0.10
    #: Claims below this extraction confidence are considered too weak to compare.
    min_comparison_confidence: float = 0.6
    #: Token Jaccard similarity of two excerpts above which sources may be copied/derived.
    lineage_jaccard_threshold: float = 0.9
    #: Relative differences at/above which a conflict is "high" / "medium" severity.
    high_severity_relative_difference: float = 0.10
    medium_severity_relative_difference: float = 0.02
    #: Attributes whose value does not change over time (temporal check is skipped).
    time_invariant_attributes: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {"release_date", "founding_date"}
        )
    )
    #: Locale used for ambiguous thousands separators when a source gives no hint
    #: ("en", "eu" or None = mark ambiguous values as needs_review).
    default_number_locale: str | None = None
