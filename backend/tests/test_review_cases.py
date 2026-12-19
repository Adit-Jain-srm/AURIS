from __future__ import annotations

import shutil
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import test_policy_orchestration as orchestration_fixtures
from alembic.config import Config
from sqlalchemy import delete, inspect, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session
from test_policy_snapshots import _generation, capture

from alembic import command
from app.config import get_settings
from app.db import make_engine
from app.extraction.service import ReviewedRunError, aggregate_outputs
from app.models import (
    AppendOnlyViolation,
    ExceptionKind,
    ExceptionStatus,
    ExtractedField,
    ExtractionMethod,
    FieldRole,
    PolicyEvaluationBatch,
    ReviewAction,
    ReviewCase,
    ReviewCaseStatus,
    ReviewDisposition,
    ReviewEvent,
    ReviewException,
    Run,
    Severity,
    ValidationStatus,
)
from app.policy.canonical import canonical_json, seal_digest, strict_json_loads
from app.policy.review_cases import (
    ReviewCaseAnchorMismatch,
    StaleReviewCaseRevision,
    append_review_case_event,
    create_review_case,
    get_review_case,
)
from app.policy.review_contracts import (
    FactReviewTarget,
    FindingReviewTarget,
    PolicyEvaluationReviewTarget,
    build_review_anchor,
)
from app.policy.snapshot_contracts import CapturedFinding, SealReference
from app.schemas import ReviewCaseEventAppend

generation = orchestration_fixtures.generation
session = orchestration_fixtures.session
source_capture = capture


def _ensure_run(db: Session, run_id: UUID) -> None:
    if db.get(Run, run_id) is None:
        db.add(Run(id=run_id, thread_id="review-case", document_ids=[]))
        db.flush()


def _fact_anchor(generation):
    fact = generation.canonical_facts[0]
    target = FactReviewTarget(
        run_id=generation.run_id,
        generation=SealReference(record_id=generation.generation_id, sha256=generation.digest()),
        fact_id=fact.fact_id,
        role=fact.role,
    )
    return build_review_anchor(target, generation)


def _finding_anchor(generation):
    candidate = generation.candidates[0]
    evidence_id = candidate.evidence_id
    finding = CapturedFinding(
        finding_id=uuid4(),
        kind=ExceptionKind.SOURCE_CONFLICT,
        severity=Severity.CONDITIONAL,
        status=ExceptionStatus.OPEN,
        field_key=candidate.field_key,
        title="Synthetic captured finding",
        detail="Review test anchor",
        candidate_ids=(candidate.fact_id,),
        evidence_ids=(evidence_id,) if evidence_id else (),
    )
    generation = generation.model_copy(update={"findings": (finding,)})
    target = FindingReviewTarget(
        run_id=generation.run_id,
        generation=SealReference(record_id=generation.generation_id, sha256=generation.digest()),
        finding_id=finding.finding_id,
    )
    return build_review_anchor(target, generation)


def _policy_anchor(db, generation):
    registry = orchestration_fixtures._registry(CAP="0")
    invocation = orchestration_fixtures._invocation(registry, generation, "CAP")
    row = orchestration_fixtures.evaluate_and_persist(db, registry, generation, [invocation])
    entry = strict_json_loads(row.payload)["evaluations"][0]
    target = PolicyEvaluationReviewTarget(
        run_id=generation.run_id,
        generation=SealReference(record_id=generation.generation_id, sha256=generation.digest()),
        policy_batch_id=row.id,
        rule_id="CAP",
        rule_version="test-1",
        resolution=SealReference.model_validate_json(canonical_json(entry["resolution_seal"])),
        entry_sha256=seal_digest("auris.review-evaluation-entry.v1", entry),
    )
    anchor = build_review_anchor(
        target,
        generation,
        policy_batch_id=row.id,
        policy_batch_payload=row.payload,
        policy_batch_request_hash=row.request_hash,
    )
    return anchor, row


def _persist(db, anchor):
    return create_review_case(db, anchor.canonical_bytes().decode(), anchor.digest())


