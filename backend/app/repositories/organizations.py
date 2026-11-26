"""Organizations, users and memberships.

Users are global; everything reached through a membership is scoped by organization.
"""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError
from app.models import Membership, Organization, Role, User


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "org"


def get_organization(session: Session, org_id: str) -> Organization | None:
    return session.get(Organization, org_id)


def get_organization_by_slug(session: Session, slug: str) -> Organization | None:
    return session.execute(select(Organization).where(Organization.slug == slug)).scalar_one_or_none()


def create_organization(session: Session, *, name: str, slug: str | None = None) -> Organization:
    """Create an organization; when ``slug`` is omitted a unique one is derived from ``name``."""
    if slug is not None:
        if get_organization_by_slug(session, slug) is not None:
            raise ConflictError("Organization slug already exists", code="slug_taken")
        final_slug = slug
    else:
        base = slugify(name)
        final_slug, counter = base, 2
        while get_organization_by_slug(session, final_slug) is not None:
            final_slug = f"{base}-{counter}"
            counter += 1
    org = Organization(name=name, slug=final_slug)
    session.add(org)
    session.flush()
    return org


def get_user(session: Session, user_id: str) -> User | None:
    return session.get(User, user_id)


def get_user_by_email(session: Session, email: str) -> User | None:
    return session.execute(
        select(User).where(User.email == email.strip().lower())
    ).scalar_one_or_none()


def create_user(session: Session, *, email: str, display_name: str | None = None) -> User:
    user = User(email=email.strip().lower(), display_name=display_name)
    session.add(user)
    session.flush()
    return user


def get_membership(session: Session, org_id: str, user_id: str) -> Membership | None:
    return session.execute(
        select(Membership).where(Membership.organization_id == org_id, Membership.user_id == user_id)
    ).scalar_one_or_none()


def add_membership(
    session: Session, *, org_id: str, user_id: str, role: str | Role = Role.VIEWER
) -> Membership:
    if get_membership(session, org_id, user_id) is not None:
        raise ConflictError("User is already a member of this organization", code="already_member")
    membership = Membership(organization_id=org_id, user_id=user_id, role=str(Role(role).value))
    session.add(membership)
    session.flush()
    return membership


def list_memberships_for_user(session: Session, user_id: str) -> list[Membership]:
    """All memberships of a user, oldest first (the first one is the default organization)."""
    return list(
        session.execute(
            select(Membership)
            .where(Membership.user_id == user_id)
            .order_by(Membership.created_at, Membership.id)
        )
        .scalars()
        .all()
    )


def list_members(session: Session, org_id: str) -> list[Membership]:
    return list(
        session.execute(
            select(Membership)
            .where(Membership.organization_id == org_id)
            .order_by(Membership.created_at, Membership.id)
        )
        .scalars()
        .all()
    )
