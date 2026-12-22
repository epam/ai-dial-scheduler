"""Guard the add_resolved_budget_to_schedule_runs migration's upgrade/downgrade behaviour (feature 046).

The migration adds one nullable VARCHAR(256) column with no backfill, so existing runs read as
NULL, and drops it on downgrade.
"""

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa


_MIGRATION_PATH = (
    Path(__file__).resolve().parents[3]
    / "migrations"
    / "versions"
    / "20261221_1200_d9e7a8b0c1f2_add_resolved_budget_to_schedule_runs.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("_add_resolved_budget_migration", _MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def migration(mocker):
    module = _load_migration()
    mocker.patch.object(module, "op")
    return module


def test_revision_chains_to_timezone_migration():
    module = _load_migration()
    assert module.revision == "d9e7a8b0c1f2"
    assert module.down_revision == "c8d6f7a9b0e1"


def test_upgrade_adds_nullable_varchar_256(migration):
    migration.upgrade()

    migration.op.add_column.assert_called_once()
    table, column = migration.op.add_column.call_args.args
    assert table == "schedule_runs"
    assert column.name == "resolved_budget"
    assert isinstance(column.type, sa.String)
    assert column.type.length == 256
    assert column.nullable is True
    assert column.server_default is None


def test_upgrade_does_not_backfill(migration):
    migration.upgrade()

    migration.op.execute.assert_not_called()


def test_downgrade_drops_column(migration):
    migration.downgrade()

    migration.op.drop_column.assert_called_once_with("schedule_runs", "resolved_budget")