@pytest.mark.parametrize("target_kind", ["finding", "fact", "policy_evaluation"])
def test_review_case_persists_each_anchor_target(session, generation, source_capture, target_kind):
    if target_kind == "finding":
        anchor = _finding_anchor(_generation(source_capture))
        _ensure_run(session, anchor.target.run_id)
    elif target_kind == "fact":
        anchor = _fact_anchor(generation)
    else:
        anchor, _ = _policy_anchor(session, generation)
    case = _persist(session, anchor)
    session.commit()

    loaded = get_review_case(session, case.id)
    assert loaded.target_kind == target_kind
    assert loaded.anchor_payload == anchor.canonical_bytes().decode()
    assert loaded.anchor_sha256 == anchor.digest()
    assert loaded.status == ReviewCaseStatus.OPEN
    assert loaded.disposition == ReviewDisposition.PENDING
    assert loaded.revision == 0


def test_invalid_anchor_is_rejected_before_persistence(session, generation):
    anchor = _fact_anchor(generation)
    with pytest.raises(ValueError, match="seal digest mismatch"):
        create_review_case(session, anchor.canonical_bytes().decode(), "f" * 64)
    assert session.scalars(select(ReviewCase)).all() == []


def test_case_creation_is_idempotent_for_exact_run_and_target(session, generation):
    anchor = _fact_anchor(generation)
    first = _persist(session, anchor)
    second = _persist(session, anchor)
    assert second.id == first.id
    assert session.scalars(select(ReviewCase)).all() == [first]


def test_same_target_with_different_captured_anchor_is_not_silently_reused(session, generation):
    anchor = _fact_anchor(generation)
    first = _persist(session, anchor)
    packet = strict_json_loads(anchor.canonical_bytes().decode())
    canonical = next(fact for fact in packet["facts"] if fact["role"] == "canonical")
    candidate = next(
        fact for fact in packet["facts"] if fact["fact_id"] == canonical["selected_candidate_id"]
    )
    canonical["raw_value"] = candidate["raw_value"] = "altered captured text"
    payload = canonical_json(packet).decode()
    digest = seal_digest("auris.review-case-anchor.v1", packet)

    with pytest.raises(ReviewCaseAnchorMismatch, match="different anchor"):
        create_review_case(session, payload, digest)
    assert get_review_case(session, first.id).anchor_payload == anchor.canonical_bytes().decode()


def test_different_generation_has_a_distinct_target_fingerprint(session, generation):
    first_anchor = _fact_anchor(generation)
    changed_generation = generation.model_copy(update={"generation_id": uuid4()})
    second_anchor = _fact_anchor(changed_generation)
    first = _persist(session, first_anchor)
    second = _persist(session, second_anchor)
    assert first.target_key != second.target_key
    assert first.id != second.id


def test_case_revision_and_event_are_atomic_and_stale_revisions_reject(session, generation):
    case = _persist(session, _fact_anchor(generation))
    event_data = ReviewCaseEventAppend(
        expected_revision=0,
        actor_ref="unverified-test-reference",
        action=ReviewAction.CONFIRM,
        rationale="Recorded for persistence testing",
        status=ReviewCaseStatus.IN_REVIEW,
        disposition=ReviewDisposition.CONFIRMED,
    )
    updated, event_row = append_review_case_event(session, case.id, event_data)
    session.commit()
    assert updated.revision == event_row.case_revision == 1
    assert updated.status == ReviewCaseStatus.IN_REVIEW
    assert updated.disposition == ReviewDisposition.CONFIRMED
    assert event_row.before == {"status": "open", "disposition": "pending", "revision": 0}
    assert event_row.after == {
        "status": "in_review",
        "disposition": "confirmed",
        "revision": 1,
    }
    with pytest.raises(StaleReviewCaseRevision):
        append_review_case_event(session, case.id, event_data)
    assert (
        len(session.scalars(select(ReviewEvent).where(ReviewEvent.review_case_id == case.id)).all())
        == 1
    )


