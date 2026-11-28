"""Foundation test fixtures: every test gets a fresh SQLite file built by the real migrations."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.database import create_db_engine, create_session_factory
from app.models import Organization, Role, User
from app.repositories import organizations as org_repo

BACKEND_DIR = Path(__file__).resolve().parents[2]


def alembic_config(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


@pytest.fixture
def db_url(tmp_path: Path) -> str:
    return f"sqlite:///{(tmp_path / 'test.db').as_posix()}"


@pytest.fixture
def engine(db_url: str) -> Iterator[Engine]:
    command.upgrade(alembic_config(db_url), "head")
    eng = create_db_engine(db_url)
    yield eng
    eng.dispose()


@pytest.fixture
def session_factory(engine: Engine):
    return create_session_factory(engine)


@pytest.fixture
def session(session_factory) -> Iterator[Session]:
    with session_factory() as s:
        yield s


def make_org_with_owner(session: Session, name: str) -> tuple[Organization, User]:
    org = org_repo.create_organization(session, name=name)
    user = org_repo.create_user(session, email=f"{org.slug}@example.test")
    org_repo.add_membership(session, org_id=org.id, user_id=user.id, role=Role.OWNER)
    session.commit()
    return org, user


@pytest.fixture
def org_a(session: Session) -> tuple[Organization, User]:
    return make_org_with_owner(session, "Org A")


@pytest.fixture
def org_b(session: Session) -> tuple[Organization, User]:
    return make_org_with_owner(session, "Org B")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "postgres: opt-in PostgreSQL compatibility tests (RG_TEST_POSTGRES[_URL])"
    )
