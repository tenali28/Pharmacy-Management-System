
"""Customer management business operations."""

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import or_, select

from ..extensions import db
from ..models import Customer


class CustomerOperationError(ValueError):
    """A customer operation violates a business rule."""


CUSTOMER_FIELDS = {
    "full_name": 180,
    "phone": 30,
    "email": 254,
    "address_line": 255,
    "city": 100,
    "state_region": 100,
    "postal_code": 20,
}


def _clean(value, field, max_length, *, required=False):
    if value is None:
        value = ""

    value = str(value).strip()

    if required and not value:
        raise CustomerOperationError(
            f"{field.replace('_', ' ').capitalize()} is required."
        )

    if len(value) > max_length:
        raise CustomerOperationError(
            f"{field.replace('_', ' ').capitalize()} "
            f"cannot exceed {max_length} characters."
        )

    return value or None


def _normalise_customer_data(data, *, partial=False):
    if not isinstance(data, dict):
        raise CustomerOperationError("Customer data must be an object.")

    unknown = set(data) - set(CUSTOMER_FIELDS) - {"notes"}

    if unknown:
        raise CustomerOperationError(
            f"Unsupported customer fields: {', '.join(sorted(unknown))}."
        )

    result = {}

    for field, max_length in CUSTOMER_FIELDS.items():
        if partial and field not in data:
            continue

        result[field] = _clean(
            data.get(field),
            field,
            max_length,
            required=(field == "full_name"),
        )

    if not partial or "notes" in data:
        notes = data.get("notes")

        if notes is not None:
            notes = str(notes).strip()

        if notes and len(notes) > 5000:
            raise CustomerOperationError(
                "Notes cannot exceed 5000 characters."
            )

        result["notes"] = notes or None

    email = result.get("email")

    if email:
        if email.count("@") != 1 or email.startswith("@") or email.endswith("@"):
            raise CustomerOperationError("Enter a valid email address.")

    return result


def _generate_customer_code():
    """Generate a readable, high-entropy customer reference."""
    return f"CUST-{uuid4().hex[:12].upper()}"


def create_customer(data):
    """Create a customer record and return the pending database object.

    The caller owns the transaction and must commit or roll back.
    """
    values = _normalise_customer_data(data)

    customer = Customer(
        customer_code=_generate_customer_code(),
        **values,
    )

    db.session.add(customer)
    db.session.flush()

    return customer


def get_customer(customer_id, *, include_inactive=True):
    """Retrieve one customer by ID."""
    statement = select(Customer).where(Customer.id == customer_id)

    if not include_inactive:
        statement = statement.where(Customer.is_active.is_(True))

    return db.session.scalar(statement)


def search_customers(
    query=None,
    *,
    include_inactive=False,
    page=1,
    per_page=25,
):
    """Return customers matching a name, code, phone, or email search."""
    try:
        page = int(page)
        per_page = int(per_page)
    except (TypeError, ValueError):
        raise CustomerOperationError("Invalid pagination values.") from None

    if page < 1:
        raise CustomerOperationError("Page must be at least 1.")

    if per_page < 1 or per_page > 100:
        raise CustomerOperationError(
            "Page size must be between 1 and 100."
        )

    statement = select(Customer)

    if not include_inactive:
        statement = statement.where(Customer.is_active.is_(True))

    term = str(query or "").strip()

    if term:
        if len(term) > 254:
            raise CustomerOperationError(
                "Search query cannot exceed 254 characters."
            )

        pattern = f"%{term}%"

        statement = statement.where(
            or_(
                Customer.customer_code.ilike(pattern),
                Customer.full_name.ilike(pattern),
                Customer.phone.ilike(pattern),
                Customer.email.ilike(pattern),
            )
        )

    statement = (
        statement
        .order_by(Customer.full_name.asc(), Customer.id.asc())
        .offset((page - 1) * per_page)
        .limit(per_page)
    )

    return db.session.scalars(statement).all()


def update_customer(customer_id, data):
    """Update editable customer fields without changing identity or status."""
    customer = get_customer(customer_id)

    if customer is None:
        raise CustomerOperationError("Customer was not found.")

    if not customer.is_active:
        raise CustomerOperationError(
            "Inactive customers cannot be edited. Reactivation must be "
            "an explicit administrative operation."
        )

    if not isinstance(data, dict) or not data:
        raise CustomerOperationError("Provide at least one field to update.")

    values = _normalise_customer_data(data, partial=True)

    for field, value in values.items():
        setattr(customer, field, value)

    customer.updated_at = datetime.now(timezone.utc)

    db.session.flush()

    return customer


def deactivate_customer(customer_id):
    """Deactivate a customer while preserving all historical references."""
    customer = get_customer(customer_id)

    if customer is None:
        raise CustomerOperationError("Customer was not found.")

    if not customer.is_active:
        raise CustomerOperationError("Customer is already inactive.")

    customer.is_active = False
    customer.updated_at = datetime.now(timezone.utc)

    db.session.flush()

    return customer
