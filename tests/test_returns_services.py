from decimal import Decimal

from pharmacy.extensions import db
from pharmacy.models import (
    AuditEvent, CustomerReturn, InventoryBatch, InventoryMovement, Payment, Refund, Sale,
)
from pharmacy.services.inventory import adjust_batch_quantity, receive_goods_receipt_line
from pharmacy.services.returns import (
    ReturnOperationError, complete_refund, process_customer_return, void_sale,
)
from pharmacy.services.sales import create_sale
from tests.test_inventory_services import seed_receipt_line


def _posted_sale(prefix):
    user, receipt_line = seed_receipt_line()
    batch = receive_goods_receipt_line(
        receipt_line_id=receipt_line.id,
        created_by_id=user.id,
        selling_price=Decimal("5.5000"),
        idempotency_key=f"{prefix}-receipt",
    )
    sale = create_sale(
        sale_number=f"{prefix}-SALE",
        cashier_id=user.id,
        idempotency_key=f"{prefix}-sale-idem",
        items=[{"medicine_id": batch.medicine_id, "quantity": "3"}],
        payments=[{"payment_method": "cash", "amount": "16.50"}],
    )
    db.session.commit()
    return user, batch.id, sale.id, sale.lines[0].allocations[0].id


def test_customer_return_refunds_payment_and_quarantines_unverified_stock(app):
    with app.app_context():
        user, batch_id, sale_id, allocation_id = _posted_sale("RETURN")
        returned = process_customer_return(
            sale_id=sale_id,
            processed_by_id=user.id,
            return_number="RET-RETURN-001",
            idempotency_key="return-idem-001",
            items=[{"allocation_id": allocation_id, "quantity": "1"}],
            reason="Customer returned sealed pack for inspection",
            restock_resalable=False,
        )
        db.session.commit()

        batch = db.session.get(InventoryBatch, batch_id)
        payment = Payment.query.filter_by(sale_id=sale_id).one()
        assert returned.refund_total == Decimal("5.50")
        assert batch.quantity_remaining == Decimal("23.000")
        assert batch.status == "quarantined"
        assert payment.status == "refund_pending"
        assert Refund.query.filter_by(customer_return_id=returned.id).one().amount == Decimal("5.50")
        movement = InventoryMovement.query.filter_by(
            movement_type="customer_return"
        ).one()
        original_sale_movement = InventoryMovement.query.filter_by(
            movement_type="sale",
            reference_type="sale_line",
        ).one()
        assert movement.quantity_delta == Decimal("1.000")
        assert movement.reverses_movement_id == original_sale_movement.id
        assert movement.reverses_movement.id == original_sale_movement.id
        assert movement in original_sale_movement.reversal_movements
        event = AuditEvent.query.filter_by(action="customer_return.posted").one()
        assert event.entity_id == returned.id


def test_customer_return_cannot_exceed_unreturned_allocation_quantity(app):
    with app.app_context():
        user, _, sale_id, allocation_id = _posted_sale("RETURNOVER")
        process_customer_return(
            sale_id=sale_id,
            processed_by_id=user.id,
            return_number="RET-RETURNOVER-001",
            idempotency_key="return-over-idem-001",
            items=[{"allocation_id": allocation_id, "quantity": "2"}],
            reason="First partial return",
        )
        db.session.commit()
        import pytest
        with pytest.raises(ReturnOperationError, match="exceeds"):
            process_customer_return(
                sale_id=sale_id,
                processed_by_id=user.id,
                return_number="RET-RETURNOVER-002",
                idempotency_key="return-over-idem-002",
                items=[{"allocation_id": allocation_id, "quantity": "2"}],
                reason="Excess return",
            )
        db.session.rollback()


def test_sale_void_restores_stock_and_refunds_remaining_payment(app):
    with app.app_context():
        user, batch_id, sale_id, _ = _posted_sale("VOID")
        result = void_sale(
            sale_id=sale_id,
            actor_id=user.id,
            reason="Duplicate checkout",
            idempotency_key="void-idem-001",
        )
        db.session.commit()

        sale = db.session.get(Sale, sale_id)
        batch = db.session.get(InventoryBatch, batch_id)
        payment = Payment.query.filter_by(sale_id=sale_id).one()
        assert result.refund_total == Decimal("16.50")
        assert sale.status == "voided"
        assert batch.quantity_remaining == Decimal("25.000")
        assert payment.status == "refund_pending"
        assert Refund.query.filter_by(customer_return_id=result.id).one().amount == Decimal("16.50")
        reversal = InventoryMovement.query.filter_by(
            movement_type="reversal", reference_type="sale_void"
        ).one()
        original_sale_movement = InventoryMovement.query.filter_by(
            movement_type="sale",
            reference_type="sale_line",
        ).one()
        assert reversal.reverses_movement_id == original_sale_movement.id
        assert reversal.reverses_movement.id == original_sale_movement.id
        assert reversal in original_sale_movement.reversal_movements
        event = AuditEvent.query.filter_by(action="sale.voided").one()
        assert event.entity_id == sale_id


