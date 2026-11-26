"""Claim extractor interface.

``ClaimExtractor`` is the plug-in point for alternative extractors (e.g. a future LLM
adapter, which must still satisfy the excerpt-is-substring invariant). Only the
deterministic rule-based implementation exists here.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from .claim_extractor import extract_claims
from .config import EngineConfig
from .types import ChunkInput, ClaimCandidate


@runtime_checkable
class ClaimExtractor(Protocol):
    name: str

    def extract(self, chunk: ChunkInput, *, topic: str, config: EngineConfig,
                locale: str | None = None) -> list[ClaimCandidate]:
        """Return claim candidates whose ``evidence_excerpt`` is a substring of ``chunk.text``."""
        ...


class RuleBasedClaimExtractor:
    """Deterministic pattern-based extractor (see :mod:`app.engine.claim_extractor`)."""

    name = "rule_based_v1"

    def extract(self, chunk: ChunkInput, *, topic: str, config: EngineConfig,
                locale: str | None = None) -> list[ClaimCandidate]:
        return extract_claims(chunk, topic=topic, config=config, locale=locale)
