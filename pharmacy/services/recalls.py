"""Audited inventory batch recall operations."""
from sqlalchemy import select

from ..extensions import db
from ..models import InventoryBatch, InventoryRecall
from .audit import record_audit_event
from .inventory import IdempotencyConflict, InventoryOperationError


def recall_inventory_batch(*, batch_id, recalled_by_id, reason, idempotency_key):
    """Recall an available or quarantined batch without changing its physical balance."""
    reason = str(reason or "").strip()
    key = str(idempotency_key or "").strip()
    if not reason or len(reason) > 255:
        raise InventoryOperationError("A recall reason of 1–255 characters is required.")
    if not key or len(key) > 80:
        raise InventoryOperationError("A recall idempotency key of 1–80 characters is required.")

    existing = db.session.scalar(
        select(InventoryRecall).where(InventoryRecall.idempotency_key == key)
    )
    if existing is not None:
        if (
            existing.inventory_batch_id != batch_id
            or existing.recalled_by_id != recalled_by_id
            or existing.reason != reason
        ):
            raise IdempotencyConflict("Recall idempotency key was reused for a different request.")
        return existing

    batch = db.session.execute(
        select(InventoryBatch)
        .where(InventoryBatch.id == batch_id)
        .with_for_update()
    ).scalar_one_or_none()
    if batch is None:
        raise InventoryOperationError("Inventory batch does not exist.")
    if batch.status not in {"available", "quarantined"}:
        raise InventoryOperationError("Only available or quarantined batches can be recalled.")
    if batch.quantity_remaining <= 0:
        raise InventoryOperationError("A batch with no remaining stock cannot be recalled.")

    event = InventoryRecall(
        inventory_batch_id=batch.id,
        reason=reason,
        idempotency_key=key,
        recalled_by_id=recalled_by_id,
    )
    batch.status = "recalled"
    db.session.add(event)
    db.session.flush()
    record_audit_event(
        actor_id=recalled_by_id,
        action="inventory.batch.recalled",
        entity_type="inventory_batch",
        entity_id=batch.id,
        reason=reason,
        details={
            "recall_id": event.id,
            "quantity_remaining": str(batch.quantity_remaining),
            "previous_status": "available_or_quarantined",
        },
    )
    db.session.flush()
    return event
