from decimal import Decimal

import pytest

from pharmacy.extensions import db
from pharmacy.models import Category, Medicine, Supplier, UnitOfMeasure
from pharmacy.services.catalog import (
    CatalogOperationError,
    create_category,
    create_medicine,
    create_supplier,
    create_unit,
    deactivate_catalog_record,
)


def test_create_catalog_records_and_normalize_codes(app):
    with app.app_context():
        category = create_category(name="  Analgesics ")
        unit = create_unit(code=" tablet ", label="Tablet")
        supplier = create_supplier(
            supplier_code=" sup-01 ", name="Example Supplier",
            email="orders@example.test", phone="+91 9876543210",
        )
        medicine = create_medicine(
            name="Example Medicine", category_id=category.id, unit_id=unit.id,
            selling_price="12.5000", reorder_level="5.000",
            sku="MED-01", generic_name="Example ingredient",
        )
        db.session.commit()

        assert category.name == "Analgesics"
        assert unit.code == "TABLET"
        assert supplier.supplier_code == "SUP-01"
        assert medicine.selling_price == Decimal("12.5000")
        assert medicine.reorder_level == Decimal("5.000")


@pytest.mark.parametrize("price", ["-1", "NaN", "Infinity", "1.23456", "not-money"])
def test_create_medicine_rejects_invalid_price(app, price):
    with app.app_context():
        category = create_category(name="Category")
        unit = create_unit(code="UNIT", label="Unit")
        with pytest.raises(CatalogOperationError):
            create_medicine(
                name="Medicine", category_id=category.id, unit_id=unit.id,
                selling_price=price,
            )
        db.session.rollback()


def test_create_medicine_requires_active_category_and_unit(app):
    with app.app_context():
        category = create_category(name="Inactive category")
        unit = create_unit(code="UNIT", label="Unit")
        category.is_active = False
        db.session.flush()
        with pytest.raises(CatalogOperationError, match="active category"):
            create_medicine(
                name="Medicine", category_id=category.id, unit_id=unit.id,
                selling_price="1.0000",
            )


def test_catalog_records_are_deactivated_not_deleted(app):
    with app.app_context():
        supplier = create_supplier(supplier_code="SUP-02", name="Supplier")
        deactivate_catalog_record(supplier)
        db.session.commit()
        saved = db.session.get(Supplier, supplier.id)
        assert saved is not None
        assert saved.is_active is False


def test_supplier_email_validation(app):
    with app.app_context():
        with pytest.raises(CatalogOperationError, match="Email"):
            create_supplier(
                supplier_code="SUP-03", name="Supplier", email="invalid-address"
            )
