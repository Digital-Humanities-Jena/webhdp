import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def test_advisory_upgrade_preserves_existing_gpu_allocations(tmp_path):
    path = Path(__file__).resolve().parents[1] / "migrations/versions/ca51b029df10_advisory_mapping_runs.py"
    spec = importlib.util.spec_from_file_location("advisory_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'upgrade.sqlite'}")
    with engine.begin() as conn:
        for table in ("users", "sessions"):
            conn.execute(sa.text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("CREATE TABLE hpc_allocations (id INTEGER PRIMARY KEY, remote_job_id VARCHAR(128))"))
        conn.execute(sa.text("INSERT INTO hpc_allocations VALUES (1, '8105')"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            assert conn.execute(sa.text("SELECT remote_job_id, advisory_resources_json FROM hpc_allocations")).one() == ("8105", None)
            assert "ix_advisory_rows_pending" in {index["name"] for index in sa.inspect(conn).get_indexes("advisory_rows")}
            migration.downgrade()
            assert conn.execute(sa.text("SELECT remote_job_id FROM hpc_allocations")).scalar_one() == "8105"
            assert "advisory_runs" not in sa.inspect(conn).get_table_names()
            migration.upgrade()
            assert sa.inspect(conn).has_table("advisory_rows")
    engine.dispose()