def test_event_insert_failure_rolls_back_projection_update(session, generation):
    case = _persist(session, _fact_anchor(generation))
    session.execute(
        text(
            "CREATE TEMP TRIGGER reject_review_event BEFORE INSERT ON review_events "
            "BEGIN SELECT RAISE(ABORT, 'forced event failure'); END"
        )
    )
    event_data = ReviewCaseEventAppend(
        expected_revision=0,
        actor_ref="unverified-test-reference",
        action=ReviewAction.CONFIRM,
        rationale="Verify savepoint rollback",
        status=ReviewCaseStatus.CLOSED,
        disposition=ReviewDisposition.CONFIRMED,
    )
    with pytest.raises(IntegrityError):
        append_review_case_event(session, case.id, event_data)
    assert get_review_case(session, case.id).revision == 0
    assert (
        session.scalars(select(ReviewEvent).where(ReviewEvent.review_case_id == case.id)).all()
        == []
    )


def test_comment_is_an_event_not_a_disposition_change(session, generation):
    case = _persist(session, _fact_anchor(generation))
    event_data = ReviewCaseEventAppend(
        expected_revision=0,
        actor_ref="unverified-test-reference",
        action=ReviewAction.COMMENT,
        rationale="A comment preserves the disposition",
        status=ReviewCaseStatus.OPEN,
        disposition=ReviewDisposition.PENDING,
    )
    updated, event_row = append_review_case_event(session, case.id, event_data)
    assert updated.disposition == ReviewDisposition.PENDING
    assert event_row.action == ReviewAction.COMMENT
    with pytest.raises(ValueError, match="comment events cannot change"):
        append_review_case_event(
            session,
            case.id,
            event_data.model_copy(
                update={"expected_revision": 1, "disposition": ReviewDisposition.WAIVED}
            ),
        )


def test_run_deletion_is_restricted_by_review_case(session, generation):
    case = _persist(session, _fact_anchor(generation))
    session.commit()
    with pytest.raises(IntegrityError):
        session.execute(delete(Run).where(Run.id == case.run_id))
        session.commit()
    session.rollback()
    assert session.get(Run, case.run_id) is not None
    assert session.get(ReviewCase, case.id) is not None


def test_rerun_with_review_event_is_rejected_without_mutating_case_or_event(
    session, generation, settings
):
    anchor = _fact_anchor(generation)
    case = _persist(session, anchor)
    event_data = ReviewCaseEventAppend(
        expected_revision=0,
        actor_ref="unverified-test-reference",
        action=ReviewAction.COMMENT,
        rationale="Historical note before extraction rerun",
        status=ReviewCaseStatus.OPEN,
        disposition=ReviewDisposition.PENDING,
    )
    _, event_row = append_review_case_event(session, case.id, event_data)
    old_exception = ReviewException(
        id=uuid4(),
        run_id=case.run_id,
        kind=ExceptionKind.SOURCE_CONFLICT,
        severity=Severity.CONDITIONAL,
        status=ExceptionStatus.OPEN,
        title="old machine finding",
        detail="will be replaced by aggregate_outputs",
        evidence_ids=[],
        candidate_ids=[],
    )
    old_field = ExtractedField(
        id=anchor.target.fact_id,
        run_id=case.run_id,
        field_key="review.test",
        role=FieldRole.CANONICAL,
        raw_value="old",
        method=ExtractionMethod.MANUAL,
        validation_status=ValidationStatus.VALID,
    )
    session.add_all([old_exception, old_field])
    session.commit()

    with pytest.raises(ReviewedRunError, match="reviewer decisions"):
        aggregate_outputs(session, settings, case.run_id, [])
    assert session.get(ReviewException, old_exception.id) is not None
    assert session.get(ExtractedField, old_field.id) is not None
    retained = get_review_case(session, case.id)
    assert retained.anchor_payload == anchor.canonical_bytes().decode()
    assert retained.anchor_sha256 == anchor.digest()
    assert (
        session.get(ReviewEvent, event_row.id).rationale
        == "Historical note before extraction rerun"
    )


