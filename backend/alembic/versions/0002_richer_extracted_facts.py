"""richer extracted facts

Adds the context a fact needs to be trusted and compared: which entity it is about, its
period end and length, the original (as printed) value, which extractor found it, the page,
the source priority, and (on canonical rows) the candidate it was chosen from. Exceptions
gain the candidate rows they concern.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONType = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
FK_NAME = "fk_extracted_fields_selected_candidate"


def upgrade() -> None:
    # batch_alter_table lets the same migration run on SQLite (local dev) and PostgreSQL.
    with op.batch_alter_table("exceptions") as batch:
        # NOT NULL on a table that may already hold rows needs a default.
        batch.add_column(
            sa.Column("candidate_ids", JSONType, nullable=False, server_default=sa.text("'[]'"))
        )
        batch.add_column(sa.Column("details", JSONType, nullable=True))

    with op.batch_alter_table("extracted_fields") as batch:
        batch.add_column(sa.Column("entity", sa.String(length=256), nullable=True))
        batch.add_column(sa.Column("extractor", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("period_end", sa.Date(), nullable=True))
        batch.add_column(sa.Column("period_months", sa.Integer(), nullable=True))
        batch.add_column(
            sa.Column("original_value", sa.Numeric(precision=38, scale=10), nullable=True)
        )
        batch.add_column(sa.Column("value_date", sa.Date(), nullable=True))
        batch.add_column(sa.Column("page_number", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("source_priority", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("selected_candidate_id", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("details", JSONType, nullable=True))
        batch.drop_index("ix_fields_run_key")
        batch.create_index("ix_fields_run_key", ["run_id", "role", "field_key"], unique=False)
        batch.create_foreign_key(FK_NAME, "extracted_fields", ["selected_candidate_id"], ["id"])


def downgrade() -> None:
    with op.batch_alter_table("extracted_fields") as batch:
        batch.drop_constraint(FK_NAME, type_="foreignkey")
        batch.drop_index("ix_fields_run_key")
        batch.create_index("ix_fields_run_key", ["run_id", "field_key"], unique=False)
        for column in (
            "details",
            "selected_candidate_id",
            "source_priority",
            "page_number",
            "value_date",
            "original_value",
            "period_months",
            "period_end",
            "extractor",
            "entity",
        ):
            batch.drop_column(column)

    with op.batch_alter_table("exceptions") as batch:
        batch.drop_column("details")
        batch.drop_column("candidate_ids")
