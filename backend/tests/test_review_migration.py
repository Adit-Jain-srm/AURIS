"""Both pre-integration branches called their own schema revision 0006."""

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config

from alembic import command
from app import config


def test_upgrade_from_review_only_0006(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    url = f"sqlite:///{(tmp_path / 'review.db').as_posix()}"
    settings = config.Settings(database_url=url)
    monkeypatch.setattr(config, "get_settings", lambda: settings)
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))

    # The old review revision had exactly the 0007 schema minus main's policy table.
    command.upgrade(cfg, "0007")
    engine = sa.create_engine(url)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("DROP TABLE policy_evaluation_batches")
        command.stamp(cfg, "0006")
        command.upgrade(cfg, "0007")
        with engine.connect() as conn:
            assert conn.scalar(sa.text("SELECT version_num FROM alembic_version")) == "0007"
            assert sa.inspect(conn).has_table("policy_evaluation_batches")
            assert sa.inspect(conn).has_table("sign_offs")
    finally:
        engine.dispose()
