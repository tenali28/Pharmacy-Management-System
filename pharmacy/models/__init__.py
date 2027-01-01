
"""SQLAlchemy model registry."""

from .identity import Permission, Role, User
from .audit import AuditEvent
from .catalog import Category, Medicine, Supplier, UnitOfMeasure
from .customers import Customer
from .sales import (
    CustomerReturn,
    CustomerReturnLine,
    Payment,
    Refund,
    Sale,
    SaleLine,
    SaleLineAllocation,
)
from .recalls import InventoryRecall
from .supplier_returns import SupplierReturn
from .inventory import (
    GoodsReceipt,
    GoodsReceiptLine,
    InventoryBatch,
    InventoryInspection,
    InventoryMovement,
    PurchaseOrder,
    PurchaseOrderLine,
)

__all__ = [
    "AuditEvent",
    "Category",
    "Customer",
    "CustomerReturn",
    "CustomerReturnLine",
    "GoodsReceipt",
    "GoodsReceiptLine",
    "InventoryBatch",
    "InventoryInspection",
    "InventoryMovement",
    "InventoryRecall",
    "SupplierReturn",
    "Medicine",
    "Payment",
    "Permission",
    "PurchaseOrder",
    "PurchaseOrderLine",
    "Refund",
    "Role",
    "Sale",
    "SaleLine",
    "SaleLineAllocation",
    "Supplier",
    "UnitOfMeasure",
    "User",
]
