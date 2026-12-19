"""Tamper-evident hash chain over review events

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Events recorded before this migration stay without hashes; new ones are chained.
    op.add_column("review_events", sa.Column("prev_hash", sa.String(length=64), nullable=True))
    op.add_column("review_events", sa.Column("event_hash", sa.String(length=64), nullable=True))
    op.create_index("ix_review_events_prev_hash", "review_events", ["prev_hash"])


def downgrade() -> None:
    op.drop_index("ix_review_events_prev_hash", table_name="review_events")
    op.drop_column("review_events", "event_hash")
    op.drop_column("review_events", "prev_hash")
