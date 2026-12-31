# Existing System Assessment and Target Domain Model

- **Status:** Draft for implementation
- **Baseline:** `main` at `d3096905bbd53a83f1a596690c70916247b3937a`
- **Assessment date:** 2026-12-31

## 1. Existing implementation inventory

The current repository contains a single Flask application, a MySQL connector helper, an administrator creation script, two SQL setup scripts, and eight server-rendered templates.

| Existing area | Current implementation | Target direction |
|---|---|---|
| Authentication | One AdminUser table, session ID, password hash | Staff accounts, roles, permissions, account lifecycle, secure sessions, CSRF |
| Dashboard | Counts and all-time sale revenue | Date-aware operational KPIs and permission-filtered summaries |
| Medicines | Basic CRUD and category relation | Catalog, generic/brand identifiers, dosage/form metadata where useful, unit model, archival |
| Categories | Seeded table and list dropdown | Full category administration and archival |
| Suppliers | Basic create/list/delete | Supplier lifecycle, contacts, invoice references, purchase history |
| Purchases | Purchase and PurchaseItem tables only | Purchase order, line items, receiving, partial receipt, invoice and batch capture |
| Inventory | Derived from PurchaseItem.quantity_remaining | Batch stock plus immutable movement ledger and reconciliation |
| Sales | One batch and one quantity per sale | Multi-line cart, FEFO allocation, payment records, receipts and status lifecycle |
| Returns | Not implemented | Controlled sale returns, refund/payment reversal and stock disposition |
| Adjustments | Not implemented | Reason-coded, permission-controlled stock adjustment and write-off |
| Reports | Revenue and item aggregates | Sales, procurement, margin methodology, stock valuation, expiry and reconciliation |
| Tests | SQL seed script only | Unit, integration, MySQL-specific, authorization, concurrency and browser workflow tests |

## 2. Confirmed baseline defects and design gaps

1. `GET /medicines/add` renders `add_medicine.html`, which is absent from the repository. The medicines list contains the add form instead.
2. Purchase tables exist, but there are no purchase routes or purchase templates. README feature claims therefore exceed the implemented purchase workflow.
3. README lists PyMySQL, while the code and requirements use `mysql-connector-python`.
4. The test SQL setup does not create the `AdminUser` table that the main schema creates.
5. Both SQL scripts contain destructive database reset statements. They must not be used as deployment migrations.
6. In the sample seed, the first batch begins with 98 remaining units while two sample SaleItem records consume 7 more units through the trigger. The initial quantity and trigger-driven consumption need to be made consistent.
7. Stock is stored as a mutable quantity on PurchaseItem. The trigger handles INSERT on SaleItem only; updates/deletes and other stock events are not represented by a movement history.
8. Sale total is separately stored and supplied by application code; there is no enforced reconciliation to its line items.
9. Sale processing supports one batch per sale. It locks the selected batch and uses Decimal for the total calculation, which are useful foundations to preserve.
10. The application is a large route module with repeated connection/cursor cleanup and route-level SQL and validation.
11. State-changing forms do not show CSRF tokens or a CSRF integration.
12. Deleting master records is the primary lifecycle mechanism; a real operations system should archive records where historical transactions depend on them.
13. The test SQL file is a manually seeded database script, not an automated application test suite.

## 3. Proposed logical data model

This is a domain-level model, not yet an executable migration. Exact columns, constraints, indexes, deletion rules and MySQL version compatibility will be reviewed before migration code is written.

### Identity and authorization
- **User:** staff identity, username/email, password hash, active/locked state, timestamps.
- **Role:** named operational role.
- **Permission:** atomic action key, such as `sales.create` or `inventory.adjust`.
- **UserRole:** many-to-many assignment.
- **RolePermission:** many-to-many permission assignment.
- **AuditEvent:** actor, action, entity type/id, timestamp, request/correlation identifier, and carefully minimized before/after metadata.

### Catalog and supplier
- **Category:** unique name, description, active state.
- **UnitOfMeasure:** controlled unit code and display label.
- **Medicine:** product identity, brand/generic display data, category, unit, selling price, reorder policy, active state. Clinical fields are descriptive only; the system does not make treatment decisions.
- **Supplier:** supplier identity, contact details, active state and notes.

### Procurement and receiving
- **PurchaseOrder:** supplier, order number, status, dates, created-by and notes.
- **PurchaseOrderLine:** medicine, ordered quantity, expected cost and received quantity.
- **GoodsReceipt:** receipt reference, supplier document/invoice reference, received timestamp, receiving user and source purchase order.
- **GoodsReceiptLine / InventoryBatch:** received medicine, batch number, expiry/manufacture dates when supplied, received quantity, purchase cost, current balance projection, status and source receipt line.
- Partial receipts must be supported. A receipt posts stock only when the receipt is confirmed, and the receipt and stock movements commit atomically.

