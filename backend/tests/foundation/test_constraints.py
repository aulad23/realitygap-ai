import pytest
from sqlalchemy.exc import IntegrityError

from app.core.errors import ConflictError
from app.core.time import utcnow
from app.models import Membership, SourceSnapshot
from app.repositories import investigations, sources
from app.repositories import organizations as org_repo


def test_membership_unique_per_org_and_user(session, org_a):
    org, user = org_a
    with pytest.raises(ConflictError):
        org_repo.add_membership(session, org_id=org.id, user_id=user.id, role="viewer")
    session.rollback()
    # DB-level constraint too (bypassing the repository check)
    session.add(Membership(organization_id=org.id, user_id=user.id, role="viewer"))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_same_user_can_join_two_orgs(session, org_a, org_b):
    _, user_a = org_a
    org_b_obj, _ = org_b
    org_repo.add_membership(session, org_id=org_b_obj.id, user_id=user_a.id, role="viewer")
    session.commit()
    assert len(org_repo.list_memberships_for_user(session, user_a.id)) == 2


def test_snapshot_unique_content_hash_per_source(session, org_a):
    org, _ = org_a
    inv = investigations.create_investigation(session, org.id, title="t", topic="x")
    s1 = sources.create_source(session, org.id, inv.id, source_type="url", submitted_url="https://a.test")
    s2 = sources.create_source(session, org.id, inv.id, source_type="url", submitted_url="https://b.test")
    snap1, created1 = sources.get_or_create_snapshot(
        session, org.id, s1.id, content_hash="a" * 64, retrieved_at=utcnow()
    )
    snap2, created2 = sources.get_or_create_snapshot(
        session, org.id, s1.id, content_hash="a" * 64, retrieved_at=utcnow()
    )
    assert created1 and not created2 and snap1.id == snap2.id
    # same hash on a different source is fine
    _, created3 = sources.get_or_create_snapshot(
        session, org.id, s2.id, content_hash="a" * 64, retrieved_at=utcnow()
    )
    assert created3
    # raw duplicate hits the DB constraint
    session.add(
        SourceSnapshot(
            organization_id=org.id, source_id=s1.id, content_hash="a" * 64, retrieved_at=utcnow()
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_latest_snapshot_and_timestamps_are_utc_aware(session, org_a):
    from datetime import UTC, datetime, timedelta

    org, _ = org_a
    inv = investigations.create_investigation(session, org.id, title="t", topic="x")
    src = sources.create_source(session, org.id, inv.id, source_type="url", submitted_url="https://a.test")
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    sources.get_or_create_snapshot(session, org.id, src.id, content_hash="1" * 64, retrieved_at=t0)
    new, _ = sources.get_or_create_snapshot(
        session, org.id, src.id, content_hash="2" * 64, retrieved_at=t0 + timedelta(days=1)
    )
    session.commit()
    session.expire_all()
    latest = sources.latest_snapshot(session, org.id, src.id)
    assert latest.id == new.id
    assert latest.retrieved_at.tzinfo is not None
    assert latest.retrieved_at.utcoffset() == timedelta(0)
    assert inv.created_at.tzinfo is not None


def test_source_idempotency_key_unique_per_investigation(session, org_a):
    org, _ = org_a
    inv = investigations.create_investigation(session, org.id, title="t", topic="x")
    sources.create_source(
        session, org.id, inv.id, source_type="url", submitted_url="https://a.test", idempotency_key="k1"
    )
    with pytest.raises(IntegrityError):
        sources.create_source(
            session, org.id, inv.id, source_type="url", submitted_url="https://b.test", idempotency_key="k1"
        )
    session.rollback()


def test_pagination_and_chunk_idempotence(session, org_a):
    org, _ = org_a
    for i in range(5):
        investigations.create_investigation(session, org.id, title=f"t{i}", topic="x")
    items, total = investigations.list_investigations(session, org.id, limit=2, offset=1)
    assert len(items) == 2 and total == 5

    inv = investigations.create_investigation(session, org.id, title="c", topic="x")
    src = sources.create_source(session, org.id, inv.id, source_type="pdf", filename="a.pdf")
    snap, _ = sources.get_or_create_snapshot(
        session, org.id, src.id, content_hash="c" * 64, retrieved_at=utcnow()
    )

    class C:
        chunk_index, text, page_number, section_title = 0, "hello", 3, None

    first = sources.add_chunks(session, org.id, snap.id, [C()])
    again = sources.add_chunks(session, org.id, snap.id, [C()])
    assert [c.id for c in first] == [c.id for c in again]
    assert first[0].page_number == 3
