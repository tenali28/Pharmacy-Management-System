"""SQLAlchemy model registry."""

from .identity import Permission, Role, User
from .catalog import Category, Medicine, Supplier, UnitOfMeasure
from .sales import (
    CustomerReturn, CustomerReturnLine, Payment, Refund, Sale, SaleLine,
    SaleLineAllocation,
)
from .inventory import (
    GoodsReceipt,
    GoodsReceiptLine,
    InventoryBatch,
    InventoryMovement,
    PurchaseOrder,
    PurchaseOrderLine,
)

__all__ = [
    "Category", "CustomerReturn", "CustomerReturnLine", "GoodsReceipt", "GoodsReceiptLine", "InventoryBatch",
    "InventoryMovement", "Medicine", "Payment", "Permission", "PurchaseOrder",
    "PurchaseOrderLine", "Refund", "Role", "Sale", "SaleLine", "SaleLineAllocation", "Supplier", "UnitOfMeasure", "User",
]
