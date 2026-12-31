# Database Design Specification

Status: Proposed design for review, not an executable migration.
Branch: rebuild/foundation
Baseline: legacy main commit d3096905bbd53a83f1a596690c70916247b3937a
Scope: single-branch pharmacy operations; Flask modular monolith; MySQL initially.

## 1. Physical conventions

- InnoDB transactional tables; BIGINT primary keys for operational entities.
- UTC DATETIME(6) for event timestamps; DATE for expiry and other business dates. Convert to the pharmacy's configured timezone in the UI/reporting layer.
- DECIMAL(12,2) for money totals and DECIMAL(12,4) for unit prices/costs. Never use floating point for money.
- Explicit foreign-key names, unique constraints and indexes.
- Restrict deletion of transaction history. Archive master data rather than cascading deletes.
- Posted financial and stock events are append-only. Correct them with linked compensating events.
- Use application enums plus database constraints where supported. Verify CHECK enforcement on the actual MySQL version.
- No branch table in the first release; add branch scoping only when multi-branch operations are a real requirement.
- No destructive schema reset or database recreation in application startup.

## 2. Identity and authorization

### users
id PK; username VARCHAR(80) unique; email VARCHAR(254) nullable unique; password_hash VARCHAR(255); display_name VARCHAR(150); is_active; failed_login_count; locked_until; last_login_at; created_at; updated_at.

### roles
id PK; code VARCHAR(60) unique; name VARCHAR(100); description; is_system.
Initial codes: owner_admin, pharmacist, inventory_staff, cashier.

### permissions
id PK; code VARCHAR(100) unique; description.

### user_roles
user_id FK users; role_id FK roles; composite primary key.

### role_permissions
role_id FK roles; permission_id FK permissions; composite primary key.

Every protected operation checks permissions on the server. Hiding a UI button is not authorization. The owner role does not bypass audit or transaction invariants.

## 3. Catalog and suppliers

### categories
id PK; name VARCHAR(100) unique; description; is_active; timestamps.

### units_of_measure
id PK; code VARCHAR(30) unique; label VARCHAR(60); is_active.

### medicines
id PK; sku VARCHAR(64) nullable unique; name VARCHAR(180); brand_name; generic_name; strength; dosage_form; category_id FK; unit_id FK; selling_price DECIMAL(12,4); reorder_level DECIMAL(12,3); barcode nullable unique; is_active; timestamps.

Strength and dosage form are descriptive catalog fields only. The application does not diagnose, recommend medicines or decide clinical suitability.

### suppliers
id PK; supplier_code VARCHAR(60) unique; name VARCHAR(180); phone; email; address_line; city; state_region; postal_code; notes; is_active; timestamps.

Phone/email are not assumed globally unique. Supplier code is the internal identifier.

## 4. Procurement and goods receiving

### purchase_orders
id PK; order_number VARCHAR(40) unique; supplier_id FK; status; ordered_at; expected_at; notes; created_by_id FK users; approved_by_id FK users nullable; submitted_at; timestamps.

Statuses: draft, submitted, partially_received, received, cancelled.

### purchase_order_lines
id PK; purchase_order_id FK; line_number; medicine_id FK; quantity_ordered DECIMAL(12,3); quantity_received DECIMAL(12,3) default 0; expected_unit_cost DECIMAL(12,4); notes. Unique (purchase_order_id, line_number).

### goods_receipts
id PK; receipt_number VARCHAR(40) unique; purchase_order_id FK nullable; supplier_id FK; supplier_invoice_number; received_at; status; received_by_id FK users; posted_at; timestamps.

Statuses: draft, posted, reversed. Direct invoice receipts may omit a purchase order only through an explicitly permitted workflow.

### goods_receipt_lines
id PK; goods_receipt_id FK; purchase_order_line_id FK nullable; medicine_id FK; batch_number VARCHAR(80); manufactured_on DATE nullable; expires_on DATE; quantity_received DECIMAL(12,3); unit_cost DECIMAL(12,4); line_number. Unique (goods_receipt_id, line_number).

One line represents one medicine/batch/expiry/cost combination. Separate lots are separate lines. Validate manufacture/expiry ordering when both dates are supplied.

