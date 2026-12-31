"""Append-only business audit events."""

from datetime import datetime, timezone

from ..extensions import db


ID_TYPE = db.BigInteger().with_variant(db.Integer, "sqlite")


class AuditEvent(db.Model):
    __tablename__ = "audit_events"
    __table_args__ = (
        db.Index("ix_audit_events_entity", "entity_type", "entity_id", "created_at"),
        db.Index("ix_audit_events_actor_created", "actor_id", "created_at"),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    actor_id = db.Column(ID_TYPE, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    action = db.Column(db.String(80), nullable=False)
    entity_type = db.Column(db.String(80), nullable=False)
    entity_id = db.Column(ID_TYPE, nullable=False)
    reason = db.Column(db.String(255))
    details = db.Column(db.JSON, nullable=False, default=dict)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    actor = db.relationship("User")
