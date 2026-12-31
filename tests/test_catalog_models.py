from decimal import Decimal

import pytest
from sqlalchemy.exc import DBAPIError

from pharmacy.extensions import db
from pharmacy.models import Category, Medicine, Supplier, UnitOfMeasure


def test_catalog_relationships_and_decimal_precision(app):
    with app.app_context():
        category = Category(name="Analgesics")
        unit = UnitOfMeasure(code="TABLET", label="Tablet")
        supplier = Supplier(supplier_code="SUP-001", name="Example Supplier")
        db.session.add_all([category, unit, supplier])
        db.session.flush()

        medicine = Medicine(
            sku="MED-001",
            name="Example Medicine",
            category=category,
            unit=unit,
            selling_price=Decimal("12.5000"),
            reorder_level=Decimal("5.000"),
        )
        db.session.add(medicine)
        db.session.commit()

        saved = db.session.get(Medicine, medicine.id)
        assert saved.category.name == "Analgesics"
        assert saved.unit.code == "TABLET"
        assert saved.selling_price == Decimal("12.5000")
        assert supplier.supplier_code == "SUP-001"


def test_catalog_rejects_negative_selling_price(app):
    with app.app_context():
        category = Category(name="Invalid Price Category")
        unit = UnitOfMeasure(code="INVALID_UNIT", label="Unit")
        db.session.add_all([category, unit])
        db.session.flush()
        db.session.add(Medicine(
            name="Invalid Price Medicine",
            category=category,
            unit=unit,
            selling_price=Decimal("-1.0000"),
        ))
        # SQLite reports CHECK violations as IntegrityError; MySQL reports
        # the same server-side CHECK violation as OperationalError.
        with pytest.raises(DBAPIError):
            db.session.commit()
        db.session.rollback()
