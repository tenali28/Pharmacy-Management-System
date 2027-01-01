
"""Customer records used by point-of-sale transactions."""

from datetime import datetime, timezone

from ..extensions import db


ID_TYPE = db.BigInteger().with_variant(db.Integer, "sqlite")


class Customer(db.Model):
    __tablename__ = "customers"
    __table_args__ = (
        db.CheckConstraint(
            "length(trim(full_name)) > 0",
            name="ck_customers_full_name_nonempty",
        ),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    customer_code = db.Column(db.String(40), nullable=False, unique=True)
    full_name = db.Column(db.String(180), nullable=False, index=True)
    phone = db.Column(db.String(30), index=True)
    email = db.Column(db.String(254), index=True)
    address_line = db.Column(db.String(255))
    city = db.Column(db.String(100))
    state_region = db.Column(db.String(100))
    postal_code = db.Column(db.String(20))
    notes = db.Column(db.Text)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    sales = db.relationship(
        "Sale",
        back_populates="customer",
        lazy="selectin",
    )
