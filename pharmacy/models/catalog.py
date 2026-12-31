"""Medicine catalog and supplier models."""

from datetime import datetime, timezone
from decimal import Decimal

from ..extensions import db


ID_TYPE = db.BigInteger().with_variant(db.Integer, "sqlite")


class Category(db.Model):
    __tablename__ = "categories"

    id = db.Column(ID_TYPE, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)
    description = db.Column(db.String(255))
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    medicines = db.relationship("Medicine", back_populates="category", lazy="selectin")


class UnitOfMeasure(db.Model):
    __tablename__ = "units_of_measure"

    id = db.Column(ID_TYPE, primary_key=True)
    code = db.Column(db.String(30), nullable=False, unique=True)
    label = db.Column(db.String(60), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class Supplier(db.Model):
    __tablename__ = "suppliers"

    id = db.Column(ID_TYPE, primary_key=True)
    supplier_code = db.Column(db.String(60), nullable=False, unique=True)
    name = db.Column(db.String(180), nullable=False)
    phone = db.Column(db.String(30))
    email = db.Column(db.String(254))
    address_line = db.Column(db.String(255))
    city = db.Column(db.String(100))
    state_region = db.Column(db.String(100))
    postal_code = db.Column(db.String(20))
    notes = db.Column(db.Text)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class Medicine(db.Model):
    __tablename__ = "medicines"
    __table_args__ = (
        db.CheckConstraint("selling_price >= 0", name="ck_medicines_selling_price_nonnegative"),
        db.CheckConstraint("reorder_level >= 0", name="ck_medicines_reorder_level_nonnegative"),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    sku = db.Column(db.String(64), unique=True)
    name = db.Column(db.String(180), nullable=False, index=True)
    brand_name = db.Column(db.String(120))
    generic_name = db.Column(db.String(180), index=True)
    strength = db.Column(db.String(80))
    dosage_form = db.Column(db.String(80))
    category_id = db.Column(ID_TYPE, db.ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False, index=True)
    unit_id = db.Column(ID_TYPE, db.ForeignKey("units_of_measure.id", ondelete="RESTRICT"), nullable=False, index=True)
    selling_price = db.Column(db.Numeric(12, 4), nullable=False, default=Decimal("0.0000"))
    reorder_level = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    barcode = db.Column(db.String(80), unique=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    category = db.relationship("Category", back_populates="medicines")
    unit = db.relationship("UnitOfMeasure")