### Sales and payments
- **Sale:** unique receipt number, lifecycle status, timestamps, cashier, optional customer reference/minimal walk-in label, subtotal, discounts/tax only when configured, total, and currency.
- **SaleLine:** medicine and price snapshot, requested quantity, fulfilled quantity, and allocated cost snapshot or references to allocations.
- **SaleBatchAllocation:** sale line to batch, quantity, unit price snapshot and cost snapshot. One line may allocate from multiple batches under FEFO.
- **Payment:** sale, method, amount, status, provider/reference where applicable, timestamps. Multiple tenders can be supported; refunds are separate linked records.
- **SaleReturn / SaleReturnLine:** original sale/line, returned quantity, reason, disposition and approval metadata.
- **Refund:** return/payment linkage, amount, method and status.

### Inventory control
- **InventoryMovement:** append-only event with batch, signed quantity delta, movement type, source document/type/id, actor, timestamp, reason and idempotency key.
- **InventoryBatch:** current balance is a projection/cache. It must be updated in the same database transaction as the movement and reconciled against the movement ledger.
- **StockAdjustment:** reason-coded request and approval/posting lifecycle, with linked movements.
- **StockCount / StockCountLine:** optional later capability for physical stocktake and variance posting.
- Batch status supports active, quarantined, recalled, expired and depleted states as appropriate.

### Operations and reporting
- **IdempotencyRecord:** protects critical create/submit endpoints from duplicate client retries.
- **ApplicationSetting:** narrowly scoped operational settings with validation and audit.
- Reports are derived from posted transactions and inventory movements; financial and stock totals must have a documented calculation basis.

## 4. Core relationship outline

- Category 1 — many Medicine.
- Supplier 1 — many PurchaseOrder and GoodsReceipt.
- PurchaseOrder 1 — many PurchaseOrderLine.
- PurchaseOrderLine 1 — many GoodsReceiptLine over partial receipts.
- Medicine 1 — many PurchaseOrderLine, GoodsReceiptLine, InventoryBatch and SaleLine.
- GoodsReceipt 1 — many GoodsReceiptLine.
- GoodsReceiptLine 1 — one or more batch records only if the receiving workflow explicitly splits lots; otherwise one batch per line.
- InventoryBatch 1 — many InventoryMovement and SaleBatchAllocation.
- Sale 1 — many SaleLine, Payment, SaleReturn and AuditEvent.
- SaleLine 1 — many SaleBatchAllocation and SaleReturnLine.
- User many-to-many Role; Role many-to-many Permission.
- User 1 — many AuditEvent, posted receipts, sales and adjustments.

## 5. Stock and transaction rules

- Do not allow direct stock edits through catalog forms.
- Every stock increase/decrease is represented by a movement event.
- A sale must lock eligible candidate batches in a deterministic order, allocate FEFO, validate total available quantity, write allocations and movements, and commit as one transaction.
- A receipt posts batches and receipt movements atomically.
- Returns do not automatically become sellable stock. A pharmacist/authorized user must select a valid disposition (restock, quarantine, damage/write-off); restocked quantity receives an explicit movement and trace.
- Expired, recalled and quarantined batches are excluded from sale allocation.
- Reversals are new compensating events, never destructive edits to posted movements.
- A sale's unit selling price and cost basis are snapshots; catalog price changes do not rewrite history.
- Monetary values use fixed precision decimal types and server-side Decimal arithmetic.
- Idempotency keys and unique business references protect against duplicate submissions.

## 6. Open technical decisions to resolve before migrations

- Minimum supported MySQL version and hosting compatibility, especially row locking, CHECK enforcement, generated columns and migration behavior.
- Whether the deployed cloud database is MySQL-compatible and what backup/export facilities are available.
- Whether the first release uses Flask-Login or a small custom session integration; permissions remain explicit either way.
- Exact tax/discount scope. Do not implement jurisdiction-specific tax behavior without validated requirements.
- Whether a customer directory is necessary; default to minimal customer data for walk-in sales.
- Receipt numbering policy and whether numbers are branch-scoped (single branch initially).
- Inventory costing methodology for margin reporting (batch-specific cost / FIFO allocation initially; avoid calling revenue minus current purchase price "profit").

## 7. Migration and data safety

- All new schema work occurs in an isolated development database.
- Existing live data is not used as a scratch database.
- A sanitized copy of the old schema may be used for upgrade migration rehearsal.
- The legacy schema is retained as a reference until the new application is verified.
- Destructive reset scripts are not part of application startup or deployment.
- Before any production cutover: backup, restore rehearsal, migration dry run, row-count and financial/stock reconciliation, smoke tests, and documented rollback are mandatory.
