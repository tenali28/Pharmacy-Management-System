"""Validated catalog operations.

Callers own transaction boundaries and commits. Catalog records are deactivated
rather than physically deleted once they may be referenced by transactions.
"""

from decimal import Decimal, InvalidOperation

from ..extensions import db
from ..models import Category, Medicine, Supplier, UnitOfMeasure


class CatalogOperationError(ValueError):
    """A catalog request violates an application-level business rule."""


def _required_text(value, field, max_length):
    if not isinstance(value, str) or not value.strip():
        raise CatalogOperationError(f"{field} is required.")
    value = value.strip()
    if len(value) > max_length:
        raise CatalogOperationError(f"{field} must be at most {max_length} characters.")
    return value


def _optional_text(value, field, max_length):
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise CatalogOperationError(f"{field} must be text.")
    value = value.strip()
    if len(value) > max_length:
        raise CatalogOperationError(f"{field} must be at most {max_length} characters.")
    return value or None


def _decimal(value, field, scale, *, minimum=Decimal("0")):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise CatalogOperationError(f"{field} must be a valid number.") from None
    if not number.is_finite() or number < minimum:
        raise CatalogOperationError(f"{field} must be at least {minimum}.")
    quantum = Decimal(1).scaleb(-scale)
    if number != number.quantize(quantum):
        raise CatalogOperationError(f"{field} supports at most {scale} decimal places.")
    return number


def create_category(*, name, description=None):
    category = Category(
        name=_required_text(name, "Category name", 100),
        description=_optional_text(description, "Description", 255),
    )
    db.session.add(category)
    db.session.flush()
    return category


def create_unit(*, code, label):
    unit = UnitOfMeasure(
        code=_required_text(code, "Unit code", 30).upper(),
        label=_required_text(label, "Unit label", 60),
    )
    db.session.add(unit)
    db.session.flush()
    return unit


def create_supplier(*, supplier_code, name, phone=None, email=None,
                    address_line=None, city=None, state_region=None,
                    postal_code=None, notes=None):
    phone = _optional_text(phone, "Phone", 30)
    email = _optional_text(email, "Email", 254)
    if email and ("@" not in email or email.startswith("@") or email.endswith("@")):
        raise CatalogOperationError("Email address is invalid.")
    supplier = Supplier(
        supplier_code=_required_text(supplier_code, "Supplier code", 60).upper(),
        name=_required_text(name, "Supplier name", 180),
        phone=phone,
        email=email,
        address_line=_optional_text(address_line, "Address", 255),
        city=_optional_text(city, "City", 100),
        state_region=_optional_text(state_region, "State/region", 100),
        postal_code=_optional_text(postal_code, "Postal code", 20),
        notes=_optional_text(notes, "Notes", 10000),
    )
    db.session.add(supplier)
    db.session.flush()
    return supplier


def create_medicine(*, name, category_id, unit_id, selling_price,
                    reorder_level="0", sku=None, brand_name=None,
                    generic_name=None, strength=None, dosage_form=None,
                    barcode=None):
    category = db.session.get(Category, category_id)
    unit = db.session.get(UnitOfMeasure, unit_id)
    if category is None or not category.is_active:
        raise CatalogOperationError("Select an active category.")
    if unit is None or not unit.is_active:
        raise CatalogOperationError("Select an active unit of measure.")
    medicine = Medicine(
        name=_required_text(name, "Medicine name", 180),
        category=category,
        unit=unit,
        selling_price=_decimal(selling_price, "Selling price", 4),
        reorder_level=_decimal(reorder_level, "Reorder level", 3),
        sku=_optional_text(sku, "SKU", 64),
        brand_name=_optional_text(brand_name, "Brand name", 120),
        generic_name=_optional_text(generic_name, "Generic name", 180),
        strength=_optional_text(strength, "Strength", 80),
        dosage_form=_optional_text(dosage_form, "Dosage form", 80),
        barcode=_optional_text(barcode, "Barcode", 80),
    )
    db.session.add(medicine)
    db.session.flush()
    return medicine


def deactivate_catalog_record(record):
    if not isinstance(record, (Category, UnitOfMeasure, Supplier, Medicine)):
        raise CatalogOperationError("Unsupported catalog record.")
    record.is_active = False
    db.session.flush()
    return record