## 5. Inventory and stock ledger

### inventory_batches
id PK; goods_receipt_line_id FK unique; medicine_id FK; batch_number; manufactured_on; expires_on; quantity_received DECIMAL(12,3); quantity_on_hand DECIMAL(12,3) default 0; unit_cost DECIMAL(12,4); status; timestamps.

Statuses: active, quarantined, recalled, expired, depleted. Indexes: (medicine_id, expires_on, status), (batch_number, medicine_id). Expiry date is checked at sale time even if status has not yet been refreshed.

### inventory_movements
id PK; movement_number VARCHAR(50) unique; batch_id FK; movement_type; quantity_delta DECIMAL(12,3); quantity_after DECIMAL(12,3); source_type; source_id; reason_code; notes; actor_user_id FK users; idempotency_key nullable unique; occurred_at.

Movement types: receipt, sale, customer_return_restock, supplier_return, damage_writeoff, expiry_writeoff, adjustment_in, adjustment_out, reversal. Positive delta increases stock; negative delta decreases it. Zero delta is prohibited. Indexes: (batch_id, occurred_at), (source_type, source_id).

The movement and batch balance update happen in one transaction. Lock the batch before calculating the new balance. Reconciliation compares opening receipt quantity plus all movement deltas against current batch balance.

### stock_adjustments
id PK; adjustment_number unique; status; reason_code; notes; requested_by_id FK users; approved_by_id FK users nullable; posted_at; timestamps.

### stock_adjustment_lines
id PK; stock_adjustment_id FK; batch_id FK; counted_quantity DECIMAL(12,3); system_quantity_at_count DECIMAL(12,3); variance_quantity DECIMAL(12,3). Unique (stock_adjustment_id, batch_id).

Posting creates movement records. Posted adjustments cannot be edited.

## 6. Sales, payments, returns and refunds

### sales
id PK; receipt_number VARCHAR(40) unique; status; sold_at; cashier_user_id FK users; customer_display_name nullable; subtotal DECIMAL(12,2); discount_total DECIMAL(12,2) default 0; tax_total DECIMAL(12,2) default 0; total_amount DECIMAL(12,2); currency_code CHAR(3) default INR; idempotency_key VARCHAR(100) unique; posted_at; timestamps.

Statuses: draft, posted, partially_returned, returned, voided. Tax and discount remain zero unless a reviewed policy/configuration is implemented. No tax-compliance claim is made.

### sale_lines
id PK; sale_id FK; line_number; medicine_id FK; medicine_name_snapshot; sku_snapshot; quantity DECIMAL(12,3); unit_price DECIMAL(12,4); discount_amount DECIMAL(12,2) default 0; line_total DECIMAL(12,2). Unique (sale_id, line_number).

### sale_batch_allocations
id PK; sale_line_id FK; batch_id FK; quantity DECIMAL(12,3); unit_price_snapshot DECIMAL(12,4); unit_cost_snapshot DECIMAL(12,4). Unique (sale_line_id, batch_id).

A sale line may consume multiple batches. Allocation quantities must sum to the line quantity at posting. Allocate FEFO: earliest eligible expiry first, with deterministic tie-breakers.

### payments
id PK; sale_id FK; method; status; amount DECIMAL(12,2); reference; received_at; recorded_by_id FK users; timestamps.

Methods initially: cash, card, UPI, other. Statuses: pending, completed, failed, refunded, partially_refunded. Never store card PAN, CVV, UPI PIN or payment credentials.

### sale_returns
id PK; return_number unique; sale_id FK; status; reason_code; notes; requested_by_id FK users; approved_by_id FK users nullable; posted_at; timestamps.

### sale_return_lines
id PK; sale_return_id FK; sale_line_id FK; batch_id FK; quantity DECIMAL(12,3); unit_refund_amount DECIMAL(12,4); disposition; notes.

Disposition is explicit: restock (only when policy permits and authorized), quarantine, or damaged/write-off. Returned goods are never automatically sellable.

### refunds
id PK; refund_number unique; sale_return_id FK; payment_id FK nullable; method; status; amount DECIMAL(12,2); reference; processed_by_id FK users; processed_at.

