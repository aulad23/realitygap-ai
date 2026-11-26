from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

from app.core.database import Base, create_db_engine
from tests.foundation.conftest import alembic_config

EXPECTED_TABLES = {
    "organizations", "users", "memberships", "investigations", "sources", "source_snapshots",
    "source_chunks", "claims", "evidence", "claim_comparisons", "findings", "finding_claims",
    "finding_reviews", "jobs", "audit_events",
}


def test_upgrade_head_on_fresh_sqlite(engine):
    tables = set(inspect(engine).get_table_names())
    assert EXPECTED_TABLES <= tables
    assert "alembic_version" in tables


def test_tenant_tables_have_indexed_organization_id(engine):
    insp = inspect(engine)
    for table in EXPECTED_TABLES - {"organizations", "users"}:
        cols = {c["name"] for c in insp.get_columns(table)}
        assert "organization_id" in cols, table
        indexed = [ix["column_names"] for ix in insp.get_indexes(table)]
        assert ["organization_id"] in indexed or any(
            ix and ix[0] == "organization_id" for ix in indexed
        ), table


def test_models_and_migration_have_no_schema_drift(engine):
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        diff = compare_metadata(ctx, Base.metadata)
    assert diff == []


def test_downgrade_then_upgrade(db_url):
    cfg = alembic_config(db_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    engine = create_db_engine(db_url)
    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
    engine.dispose()
    command.upgrade(cfg, "head")


def test_sqlite_foreign_keys_enforced(engine):
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
