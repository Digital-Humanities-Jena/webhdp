"""Immutable local mapping runs and their row-level evidence."""
from datetime import datetime
from uuid import uuid4

from database.database import db


class AdvisoryRun(db.Model):
    __tablename__ = "advisory_runs"
    __table_args__ = (
        db.UniqueConstraint("session_id", "user_id", "request_key", name="uq_advisory_run_request"),
    )

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid4()))
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    request_key = db.Column(db.String(80), nullable=False)
    fingerprint = db.Column(db.String(64), nullable=False)
    source_sha256 = db.Column(db.String(64), nullable=False)
    contract_id = db.Column(db.String(80), nullable=False)
    profiles = db.Column(db.JSON, nullable=False)
    model_profile = db.Column(db.String(8), nullable=True)
    allocation_id = db.Column(db.Integer, db.ForeignKey("hpc_allocations.id", ondelete="SET NULL"), index=True)
    cleanup_pending = db.Column(db.Boolean, nullable=False, default=False)
    status = db.Column(db.String(20), nullable=False, default="queued", index=True)
    phase = db.Column(db.String(16), nullable=False, default="mapping")
    total = db.Column(db.Integer)
    coverage = db.Column(db.JSON)
    message = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class AdvisoryRow(db.Model):
    __tablename__ = "advisory_rows"
    __table_args__ = (db.Index("ix_advisory_rows_pending", "run_id", "proposal_pending", "position"),)

    run_id = db.Column(db.String(36), db.ForeignKey("advisory_runs.id", ondelete="CASCADE"), primary_key=True)
    position = db.Column(db.Integer, primary_key=True)
    asset = db.Column(db.Text)
    result = db.Column(db.JSON, nullable=False)
    proposals = db.Column(db.JSON)
    proposal_pending = db.Column(db.Boolean, nullable=False, default=False)