def test_disposition_does_not_change_machine_fact_or_policy_result(session, generation):
    anchor, batch = _policy_anchor(session, generation)
    case = _persist(session, anchor)
    canonical = generation.canonical_facts[0]
    field = ExtractedField(
        id=canonical.fact_id,
        run_id=case.run_id,
        field_key=canonical.field_key,
        role=FieldRole.CANONICAL,
        raw_value=canonical.raw_value,
        method=canonical.method or ExtractionMethod.MANUAL,
        validation_status=ValidationStatus.VALID,
    )
    session.add(field)
    session.flush()
    payload_before = session.get(PolicyEvaluationBatch, batch.id).payload
    _, event_row = append_review_case_event(
        session,
        case.id,
        ReviewCaseEventAppend(
            expected_revision=0,
            actor_ref="unverified-test-reference",
            action=ReviewAction.WAIVE,
            rationale="Disposition remains separate from machine result",
            status=ReviewCaseStatus.CLOSED,
            disposition=ReviewDisposition.WAIVED,
        ),
    )
    session.commit()
    assert (
        session.get(ExtractedField, canonical.fact_id).validation_status == ValidationStatus.VALID
    )
    assert session.get(PolicyEvaluationBatch, batch.id).payload == payload_before
    assert strict_json_loads(payload_before)["evaluations"][0]["result"]["outcome"] == "pass"
    assert event_row.after["disposition"] == "waived"


def test_orm_event_and_anchor_immutability_guards(session, generation):
    case = _persist(session, _fact_anchor(generation))
    legacy = ReviewEvent(
        id=uuid4(),
        actor="legacy-analyst",
        action=ReviewAction.COMMENT,
        target_type="document",
        target_id="old-target",
        rationale="legacy event remains supported",
    )
    session.add(legacy)
    session.commit()
    legacy.rationale = "changed"
    with pytest.raises(AppendOnlyViolation):
        session.commit()
    session.rollback()
    case = get_review_case(session, case.id)
    case.anchor_payload = "{}"
    with pytest.raises(AppendOnlyViolation):
        session.commit()
    session.rollback()


def _migration_test_config(
    tmp_path: Path,
    *,
    inject_failure_revision: bool = False,
    inject_fk_violation_revision: bool = False,
) -> Config:
    backend_dir = Path(__file__).resolve().parents[1]
    source = backend_dir / "alembic"
    script_dir = tmp_path / "alembic"
    shutil.copytree(source, script_dir, ignore=shutil.ignore_patterns("__pycache__"))

    if inject_failure_revision:
        (script_dir / "versions" / "0010_injected_failure.py").write_text(
            "from alembic import op\n"
            "import sqlalchemy as sa\n"
            "revision = '0010_injected_failure'\n"
            "down_revision = '0009'\n"
            "branch_labels = None\n"
            "depends_on = None\n"
            "def upgrade():\n"
            "    op.create_table('migration_failure_probe', "
            "sa.Column('id', sa.Integer(), primary_key=True))\n"
            '    op.execute("CREATE TRIGGER injected_failure_guard BEFORE UPDATE '
            "ON review_events BEGIN SELECT RAISE(ABORT, 'guard'); END\")\n"
            "    raise RuntimeError('injected migration failure')\n"
            "def downgrade():\n"
            "    op.drop_table('migration_failure_probe')\n"
        )

    if inject_fk_violation_revision:
        (script_dir / "versions" / "0010_injected_fk_violation.py").write_text(
            "from alembic import op\n"
            "import sqlalchemy as sa\n"
            "revision = '0010_injected_fk_violation'\n"
            "down_revision = '0009'\n"
            "branch_labels = None\n"
            "depends_on = None\n"
            "def upgrade():\n"
            "    connection = op.get_bind()\n"
            "    if connection.exec_driver_sql('PRAGMA foreign_keys').scalar_one() != 0:\n"
            "        raise RuntimeError('foreign keys were not disabled for migration')\n"
            "    op.create_table('fk_violation_probe',\n"
            "        sa.Column('id', sa.Integer(), primary_key=True),\n"
            "        sa.Column('run_id', sa.Uuid(), sa.ForeignKey('runs.id'), nullable=False))\n"
            '    op.execute("INSERT INTO fk_violation_probe (id, run_id) VALUES '
            "(1, '00000000-0000-0000-0000-000000000000')\")\n"
            "def downgrade():\n"
            "    op.drop_table('fk_violation_probe')\n"
        )

    config_text = (backend_dir / "alembic.ini").read_text()
    config_text = config_text.replace(
        "script_location = %(here)s/alembic", f"script_location = {script_dir.as_posix()}"
    )
    config_path = tmp_path / "alembic.ini"
    config_path.write_text(config_text)
    return Config(str(config_path))


