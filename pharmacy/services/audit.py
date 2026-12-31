"""Small helper for append-only business audit records."""

from ..extensions import db
from ..models import AuditEvent


def record_audit_event(
    *, actor_id, action, entity_type, entity_id, reason=None, details=None
):
    if not action or not entity_type or entity_id is None:
        raise ValueError("Audit action, entity type, and entity ID are required.")
    event = AuditEvent(
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        reason=reason,
        details=details or {},
    )
    db.session.add(event)
    return event