def test_sale_with_customer_return_cannot_be_voided(app):
    with app.app_context():
        user, _, sale_id, allocation_id = _posted_sale("VOIDRETURN")
        process_customer_return(
            sale_id=sale_id,
            processed_by_id=user.id,
            return_number="RET-VOIDRETURN-001",
            idempotency_key="return-voidreturn-001",
            items=[{"allocation_id": allocation_id, "quantity": "1"}],
            reason="Partial return",
        )
        db.session.commit()
        import pytest
        with pytest.raises(ReturnOperationError, match="cannot be voided"):
            void_sale(
                sale_id=sale_id,
                actor_id=user.id,
                reason="Attempt after return",
                idempotency_key="void-after-return-001",
            )
        db.session.rollback()



def test_refund_only_updates_payment_after_confirmed_processing(app):
    with app.app_context():
        user, _, sale_id, allocation_id = _posted_sale("REFUNDSTATE")
        returned = process_customer_return(
            sale_id=sale_id,
            processed_by_id=user.id,
            return_number="RET-REFUNDSTATE-001",
            idempotency_key="return-refundstate-001",
            items=[{"allocation_id": allocation_id, "quantity": "1"}],
            reason="Customer return awaiting payment gateway",
        )
        db.session.commit()
        refund = Refund.query.filter_by(customer_return_id=returned.id).one()
        payment = Payment.query.filter_by(sale_id=sale_id).one()
        assert refund.status == "pending"
        assert payment.status == "refund_pending"

        complete_refund(
            refund_id=refund.id,
            actor_id=user.id,
            succeeded=True,
            gateway_reference="GATEWAY-REF-001",
        )
        db.session.commit()
        assert refund.status == "processed"
        assert refund.gateway_reference == "GATEWAY-REF-001"
        assert payment.status == "partially_refunded"
        assert AuditEvent.query.filter_by(action="refund.processed").count() == 1



def test_return_refund_prorates_sale_discount_and_tax_across_partial_returns(app):
    with app.app_context():
        user, receipt_line = seed_receipt_line()
        batch = receive_goods_receipt_line(
            receipt_line_id=receipt_line.id,
            created_by_id=user.id,
            selling_price=Decimal("5.5000"),
            idempotency_key="discount-return-receipt",
        )
        sale = create_sale(
            sale_number="DISCOUNT-RETURN-SALE",
            cashier_id=user.id,
            idempotency_key="discount-return-sale-idem",
            items=[{"medicine_id": batch.medicine_id, "quantity": "2"}],
            payments=[{"payment_method": "cash", "amount": "10.00"}],
            discount_amount="2.00",
            tax_amount="1.00",
        )
        db.session.commit()
        allocation_id = sale.lines[0].allocations[0].id

        first = process_customer_return(
            sale_id=sale.id,
            processed_by_id=user.id,
            return_number="DISCOUNT-RET-001",
            idempotency_key="discount-return-001",
            items=[{"allocation_id": allocation_id, "quantity": "1"}],
            reason="First unit returned",
        )
        db.session.commit()
        assert first.refund_total == Decimal("5.00")

        second = process_customer_return(
            sale_id=sale.id,
            processed_by_id=user.id,
            return_number="DISCOUNT-RET-002",
            idempotency_key="discount-return-002",
            items=[{"allocation_id": allocation_id, "quantity": "1"}],
            reason="Second unit returned",
        )
        db.session.commit()
        assert second.refund_total == Decimal("5.00")
        assert sum((item.refund_total for item in CustomerReturn.query.all()), Decimal("0")) == Decimal("10.00")


def test_return_idempotency_key_rejects_changed_line_payload(app):
    with app.app_context():
        import pytest

        user, _, sale_id, allocation_id = _posted_sale("RETURNIDEM")
        request = dict(
            sale_id=sale_id,
            processed_by_id=user.id,
            return_number="RET-RETURNIDEM-001",
            idempotency_key="return-payload-idem",
            items=[{"allocation_id": allocation_id, "quantity": "1"}],
            reason="Same original request",
            restock_resalable=False,
        )
        original = process_customer_return(**request)
        db.session.commit()
        replay = process_customer_return(**request)
        assert replay.id == original.id

        changed = dict(request)
        changed["items"] = [{"allocation_id": allocation_id, "quantity": "2"}]
        with pytest.raises(Exception, match="different request"):
            process_customer_return(**changed)
        db.session.rollback()