def _migration_seed_with_incoming_references(engine):
    run_id, event_id = uuid4(), uuid4()
    sign_off_id, propagation_id = uuid4(), uuid4()
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO runs (id, status, thread_id, document_ids, created_at, updated_at) "
                "VALUES (:id, 'created', 'migration-test', '[]', '2026-12-18', '2026-12-18')"
            ),
            {"id": run_id.hex},
        )
        connection.execute(
            text(
                "INSERT INTO review_events "
                "(id, run_id, exception_id, actor, action, target_type, target_id, "
                "before, after, rationale, created_at) "
                "VALUES (:id, :run_id, NULL, 'legacy-actor', 'comment', 'run', 'legacy', "
                "NULL, NULL, 'pre-migration event', '2026-12-18 00:00:00')"
            ),
            {"id": event_id.hex, "run_id": run_id.hex},
        )
        connection.execute(
            text(
                "INSERT INTO sign_offs "
                "(id, run_id, stage, status, actor, rationale, content_hash, event_id, created_at) "
                "VALUES (:id, :run_id, 'maker', 'active', 'reviewer', 'rationale', :hash, "
                ":event_id, '2026-12-18 00:00:00')"
            ),
            {
                "id": sign_off_id.hex,
                "run_id": run_id.hex,
                "hash": "a" * 64,
                "event_id": event_id.hex,
            },
        )
        connection.execute(
            text(
                "INSERT INTO change_propagations "
                "(id, run_id, trigger_event_id, changed_fields, effects, created_at) "
                "VALUES (:id, :run_id, :event_id, '[\"field\"]', '{\"metrics\":[]}', "
                "'2026-12-18 00:00:00')"
            ),
            {"id": propagation_id.hex, "run_id": run_id.hex, "event_id": event_id.hex},
        )
    return run_id, event_id, sign_off_id, propagation_id


def _assert_sqlite_integrity(engine) -> None:
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        assert connection.exec_driver_sql("PRAGMA foreign_key_check").all() == []


def _assert_incoming_references(engine, event_id, sign_off_id, propagation_id) -> None:
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT event_id FROM sign_offs WHERE id=:id"), {"id": sign_off_id.hex}
            ).scalar_one()
            == event_id.hex
        )
        assert (
            connection.execute(
                text("SELECT trigger_event_id FROM change_propagations WHERE id=:id"),
                {"id": propagation_id.hex},
            ).scalar_one()
            == event_id.hex
        )
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        assert connection.exec_driver_sql("PRAGMA foreign_key_check").all() == []


def _assert_incoming_foreign_keys(engine) -> None:
    inspector = inspect(engine)
    for table, column in (
        ("sign_offs", "event_id"),
        ("change_propagations", "trigger_event_id"),
    ):
        assert any(
            fk["constrained_columns"] == [column]
            and fk["referred_table"] == "review_events"
            and fk["referred_columns"] == ["id"]
            for fk in inspector.get_foreign_keys(table)
        )


