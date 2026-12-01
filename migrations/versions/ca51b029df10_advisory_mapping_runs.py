"""Add optional local advisory runs and CPU allocation contracts."""
from alembic import op
import sqlalchemy as sa


revision = "ca51b029df10"
down_revision = "b5c4d6e7f890"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("hpc_allocations", sa.Column("advisory_resources_json", sa.Text()))
    op.create_table(
        "advisory_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("session_id", sa.Integer, sa.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("request_key", sa.String(80), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("contract_id", sa.String(80), nullable=False),
        sa.Column("profiles", sa.JSON, nullable=False),
        sa.Column("model_profile", sa.String(8)),
        sa.Column("allocation_id", sa.Integer, sa.ForeignKey("hpc_allocations.id", ondelete="SET NULL")),
        sa.Column("cleanup_pending", sa.Boolean, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("phase", sa.String(16), nullable=False),
        sa.Column("total", sa.Integer),
        sa.Column("coverage", sa.JSON),
        sa.Column("message", sa.String(500)),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("session_id", "user_id", "request_key", name="uq_advisory_run_request"),
    )
    for column in ("session_id", "allocation_id", "status"):
        op.create_index(f"ix_advisory_runs_{column}", "advisory_runs", [column])
    op.create_table(
        "advisory_rows",
        sa.Column("run_id", sa.String(36), sa.ForeignKey("advisory_runs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("position", sa.Integer, primary_key=True),
        sa.Column("asset", sa.Text),
        sa.Column("result", sa.JSON, nullable=False),
        sa.Column("proposals", sa.JSON),
        sa.Column("proposal_pending", sa.Boolean, nullable=False),
    )
    op.create_index("ix_advisory_rows_pending", "advisory_rows", ["run_id", "proposal_pending", "position"])


def downgrade():
    op.drop_table("advisory_rows")
    op.drop_table("advisory_runs")
    with op.batch_alter_table("hpc_allocations") as batch:
        batch.drop_column("advisory_resources_json")
