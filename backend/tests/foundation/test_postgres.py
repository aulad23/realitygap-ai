"""Opt-in PostgreSQL compatibility check (skipped by default).

Runs ``alembic upgrade head`` plus the migration-shape and tenant-isolation tests against a real
PostgreSQL server. Two ways to enable it:

* ``RG_TEST_POSTGRES_URL=postgresql+psycopg://user:pw@host:5432/dbname`` - an existing server
  (any database you do not mind being wiped: the ``public`` schema is dropped before each test).
* ``RG_TEST_POSTGRES=1`` - start a throw-away embedded server via the dev-only ``pgserver``
  package (``pip install -e .[dev,pgtest]``).

Run:  ``RG_TEST_POSTGRES=1 python -m pytest tests/foundation/test_postgres.py -m postgres``
"""

import os
import tempfile
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text

# Re-use the portable tests; the fixtures below make them run against PostgreSQL.
from tests.foundation.test_migrations import (  # noqa: F401
    test_downgrade_then_upgrade,
    test_models_and_migration_have_no_schema_drift,
    test_tenant_tables_have_indexed_organization_id,
    test_upgrade_head_on_fresh_sqlite as test_upgrade_head_on_fresh_postgres,
)
from tests.foundation.test_tenant_isolation import *  # noqa: F401,F403
from tests.foundation.test_tenant_isolation import seeded  # noqa: F401  (fixture)

pytestmark = pytest.mark.postgres

_EXPLICIT_URL = os.environ.get("RG_TEST_POSTGRES_URL")
_EMBEDDED = os.environ.get("RG_TEST_POSTGRES") == "1"

if not (_EXPLICIT_URL or _EMBEDDED):
    pytest.skip(
        "PostgreSQL tests are opt-in: set RG_TEST_POSTGRES_URL or RG_TEST_POSTGRES=1",
        allow_module_level=True,
    )


def _as_psycopg_url(url: str) -> str:
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="session")
def pg_base_url() -> Iterator[str]:
    if _EXPLICIT_URL:
        yield _as_psycopg_url(_EXPLICIT_URL)
        return
    try:  # plain `pgserver` (Linux/macOS) or its `pixeltable-pgserver` fork (has Windows wheels)
        import pgserver
    except ImportError:
        pgserver = pytest.importorskip(
            "pixeltable_pgserver", reason="install the 'pgtest' dev extra"
        )
    with tempfile.TemporaryDirectory(prefix="rg-pg-") as data_dir:
        server = pgserver.get_server(data_dir, cleanup_mode="stop")
        try:
            yield _as_psycopg_url(server.get_uri())
        finally:
            server.cleanup()


@pytest.fixture
def db_url(pg_base_url: str) -> str:
    """Overrides the SQLite ``db_url`` fixture: an empty ``public`` schema on PostgreSQL."""
    eng = create_engine(pg_base_url, isolation_level="AUTOCOMMIT")
    with eng.connect() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    eng.dispose()
    return pg_base_url


def test_server_is_postgresql(engine):
    with engine.connect() as conn:
        assert "PostgreSQL" in conn.execute(text("select version()")).scalar()