def test_review_case_migration_upgrade_downgrade_reupgrade(tmp_path, monkeypatch):
    database_url = f"sqlite:///{tmp_path / 'review-cases-migration.db'}"
    monkeypatch.setenv("AURIS_DATABASE_URL", database_url)
    get_settings.cache_clear()
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    try:
        command.upgrade(config, "0008")
        engine = make_engine(database_url)
        run_id, event_id, sign_off_id, propagation_id = _migration_seed_with_incoming_references(
            engine
        )
        _assert_sqlite_integrity(engine)
        engine.dispose()

        command.upgrade(config, "0009")
        engine = make_engine(database_url)
        inspector = inspect(engine)
        assert "review_cases" in inspector.get_table_names()
        assert any(
            fk["name"] == "review_cases_run_id_fkey" and fk["options"].get("ondelete") == "RESTRICT"
            for fk in inspector.get_foreign_keys("review_cases")
        )
        assert {"review_case_id", "case_revision", "actor_ref"} <= {
            col["name"] for col in inspector.get_columns("review_events")
        }
        assert any(
            constraint["name"] == "uq_policy_evaluation_batch_id_run"
            for constraint in inspector.get_unique_constraints("policy_evaluation_batches")
        )
        triggers = {
            row[0]
            for row in engine.connect()
            .exec_driver_sql("SELECT name FROM sqlite_master WHERE type='trigger'")
            .all()
        }
        assert {
            "review_events_no_update",
            "review_events_no_delete",
            "review_cases_immutable_anchor",
            "review_cases_no_delete",
        } <= triggers
        _assert_incoming_foreign_keys(engine)
        _assert_incoming_references(engine, event_id, sign_off_id, propagation_id)

        with Session(engine) as db:
            legacy = db.get(ReviewEvent, event_id)
            assert legacy is not None and legacy.rationale == "pre-migration event"
            assert legacy.review_case_id is legacy.case_revision is legacy.actor_ref is None

            case_id = uuid4()
            db.execute(
                text(
                    "INSERT INTO review_cases "
                    "(id, run_id, target_kind, target_key, generation_id, generation_sha256, "
                    "finding_id, fact_id, policy_batch_id, anchor_schema_version, anchor_payload, "
                    "anchor_sha256, status, disposition, revision, created_at, updated_at) "
                    "VALUES (:id, :run_id, 'fact', :target_key, :generation_id, :generation_hash, "
                    "NULL, :fact_id, NULL, 'auris.review-case-anchor/1', '{}', :anchor_hash, "
                    "'open', 'pending', 0, '2026-12-18 00:00:00', '2026-12-18 00:00:00')"
                ),
                {
                    "id": case_id.hex,
                    "run_id": run_id.hex,
                    "target_key": "1" * 64,
                    "generation_id": uuid4().hex,
                    "generation_hash": "2" * 64,
                    "fact_id": uuid4().hex,
                    "anchor_hash": "3" * 64,
                },
            )
            db.commit()
            with pytest.raises(DBAPIError):
                db.execute(
                    text("UPDATE review_events SET rationale='tampered' WHERE id=:id"),
                    {"id": event_id.hex},
                )
                db.commit()
            db.rollback()
            with pytest.raises(DBAPIError):
                db.execute(
                    text("DELETE FROM review_events WHERE id=:id"),
                    {"id": event_id.hex},
                )
                db.commit()
            db.rollback()
            with pytest.raises(DBAPIError):
                db.execute(
                    text("UPDATE review_cases SET anchor_payload='tampered' WHERE id=:id"),
                    {"id": case_id.hex},
                )
                db.commit()
            db.rollback()
            db.execute(
                text("UPDATE review_cases SET status='closed' WHERE id=:id"),
                {"id": case_id.hex},
            )
            db.commit()
            with pytest.raises(DBAPIError):
                db.execute(text("DELETE FROM review_cases WHERE id=:id"), {"id": case_id.hex})
                db.commit()
            db.rollback()
        engine.dispose()

        command.downgrade(config, "0008")
        engine = make_engine(database_url)
        inspector = inspect(engine)
        assert "review_cases" not in inspector.get_table_names()
        assert not {"review_case_id", "case_revision", "actor_ref"} & {
            col["name"] for col in inspector.get_columns("review_events")
        }
        _assert_incoming_foreign_keys(engine)
        _assert_incoming_references(engine, event_id, sign_off_id, propagation_id)
        engine.dispose()

        command.upgrade(config, "0009")
        engine = make_engine(database_url)
        assert "review_cases" in inspect(engine).get_table_names()
        _assert_incoming_foreign_keys(engine)
        _assert_incoming_references(engine, event_id, sign_off_id, propagation_id)
        engine.dispose()
    finally:
        get_settings.cache_clear()


