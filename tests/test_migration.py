"""Alembic migration: upgrade creates the schema, downgrade removes it."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

ROOT = Path(__file__).resolve().parents[1]

BUSINESS_TABLES = {
    "calibration_run",
    "weight_version",
    "notification",
    "health_recalc_job",
}
AUDIT_COLUMNS = {"id", "org_id", "site_id", "created_at", "created_by", "updated_at", "deleted_at"}


def _config(url: str) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", url)
    return config


def _url(tmp_path: Path) -> str:
    return "sqlite+pysqlite:///" + (tmp_path / "migrated.db").as_posix()


def test_upgrade_head_creates_schema(tmp_path):
    url = _url(tmp_path)
    command.upgrade(_config(url), "head")

    inspector = inspect(create_engine(url))
    tables = set(inspector.get_table_names())
    assert BUSINESS_TABLES <= tables
    assert {"audit_log", "iam_mock_user", "alembic_version"} <= tables

    for table in BUSINESS_TABLES:
        columns = {column["name"] for column in inspector.get_columns(table)}
        assert AUDIT_COLUMNS <= columns, table

    version_columns = {column["name"] for column in inspector.get_columns("weight_version")}
    assert {
        "version_no",
        "status",
        "health_weights",
        "match_weights",
        "shadow_started_at",
        "submitter_id",
        "approver_id",
        "effective_at",
        "rollback_of",
    } <= version_columns

    indexes = {index["name"] for index in inspector.get_indexes("weight_version")}
    assert "ix_weight_version_status" in indexes


def test_downgrade_removes_schema(tmp_path):
    url = _url(tmp_path)
    config = _config(url)
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    remaining = set(inspect(create_engine(url)).get_table_names())
    assert remaining == {"alembic_version"}


def test_upgrade_is_repeatable(tmp_path):
    url = _url(tmp_path)
    config = _config(url)
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    tables = set(inspect(create_engine(url)).get_table_names())
    assert BUSINESS_TABLES <= tables
