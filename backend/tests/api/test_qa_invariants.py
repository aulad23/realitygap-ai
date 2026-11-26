"""Phase 8 QA: storage-level evidence invariant and output wording over a real worker run."""

import json
import re

from sqlalchemy import select

from app.models import Claim, Evidence, SourceChunk

_VERDICT = re.compile(
    r"\b(is (true|false)|true claim|false claim|untrue|incorrect|wrong|lie|lying|liar|debunked|"
    r"verdict: |fact[- ]check(ed)? (true|false))\b",
    re.IGNORECASE,
)


def test_qa_every_stored_claim_has_exact_excerpt_in_its_chunk(completed, session_factory):
    with session_factory() as s:
        claims = s.execute(select(Claim)).scalars().all()
        assert claims
        for claim in claims:
            evidence = s.execute(select(Evidence).where(Evidence.claim_id == claim.id)).scalars().all()
            assert evidence, f"claim {claim.id} has no evidence"
            for ev in evidence:
                chunk = s.get(SourceChunk, ev.chunk_id)
                assert chunk is not None
                assert ev.excerpt and ev.excerpt in chunk.text
                assert chunk.organization_id == claim.organization_id == ev.organization_id
                assert chunk.source_id == claim.source_id == ev.source_id
                loc = ev.locator
                assert chunk.text[loc["char_start"]:loc["char_end"]] == ev.excerpt


def test_qa_no_truth_verdict_wording_in_report(client, completed):
    inv_id = completed["investigation"]["id"]
    report = client.get(f"/api/v1/investigations/{inv_id}/report").json()
    claims = client.get(f"/api/v1/investigations/{inv_id}/claims").json()
    findings = client.get(f"/api/v1/investigations/{inv_id}/findings").json()
    text = json.dumps([report, claims, findings])
    assert report["findings"], "fixture should produce at least one finding"
    assert not _VERDICT.search(text), _VERDICT.search(text)
