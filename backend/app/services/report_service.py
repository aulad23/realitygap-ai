"""Investigation report (JSON, also offered as a download)."""

from sqlalchemy.orm import Session

from app import schemas
from app.core.security import RequestContext
from app.core.time import utcnow
from app.models import JobStatus, SourceStatus
from app.repositories import claims as claims_repo
from app.repositories import findings as findings_repo
from app.services import presenters
from app.services.investigation_service import require_investigation

METHOD_LIMITATIONS: tuple[str, ...] = (
    (
        "Claims are extracted with deterministic, rule-based patterns; claims phrased unusually, "
        "split across sentences or relying on coreference may be missed."
    ),
    (
        "Only values explicitly stated in the sources are compared. A claim missing from a source "
        "is not evidence against it."
    ),
    (
        "Publication and validity dates are used only when the source states them; no dates are "
        "inferred."
    ),
    (
        "Context detection (geography, version, condition, period, method, measure basis) uses "
        "fixed vocabularies and may not recognise every qualifier."
    ),
    "Sources are compared as retrieved at the time shown; they may have changed since.",
)


def build_report(session: Session, ctx: RequestContext, investigation_id: str) -> schemas.Report:
    inv = require_investigation(session, ctx.org_id, investigation_id)
    detail = presenters.investigation_detail(session, ctx.org_id, inv)
    finding_rows = findings_repo.list_all_findings(session, ctx.org_id, investigation_id)
    details = presenters.finding_details(session, ctx.org_id, finding_rows)

    limitations = list(METHOD_LIMITATIONS)
    latest = detail.latest_job
    if latest is None:
        limitations.insert(0, "This investigation has not been analysed yet.")
    elif latest.status in (JobStatus.QUEUED.value, JobStatus.RUNNING.value):
        limitations.insert(0, "An analysis run is in progress; results may change.")
    elif latest.status == JobStatus.FAILED.value:
        limitations.insert(
            0,
            "The latest analysis run failed"
            + (f" ({latest.error_code})" if latest.error_code else "")
            + "; results shown (if any) come from an earlier run.",
        )
    for src in detail.sources:
        if src.status == SourceStatus.FAILED.value:
            label = src.title or src.filename or src.submitted_url or src.id
            limitations.append(
                f"Source '{label}' could not be processed ({src.error_code or 'unknown_error'}); "
                "it contributed no claims."
            )

    return schemas.Report(
        investigation=detail,
        generated_at=utcnow(),
        summary=schemas.ReportSummary(
            total_claims=claims_repo.count_claims(session, ctx.org_id, investigation_id),
            by_classification=detail.finding_counts,
        ),
        findings=details,
        sources=detail.sources,
        limitations=limitations,
        disclaimer=schemas.REPORT_DISCLAIMER,
    )
