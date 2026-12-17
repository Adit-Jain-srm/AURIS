"""review orchestration: policy test provenance, sign-offs, report sections, propagation log

Revision ID: 0007
Revises: 0006
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONType = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    # Before integration the review branch also used 0006. These databases already
    # contain this migration's changes, but lack main's policy batch table.
    context = op.get_context()
    if not context.as_sql:
        inspector = sa.inspect(op.get_bind())
        if not inspector.has_table("policy_evaluation_batches"):
            review_tables = {"sign_offs", "report_sections", "change_propagations"}
            review_columns = {"source", "actor", "supersedes_id", "freshness_status", "input_hash", "inputs"}
            if not (
                review_tables <= set(inspector.get_table_names())
                and review_columns <= {c["name"] for c in inspector.get_columns("policy_tests")}
            ):
                raise RuntimeError("Unrecognised revision 0006 schema. Check the database before upgrading.")
            # Reuse the frozen 0006 DDL without altering any review data.
            context.script.get_revision("0006").module.upgrade()
            return

    with op.batch_alter_table("policy_tests") as batch:
        batch.add_column(
            sa.Column("source", sa.String(length=16), server_default="engine", nullable=False)
        )
        batch.add_column(sa.Column("actor", sa.String(length=128), nullable=True))
        batch.add_column(sa.Column("supersedes_id", sa.Uuid(), nullable=True))
        batch.add_column(
            sa.Column(
                "freshness_status", sa.String(length=16), server_default="fresh", nullable=False
            )
        )
        batch.add_column(sa.Column("input_hash", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("inputs", JSONType, nullable=True))
        batch.create_foreign_key(
            "fk_policy_tests_supersedes", "policy_tests", ["supersedes_id"], ["id"]
        )

    op.create_table(
        "sign_offs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("stage", sa.Enum("maker", "checker", "release", name="signoffstage",
                                   native_enum=False, length=32), nullable=False),
        sa.Column("status", sa.Enum("active", "rejected", "invalidated", "superseded",
                                    name="signoffstatus", native_enum=False, length=32),
                  nullable=False),
        sa.Column("actor", sa.String(length=128), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("event_id", sa.Uuid(), nullable=True),
        sa.Column("summary", JSONType, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parent_id"], ["sign_offs.id"], name="fk_sign_offs_parent"),
        sa.ForeignKeyConstraint(["event_id"], ["review_events.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sign_offs_run_stage", "sign_offs", ["run_id", "stage", "status"])

    op.create_table(
        "report_sections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("section_key", sa.String(length=256), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("inputs_hash", sa.String(length=64), nullable=False),
        sa.Column("inputs", JSONType, nullable=False),
        sa.Column("invalidated_reason", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "section_key", name="uq_report_sections_key"),
    )

    op.create_table(
        "change_propagations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("trigger_event_id", sa.Uuid(), nullable=True),
        sa.Column("changed_fields", JSONType, nullable=False),
        sa.Column("effects", JSONType, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["trigger_event_id"], ["review_events.id"]),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("change_propagations")
    op.drop_table("report_sections")
    op.drop_index("ix_sign_offs_run_stage", table_name="sign_offs")
    op.drop_table("sign_offs")
    with op.batch_alter_table("policy_tests") as batch:
        batch.drop_constraint("fk_policy_tests_supersedes", type_="foreignkey")
        for column in ("inputs", "input_hash", "freshness_status", "supersedes_id", "actor",
                       "source"):
            batch.drop_column(column)
