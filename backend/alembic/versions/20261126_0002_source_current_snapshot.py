"""sources: current snapshot pointer + last retrieval time

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-26 18:00:00

``source_snapshots`` are immutable and deduplicated per (source_id, content_hash), so "the
snapshot with the newest retrieved_at" is not necessarily the content the source currently
serves (A -> B -> A). The worker therefore records which snapshot the latest successful
fetch/extraction produced, and when that retrieval happened.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0002'
down_revision: Union[str, None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('sources', schema=None) as batch_op:
        batch_op.add_column(sa.Column('current_snapshot_id', sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column('retrieved_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('sources', schema=None) as batch_op:
        batch_op.drop_column('retrieved_at')
        batch_op.drop_column('current_snapshot_id')
