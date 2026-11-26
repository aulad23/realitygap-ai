"""RealityGap deterministic claim engine (pure: no DB, no network, no LLM).

Public API::

    from app.engine import analyze, ChunkInput, EngineConfig
    result = analyze(chunks, topic="Acme Model X")
"""

from .claim_extractor import extract_claims
from .config import EngineConfig
from .conflict import classify, compare_values
from .extractor import ClaimExtractor, RuleBasedClaimExtractor
from .matching import context_check, entity_relation, match_claims
from .normalization import (
    NormalizedDate,
    NormalizedValue,
    detect_number_locale,
    find_amounts,
    find_dates,
    normalize_date,
    normalize_value,
)
from .pipeline import analyze
from .types import (
    CLASSIFICATIONS,
    CONTEXT_KEYS,
    AnalysisResult,
    ChunkInput,
    ClaimCandidate,
    Classification,
    ComparisonResult,
    FindingResult,
)

__all__ = [
    "CLASSIFICATIONS",
    "CONTEXT_KEYS",
    "AnalysisResult",
    "ChunkInput",
    "ClaimCandidate",
    "ClaimExtractor",
    "Classification",
    "ComparisonResult",
    "EngineConfig",
    "FindingResult",
    "NormalizedDate",
    "NormalizedValue",
    "RuleBasedClaimExtractor",
    "analyze",
    "classify",
    "compare_values",
    "context_check",
    "detect_number_locale",
    "entity_relation",
    "extract_claims",
    "find_amounts",
    "find_dates",
    "match_claims",
    "normalize_date",
    "normalize_value",
]
