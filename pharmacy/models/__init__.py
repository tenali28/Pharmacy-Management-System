"""SQLAlchemy model registry."""

from .identity import Permission, Role, User
from .catalog import Category, Medicine, Supplier, UnitOfMeasure
from .sales import Payment, Sale, SaleLine, SaleLineAllocation
from .inventory import (
    GoodsReceipt,
    GoodsReceiptLine,
    InventoryBatch,
    InventoryMovement,
    PurchaseOrder,
    PurchaseOrderLine,
)

__all__ = [
    "Category", "GoodsReceipt", "GoodsReceiptLine", "InventoryBatch",
    "InventoryMovement", "Medicine", "Payment", "Permission", "PurchaseOrder",
    "PurchaseOrderLine", "Role", "Sale", "SaleLine", "SaleLineAllocation", "Supplier", "UnitOfMeasure", "User",
]
