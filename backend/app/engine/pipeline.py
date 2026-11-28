"""End-to-end deterministic analysis: extract -> dedupe -> match -> classify."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from .config import EngineConfig
from .conflict import attribute_label, classify
from .extractor import ClaimExtractor, RuleBasedClaimExtractor
from .matching import entity_relation, match_claims
from .normalization import detect_number_locale
from .text_utils import entity_key
from .types import (
    CLASSIFICATIONS,
    AnalysisResult,
    ChunkInput,
    ClaimCandidate,
    ComparisonResult,
    FindingResult,
)


def _natural_key(s: str) -> tuple[Any, ...]:
    return tuple(int(p) if p.isdigit() else p for p in re.split(r"(\d+)", s))


def _chunk_order(c: ChunkInput) -> tuple[Any, ...]:
    return (_natural_key(c.source_id), c.page_number if c.page_number is not None else -1,
            _natural_key(c.chunk_id))


def _dedupe_key(c: ClaimCandidate) -> tuple[Any, ...]:
    value = repr(c.value_normalized) if c.normalization_status == "normalized" else \
        c.value_original.strip().casefold()
    return (c.source_id, entity_key(c.subject), c.attribute, c.value_type, value, c.unit,
            tuple(sorted((k, v) for k, v in c.context.items() if v)))


def _enforce_excerpt(c: ClaimCandidate, chunk: ChunkInput) -> ClaimCandidate:
    """Invariant: evidence_excerpt must be an exact, non-empty substring of the chunk."""
    if c.extraction_status != "unsupported" and (
        not c.evidence_excerpt or c.evidence_excerpt not in chunk.text
    ):
        return replace(c, extraction_status="unsupported")
    return c


def analyze(chunks: list[ChunkInput], *, topic: str, config: EngineConfig | None = None,
            extractor: ClaimExtractor | None = None) -> AnalysisResult:
    """Analyse chunks from several sources about ``topic``.

    Deterministic: the same chunks (in any order) yield the same result.
    """
    config = config or EngineConfig()
    extractor = extractor or RuleBasedClaimExtractor()
    ordered = sorted(chunks, key=_chunk_order)
    labels: dict[str, str] = {}
    source_texts: dict[str, list[str]] = {}
    for ch in ordered:
        labels.setdefault(ch.source_id, ch.source_label or ch.source_id)
        source_texts.setdefault(ch.source_id, []).append(ch.text)
    locales = {sid: detect_number_locale("\n".join(t)) for sid, t in source_texts.items()}

    # 1. extraction + within-source dedupe
    claims: list[ClaimCandidate] = []
    seen: set[tuple[Any, ...]] = set()
    for ch in ordered:
        for c in extractor.extract(ch, topic=topic, config=config,
                                   locale=locales.get(ch.source_id)):
            c = _enforce_excerpt(c, ch)
            k = _dedupe_key(c)
            if k in seen:
                continue
            seen.add(k)
            claims.append(c)

    comparable = [c for c in claims if c.extraction_status == "extracted"]
    by_attr: dict[str, list[ClaimCandidate]] = {}
    for c in comparable:
        by_attr.setdefault(c.attribute, []).append(c)

    # 2. pairwise cross-source comparison per attribute
    comparisons: list[ComparisonResult] = []
    findings: list[FindingResult] = []
    counterpart: dict[str, bool] = {c.temp_id: False for c in claims}
    for attr in sorted(by_attr):
        group = by_attr[attr]
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                if a.source_id == b.source_id:
                    continue
                if entity_relation(a.subject, b.subject, topic=topic) == "different":
                    continue
                comp = match_claims(a, b, config=config, topic=topic)
                comparisons.append(comp)
                if comp.match_status in ("matched", "needs_review"):
                    counterpart[a.temp_id] = counterpart[b.temp_id] = True
                findings.append(classify(a, b, comp, config=config, source_labels=labels))

    # 3. claims without counterpart -> unverified / insufficient_evidence
    sources_with_claims = sorted({c.source_id for c in comparable}, key=_natural_key)
    lone_groups: dict[tuple[str, str, str], list[ClaimCandidate]] = {}
    for c in claims:
        if c.extraction_status == "needs_review":
            why = c.normalization_details.get("review_reason", "extraction needs review")
            findings.append(FindingResult(
                "unverified", "low",
                f"{attribute_label(c.attribute).capitalize()} claim '{c.value_original}' from "
                f"'{labels.get(c.source_id, c.source_id)}' is unverified ({why.lower()}).",
                [c.temp_id], f"Extraction flagged for review: {why}",
                {"attribute": c.attribute, "subject": c.subject, "source_id": c.source_id,
                 "value_original": c.value_original},
                ["Human review required.", "Excerpt: " + c.evidence_excerpt], {}))
            continue
        if c.extraction_status != "extracted" or counterpart[c.temp_id]:
            continue
        lone_groups.setdefault((c.source_id, entity_key(c.subject), c.attribute), []).append(c)
    for (sid, _subj, attr), group in sorted(lone_groups.items(),
                                            key=lambda kv: (kv[0][2], kv[0][1],
                                                            _natural_key(kv[0][0]))):
        label = attribute_label(attr)
        ids = [c.temp_id for c in group]
        values = ", ".join(c.value_original for c in group)
        inputs = {"attribute": attr, "subject": group[0].subject, "source_id": sid,
                  "values": [c.value_original for c in group]}
        src = labels.get(sid, sid)
        if len(sources_with_claims) < 2:
            findings.append(FindingResult(
                "insufficient_evidence", "info",
                f"Only '{src}' provides comparable claims on {label} ({values}); there is not "
                "enough material from other sources to compare.",
                ids, "Fewer than two sources produced extractable claims", inputs,
                ["No independent source available for comparison."], {}))
        else:
            findings.append(FindingResult(
                "unverified", "low",
                f"{label.capitalize()} of {group[0].subject} ({values}) is stated only by "
                f"'{src}'; no comparable counterpart was found in other sources.",
                ids, "Claim present in only one source with no comparable counterpart",
                inputs, ["Absence in other sources is not evidence against the claim."], {}))

    # 4. sources that produced no usable claims
    for sid in sorted(labels, key=_natural_key):
        if sid not in sources_with_claims:
            findings.append(FindingResult(
                "insufficient_evidence", "info",
                f"Source '{labels[sid]}' produced no extractable, verifiable claims about "
                f"{topic}.",
                [], "No claim with a verifiable excerpt could be extracted from this source",
                {"attribute": None, "subject": topic, "source_id": sid},
                [("The source may discuss the topic in a form the rule-based extractor "
                  "does not recognise. Human review required.")], {}))

    order = {t: i for i, t in enumerate(CLASSIFICATIONS)}
    findings.sort(key=lambda f: (str(f.comparison_inputs.get("attribute") or "~"),
                                 str(f.comparison_inputs.get("subject") or ""),
                                 order[f.finding_type], f.claim_ids,
                                 str(f.comparison_inputs.get("source_id") or "")))
    comparisons.sort(key=lambda c: (c.claim_a, c.claim_b))
    return AnalysisResult(claims=claims, comparisons=comparisons, findings=findings)