def test_failed_sqlite_migration_rolls_back_and_can_be_retried(tmp_path, monkeypatch):
    database_url = f"sqlite:///{tmp_path / 'review-cases-failure.db'}"
    monkeypatch.setenv("AURIS_DATABASE_URL", database_url)
    get_settings.cache_clear()
    config = _migration_test_config(tmp_path, inject_failure_revision=True)
    try:
        command.upgrade(config, "0008")
        engine = make_engine(database_url)
        _, event_id, sign_off_id, propagation_id = _migration_seed_with_incoming_references(engine)
        _assert_sqlite_integrity(engine)
        engine.dispose()

        with pytest.raises(RuntimeError, match="injected migration failure"):
            command.upgrade(config, "0010_injected_failure")

        engine = make_engine(database_url)
        with engine.connect() as connection:
            assert (
                connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
                == "0008"
            )
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
            assert connection.exec_driver_sql("PRAGMA foreign_key_check").all() == []
            tables = {
                row[0]
                for row in connection.exec_driver_sql(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            columns = {
                row[1] for row in connection.exec_driver_sql("PRAGMA table_info(review_events)")
            }
            triggers = {
                row[0]
                for row in connection.exec_driver_sql(
                    "SELECT name FROM sqlite_master WHERE type='trigger'"
                )
            }
            assert "review_cases" not in tables
            assert "migration_failure_probe" not in tables
            assert not any(name.startswith("_alembic_tmp_") for name in tables)
            assert not {"review_case_id", "case_revision", "actor_ref"} & columns
            assert (
                not {
                    "review_events_no_update",
                    "review_events_no_delete",
                    "review_cases_immutable_anchor",
                    "review_cases_no_delete",
                    "injected_failure_guard",
                }
                & triggers
            )
        _assert_incoming_references(engine, event_id, sign_off_id, propagation_id)
        _assert_incoming_foreign_keys(engine)
        engine.dispose()

        command.upgrade(config, "0009")
        engine = make_engine(database_url)
        assert "review_cases" in inspect(engine).get_table_names()
        _assert_incoming_references(engine, event_id, sign_off_id, propagation_id)
        _assert_incoming_foreign_keys(engine)
        engine.dispose()
    finally:
        get_settings.cache_clear()


def test_sqlite_fk_check_failure_rolls_back_and_can_be_retried(tmp_path, monkeypatch):
    database_url = f"sqlite:///{tmp_path / 'review-cases-fk-violation.db'}"
    monkeypatch.setenv("AURIS_DATABASE_URL", database_url)
    get_settings.cache_clear()
    config = _migration_test_config(tmp_path, inject_fk_violation_revision=True)
    try:
        command.upgrade(config, "0008")
        engine = make_engine(database_url)
        _, event_id, sign_off_id, propagation_id = _migration_seed_with_incoming_references(engine)
        _assert_sqlite_integrity(engine)
        engine.dispose()

        with pytest.raises(RuntimeError, match="SQLite foreign-key violations after migration"):
            command.upgrade(config, "0010_injected_fk_violation")

        engine = make_engine(database_url)
        with engine.connect() as connection:
            assert (
                connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
                == "0008"
            )
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
            assert connection.exec_driver_sql("PRAGMA foreign_key_check").all() == []
            tables = {
                row[0]
                for row in connection.exec_driver_sql(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            columns = {
                row[1] for row in connection.exec_driver_sql("PRAGMA table_info(review_events)")
            }
            triggers = {
                row[0]
                for row in connection.exec_driver_sql(
                    "SELECT name FROM sqlite_master WHERE type='trigger'"
                )
            }
            assert "fk_violation_probe" not in tables
            assert "review_cases" not in tables
            assert not any(name.startswith("_alembic_tmp_") for name in tables)
            assert not {"review_case_id", "case_revision", "actor_ref"} & columns
            assert (
                not {
                    "review_events_no_update",
                    "review_events_no_delete",
                    "review_cases_immutable_anchor",
                    "review_cases_no_delete",
                }
                & triggers
            )
        _assert_incoming_references(engine, event_id, sign_off_id, propagation_id)
        _assert_incoming_foreign_keys(engine)
        engine.dispose()

        command.upgrade(config, "0009")
        engine = make_engine(database_url)
        assert "review_cases" in inspect(engine).get_table_names()
        _assert_sqlite_integrity(engine)
        _assert_incoming_references(engine, event_id, sign_off_id, propagation_id)
        _assert_incoming_foreign_keys(engine)
        engine.dispose()
    finally:
        get_settings.cache_clear()
