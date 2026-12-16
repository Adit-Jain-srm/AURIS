"""persist exact calculation results and immutable snapshot revisions

Revision ID: 0005
Revises: 0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONType = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("extracted_fields") as batch:
        batch.add_column(sa.Column("value_decimal_exact", sa.Text(), nullable=True))
        batch.add_column(sa.Column("original_value_exact", sa.Text(), nullable=True))
    with op.batch_alter_table("metrics") as batch:
        batch.add_column(sa.Column("exact_value", sa.Text(), nullable=True))
        batch.add_column(sa.Column("formula_id", sa.String(length=128), nullable=True))
        batch.add_column(sa.Column("formula_version", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("calculation_status", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("freshness_status", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("snapshot_hash", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("revision", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("result_payload", JSONType, nullable=True))
        batch.create_unique_constraint(
            "uq_metrics_snapshot", ["run_id", "metric_key", "snapshot_hash"]
        )
        batch.create_unique_constraint(
            "uq_metrics_revision", ["run_id", "metric_key", "revision"]
        )


def downgrade() -> None:
    with op.batch_alter_table("metrics") as batch:
        batch.drop_constraint("uq_metrics_revision", type_="unique")
        batch.drop_constraint("uq_metrics_snapshot", type_="unique")
        for column in (
            "result_payload", "revision", "snapshot_hash", "freshness_status",
            "calculation_status", "formula_version", "formula_id", "exact_value",
        ):
            batch.drop_column(column)
    with op.batch_alter_table("extracted_fields") as batch:
        batch.drop_column("original_value_exact")
        batch.drop_column("value_decimal_exact")