def test_customer_return_rejects_batch_balance_above_received_quantity(app):
    import pytest

    with app.app_context():
        user, batch_id, sale_id, allocation_id = _posted_sale("RETURN-CAP")
        adjust_batch_quantity(
            batch_id=batch_id,
            quantity_delta=Decimal("3"),
            created_by_id=user.id,
            reason="Verified positive stock correction",
            idempotency_key="return-cap-adjustment",
        )
        db.session.commit()

        batch = db.session.get(InventoryBatch, batch_id)
        assert batch.quantity_remaining == batch.quantity_received

        with pytest.raises(ReturnOperationError, match="above its received quantity"):
            process_customer_return(
                sale_id=sale_id,
                processed_by_id=user.id,
                return_number="RET-CAP-001",
                idempotency_key="return-cap-idem",
                items=[{"allocation_id": allocation_id, "quantity": "1"}],
                reason="Return after stock correction",
            )
        db.session.rollback()

        assert db.session.get(InventoryBatch, batch_id).quantity_remaining == Decimal("25.000")
        assert CustomerReturn.query.filter_by(idempotency_key="return-cap-idem").count() == 0
        assert InventoryMovement.query.filter_by(idempotency_key="return-cap-idem:allocation:" + str(allocation_id)).count() == 0
        assert Refund.query.filter_by(idempotency_key="return-cap-idem:payment:" + str(Payment.query.filter_by(sale_id=sale_id).one().id)).count() == 0


def test_sale_void_rejects_batch_balance_above_received_quantity(app):
    import pytest

    with app.app_context():
        user, batch_id, sale_id, _ = _posted_sale("VOID-CAP")
        adjust_batch_quantity(
            batch_id=batch_id,
            quantity_delta=Decimal("3"),
            created_by_id=user.id,
            reason="Verified positive stock correction",
            idempotency_key="void-cap-adjustment",
        )
        db.session.commit()

        batch = db.session.get(InventoryBatch, batch_id)
        assert batch.quantity_remaining == batch.quantity_received

        with pytest.raises(ReturnOperationError, match="above its received quantity"):
            void_sale(
                sale_id=sale_id,
                actor_id=user.id,
                reason="Void after stock correction",
                idempotency_key="void-cap-idem",
            )
        db.session.rollback()

        assert db.session.get(InventoryBatch, batch_id).quantity_remaining == Decimal("25.000")
        assert db.session.get(Sale, sale_id).status == "posted"
        assert CustomerReturn.query.filter_by(idempotency_key="void-cap-idem").count() == 0
        assert InventoryMovement.query.filter_by(
            movement_type="reversal",
            reference_type="sale_void",
            reference_id=sale_id,
        ).count() == 0

def test_customer_return_cannot_reverse_more_than_original_sale_movement(app):
    import pytest

    with app.app_context():
        user, batch_id, sale_id, allocation_id = _posted_sale("RETURN-REVERSAL-CAP")
        original = InventoryMovement.query.filter_by(
            movement_type="sale",
            reference_type="sale_line",
        ).one()
        batch = db.session.get(InventoryBatch, batch_id)

        # Simulate one unit already restored by a separately recorded,
        # linked return movement. The remaining sale movement can only
        # support two additional units of restoration.
        batch.quantity_remaining += Decimal("1.000")
        db.session.add(InventoryMovement(
            inventory_batch_id=batch_id,
            reverses_movement_id=original.id,
            movement_type="customer_return",
            quantity_delta=Decimal("1.000"),
            quantity_after=batch.quantity_remaining,
            reference_type="prior_return_test",
            reference_id=original.id,
            idempotency_key="prior-return-reversal-cap",
            reason="Previously restored unit",
            created_by_id=user.id,
        ))
        db.session.commit()

        with pytest.raises(ReturnOperationError, match="remaining reversible quantity"):
            process_customer_return(
                sale_id=sale_id,
                processed_by_id=user.id,
                return_number="RET-REVERSAL-CAP-001",
                idempotency_key="return-reversal-cap-idem",
                items=[{"allocation_id": allocation_id, "quantity": "3"}],
                reason="Attempt to restore more than original sale movement",
            )
        db.session.rollback()

        assert CustomerReturn.query.filter_by(
            idempotency_key="return-reversal-cap-idem"
        ).count() == 0
