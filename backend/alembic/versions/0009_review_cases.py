"""Add durable review cases and case-linked append-only events.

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


def _create_guards() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute(
            "CREATE TRIGGER review_events_no_update BEFORE UPDATE ON review_events "
            "BEGIN SELECT RAISE(ABORT, 'review_events is append-only'); END"
        )
        op.execute(
            "CREATE TRIGGER review_events_no_delete BEFORE DELETE ON review_events "
            "BEGIN SELECT RAISE(ABORT, 'review_events is append-only'); END"
        )
        immutable_columns = (
            "run_id, target_kind, target_key, generation_id, generation_sha256, finding_id, "
            "fact_id, policy_batch_id, anchor_schema_version, anchor_payload, anchor_sha256"
        )
        changed = " OR ".join(
            f"OLD.{column} IS NOT NEW.{column}" for column in immutable_columns.split(", ")
        )
        op.execute(
            "CREATE TRIGGER review_cases_immutable_anchor BEFORE UPDATE ON review_cases "
            f"WHEN {changed} BEGIN SELECT RAISE(ABORT, 'review case anchor is immutable'); END"
        )
        op.execute(
            "CREATE TRIGGER review_cases_no_delete BEFORE DELETE ON review_cases "
            "BEGIN SELECT RAISE(ABORT, 'review cases are durable'); END"
        )
        return
    if dialect == "postgresql":
        op.execute(
            "CREATE FUNCTION auris_review_event_append_only() RETURNS trigger "
            "LANGUAGE plpgsql AS $$ BEGIN "
            "RAISE EXCEPTION 'review_events is append-only'; END $$"
        )
        op.execute(
            "CREATE TRIGGER review_events_append_only BEFORE UPDATE OR DELETE ON review_events "
            "FOR EACH ROW EXECUTE FUNCTION auris_review_event_append_only()"
        )
        op.execute(
            "CREATE FUNCTION auris_review_case_guard() RETURNS trigger LANGUAGE plpgsql AS $$ "
            "BEGIN IF TG_OP = 'DELETE' THEN "
            "RAISE EXCEPTION 'review cases are durable'; END IF; "
            "IF ROW(OLD.run_id, OLD.target_kind, OLD.target_key, OLD.generation_id, "
            "OLD.generation_sha256, OLD.finding_id, OLD.fact_id, OLD.policy_batch_id, "
            "OLD.anchor_schema_version, OLD.anchor_payload, OLD.anchor_sha256) IS DISTINCT FROM "
            "ROW(NEW.run_id, NEW.target_kind, NEW.target_key, NEW.generation_id, "
            "NEW.generation_sha256, NEW.finding_id, NEW.fact_id, NEW.policy_batch_id, "
            "NEW.anchor_schema_version, NEW.anchor_payload, NEW.anchor_sha256) THEN "
            "RAISE EXCEPTION 'review case anchor is immutable'; END IF; RETURN NEW; END $$"
        )
        op.execute(
            "CREATE TRIGGER review_cases_guard BEFORE UPDATE OR DELETE ON review_cases "
            "FOR EACH ROW EXECUTE FUNCTION auris_review_case_guard()"
        )
        return
    raise RuntimeError(f"unsupported database dialect for review-case guards: {dialect}")


def _drop_guards() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        for trigger in (
            "review_events_no_update",
            "review_events_no_delete",
            "review_cases_immutable_anchor",
            "review_cases_no_delete",
        ):
            op.execute(f"DROP TRIGGER {trigger}")
        return
    if dialect == "postgresql":
        op.execute("DROP TRIGGER review_events_append_only ON review_events")
        op.execute("DROP FUNCTION auris_review_event_append_only()")
        op.execute("DROP TRIGGER review_cases_guard ON review_cases")
        op.execute("DROP FUNCTION auris_review_case_guard()")
        return
    raise RuntimeError(f"unsupported database dialect for review-case guards: {dialect}")


def upgrade() -> None:
    with op.batch_alter_table("policy_evaluation_batches") as batch:
        batch.create_unique_constraint("uq_policy_evaluation_batch_id_run", ["id", "run_id"])

    op.create_table(
        "review_cases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("target_kind", sa.String(length=32), nullable=False),
        sa.Column("target_key", sa.String(length=64), nullable=False),
        sa.Column("generation_id", sa.Uuid(), nullable=False),
        sa.Column("generation_sha256", sa.String(length=64), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=True),
        sa.Column("fact_id", sa.Uuid(), nullable=True),
        sa.Column("policy_batch_id", sa.Uuid(), nullable=True),
        sa.Column("anchor_schema_version", sa.String(length=64), nullable=False),
        sa.Column("anchor_payload", sa.Text(), nullable=False),
        sa.Column("anchor_sha256", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("disposition", sa.String(length=32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(target_kind = 'finding' AND finding_id IS NOT NULL AND fact_id IS NULL "
            "AND policy_batch_id IS NULL) OR "
            "(target_kind = 'fact' AND finding_id IS NULL AND fact_id IS NOT NULL "
            "AND policy_batch_id IS NULL) OR "
            "(target_kind = 'policy_evaluation' AND finding_id IS NULL AND fact_id IS NULL "
            "AND policy_batch_id IS NOT NULL)",
            name="ck_review_cases_target_shape",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'in_review', 'closed')", name="ck_review_cases_status"
        ),
        sa.CheckConstraint(
            "disposition IN ('pending', 'confirmed', 'corrected', 'rejected', 'waived')",
            name="ck_review_cases_disposition",
        ),
        sa.CheckConstraint("revision >= 0", name="ck_review_cases_revision_nonnegative"),
        sa.CheckConstraint(
            "length(generation_sha256) = 64", name="ck_review_cases_generation_hash"
        ),
        sa.CheckConstraint("length(anchor_sha256) = 64", name="ck_review_cases_anchor_hash"),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.id"], name="review_cases_run_id_fkey", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["policy_batch_id", "run_id"],
            ["policy_evaluation_batches.id", "policy_evaluation_batches.run_id"],
            name="review_cases_policy_batch_run_fkey",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "target_key", name="uq_review_cases_run_target"),
        sa.UniqueConstraint("id", "run_id", name="uq_review_cases_id_run"),
    )
    op.create_index("ix_review_cases_run_status", "review_cases", ["run_id", "status"])

    with op.batch_alter_table("review_events") as batch:
        batch.add_column(sa.Column("review_case_id", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("case_revision", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("actor_ref", sa.String(length=128), nullable=True))
        batch.create_unique_constraint(
            "uq_review_events_case_revision", ["review_case_id", "case_revision"]
        )
        batch.create_foreign_key(
            "review_events_case_run_fkey",
            "review_cases",
            ["review_case_id", "run_id"],
            ["id", "run_id"],
            ondelete="RESTRICT",
        )
        batch.create_check_constraint(
            "ck_review_events_case_context",
            "(review_case_id IS NULL AND case_revision IS NULL AND actor_ref IS NULL) OR "
            "(review_case_id IS NOT NULL AND case_revision IS NOT NULL "
            "AND case_revision > 0 AND actor_ref IS NOT NULL)",
        )

    _create_guards()


def downgrade() -> None:
    _drop_guards()
    with op.batch_alter_table("review_events") as batch:
        batch.drop_constraint("ck_review_events_case_context", type_="check")
        batch.drop_constraint("review_events_case_run_fkey", type_="foreignkey")
        batch.drop_constraint("uq_review_events_case_revision", type_="unique")
        batch.drop_column("actor_ref")
        batch.drop_column("case_revision")
        batch.drop_column("review_case_id")
    op.drop_index("ix_review_cases_run_status", table_name="review_cases")
    op.drop_table("review_cases")
    with op.batch_alter_table("policy_evaluation_batches") as batch:
        batch.drop_constraint("uq_policy_evaluation_batch_id_run", type_="unique")