Refunds cannot exceed refundable returned-line value or captured payment balance.

## 7. Audit and idempotency

### audit_events
id PK; actor_user_id FK users nullable for system events; action; entity_type; entity_id nullable; request_id; ip_address VARCHAR(45); metadata_json; occurred_at. Indexes: (entity_type, entity_id, occurred_at), (actor_user_id, occurred_at).

Use allow-listed, size-limited metadata. Never log passwords, hashes, session tokens, payment secrets or unnecessary personal data.

### idempotency_records
id PK; key VARCHAR(100) unique; operation; request_fingerprint CHAR(64); response_status; response_reference; created_at; expires_at.

Reusing a key with a different request fingerprint is rejected. Critical transaction entities also retain unique idempotency keys.

## 8. Constraints and indexes

- Positive quantities for receipt, sale, allocation and return lines where required.
- Nonnegative prices, costs, totals and batch on-hand balance.
- Batch expiry is required; manufacture date cannot be after expiry.
- Unique business numbers and idempotency keys.
- Unique line numbers within parent documents.
- Restrictive foreign keys for posted transaction history.
- Index foreign keys and operational filters, especially batch FEFO selection, sales date/status and procurement date/status.
- Cross-row invariants (allocation sums, payment totals, return totals, ledger reconciliation) are enforced in transaction services and reconciliation jobs, with integration tests. Ordinary row CHECK constraints cannot enforce these reliably.

## 9. Transaction boundaries

### Post goods receipt
Validate permission/state; lock receipt and linked order lines; validate quantities; create batches and positive receipt movements; update received quantities/order state; mark receipt posted; write audit event; commit once. Any failure rolls everything back.

### Post sale
Validate permission, idempotency, active medicines, quantities, prices and tender; lock eligible batches in deterministic FEFO order; verify stock for all lines; create sale and immutable snapshots; allocate batches; write negative movements and update balances; record payments, totals, receipt number, posted state and audit event; commit once. A failed operation leaves no partial sale, payment or stock decrement.

### Post return
Lock original sale lines/allocations; ensure cumulative returned quantities do not exceed sold quantities; validate approval and disposition; create return/refund records; create positive movement only for approved restock; update sale return state and audit; commit once.

### Post adjustment
Require reason and permission; require second-person approval above a configurable threshold; lock batches; capture system/count quantities; create adjustment and signed movement; update balance and audit; commit once.

Use row-level locks and deterministic lock ordering. Concurrency tests must run against the supported MySQL version; SQLite tests alone do not prove MySQL locking behavior.

## 10. Migration sequence

1. Verify hosted database engine/version, MySQL compatibility, backup/restore and TLS behavior.
2. Add application configuration, health checks, SQLAlchemy and Alembic infrastructure.
3. Create identity, roles, permissions and audit tables; seed non-secret role/permission definitions.
4. Create catalog and supplier tables.
5. Create procurement and goods receipt tables.
6. Create inventory batches, movement ledger, adjustments and reconciliation command.
7. Create sales, allocations, payments, returns and refunds.
8. Add idempotency infrastructure and verified indexes/constraints.
9. Rehearse legacy data mapping in a disposable database. Report ambiguous/inconsistent records; never silently invent history.
10. Rehearse backup/restore, migration, counts, financial/stock reconciliation, smoke tests and rollback before any production release.

Legacy sample data is demonstration data and must not be imported as actual pharmacy transactions. No production migration or cutover occurs without an explicit release decision and verified backup.

## 11. Release-blocking checks

- Clean schema creation and Alembic upgrade on the supported MySQL version.
- Inspect actual foreign keys, unique constraints, indexes and CHECK behavior in MySQL.
- Concurrent sales cannot oversell.
- Duplicate submissions do not double-post.
- Receipt, sale, return and adjustment failures roll back all related rows and movements.
- Batch balances reconcile with the movement ledger.
- Allocations reconcile with sale lines; payments reconcile with sale totals; refunds reconcile with return value.
- Posted transactions cannot be silently edited/deleted.
- Every sensitive action has permission-denial tests.
- Backup restore and cutover rehearsal pass before production deployment.
