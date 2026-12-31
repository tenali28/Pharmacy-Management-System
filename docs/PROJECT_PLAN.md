# Pharmacy Operations Platform — Project Plan

## Product goal

Evolve the original academic Pharmacy Management System into a maintainable, secure, testable pharmacy operations platform. The system is intended as a portfolio-grade, realistic business application and a demonstrable learning project. It is not a certified clinical system, a substitute for pharmacist judgment, or a claim of regulatory compliance.

## Operating model

The initial product models a single pharmacy branch. The design should avoid blocking a future multi-branch model, but multi-tenancy and enterprise deployment are not first-release requirements.

Primary users:
- **Owner / Administrator:** manages users, configuration, master data, reporting, and operational oversight.
- **Pharmacist:** manages dispensing and sales workflows, subject to permissions.
- **Inventory / Procurement Staff:** manages suppliers, purchase orders, goods receipt, batches, and stock adjustments.
- **Cashier:** creates sales and handles permitted payment workflows.

Roles must be permission-based. A role name alone must not be treated as authorization; server-side permission checks are required for every protected operation.

## Core business capabilities

1. Identity, authentication, authorization, and staff management.
2. Medicine catalog, categories, units, tax classification fields where configured, and supplier associations.
3. Procurement: purchase orders, supplier invoices, goods receipt, partial receipt, and purchase history.
4. Batch inventory: batch number, manufacture/expiry dates where applicable, received quantity, available quantity, purchase cost, selling price, and stock status.
5. Point of sale: cart with multiple line items, batch allocation, price snapshots, payment recording, receipt, and transaction history.
6. Inventory movement ledger: immutable records for receipts, sales, returns, adjustments, and reversals. Current stock must be reconcilable to the ledger.
7. FEFO allocation: eligible stock is allocated by earliest expiry first, with explicit handling for expired, recalled, quarantined, and otherwise unavailable stock.
8. Returns, voids, refunds, damaged goods, expiry write-offs, and controlled stock adjustments.
9. Operational reporting: sales, purchases, stock on hand, low stock, near expiry, expired stock, and gross margin estimates with clearly documented cost methodology.
10. Audit trail for sensitive master-data, access-control, and inventory/financial actions.

## Non-functional requirements

- Use decimal arithmetic for money; never binary floating-point for persisted monetary calculations.
- Use database transactions for multi-step business operations.
- Protect stock-changing workflows against concurrent overselling and duplicate submission.
- Validate inputs on the server; client validation is only a usability aid.
- Enforce authorization in backend services/routes, not only by hiding UI controls.
- Use CSRF protection for cookie-authenticated state-changing requests.
- Store secrets in environment variables or a secret manager; never commit credentials.
- Use migrations for schema evolution. Application startup must never silently drop or recreate a database.
- Provide automated tests for business rules, authorization, transaction rollback, and critical workflows.
- Provide structured logs, health checks, reproducible local setup, and deployment documentation.
- Keep personally identifiable customer data minimal and optional where operationally possible.

## Architectural direction

Start with a **modular monolith**. Separate HTTP routes, application services, domain rules, persistence, and templates. A microservice architecture would add operational complexity without a demonstrated need.

Preferred direction:
- Flask application factory and blueprints.
- SQLAlchemy ORM/Core with explicit transaction boundaries.
- Alembic migrations.
- Form/request validation and centralized error handling.
- Flask-Login or equivalent session authentication with explicit permission checks.
- CSRF protection.
- MySQL compatibility retained initially unless a measured technical reason justifies a database migration. Database portability should be improved through SQLAlchemy and migration discipline, not assumed.
- Server-rendered responsive UI first; introduce a separate frontend only if the product requirements justify it.

## Important domain invariants

- A sale may consume only eligible, non-expired, non-quarantined stock.
- A batch's available quantity cannot become negative.
- A sale's recorded price and cost basis are snapshots; later catalog price changes must not rewrite historical transactions.
- A posted transaction is not silently edited or deleted. Corrections use explicit void, return, refund, or reversal workflows with audit records.
- Every stock change has a corresponding movement record and reference to its originating business event.
- Reversals are traceable and idempotent.
- Procurement receipt and inventory increase must commit atomically.
- Sale creation, batch allocation, stock decrement, payment record, and receipt number allocation must commit atomically.
- Derived stock balances must be reconcilable against the movement ledger.

## Delivery stages

### Stage 0 — Baseline and safety
- Record the current main-branch commit and repository tree.
- Keep the current deployed application and database untouched.
- Create an isolated development branch and use a separate development/test database.
- Inspect the full current source and database scripts before modifying existing files.
- Identify deployment configuration and verify the current live environment only through non-destructive checks.

### Stage 1 — Engineering foundation
- Define package structure and application configuration.
- Introduce database access and migration tooling.
- Add automated test infrastructure and CI.
- Add security baseline: secret handling, secure session configuration, CSRF, password policy, and authorization design.
- Establish structured logging, health checks, and error handling.
- Preserve a rollback path for each migration.

### Stage 2 — Master data and access control
- Users, roles, permissions, account lifecycle, and audit events.
- Medicine, category, supplier, and unit-of-measure management.
- Validation, search, pagination, and archival behavior.

### Stage 3 — Procurement and inventory
- Purchase order lifecycle and supplier invoice references.
- Goods receipt with batch capture and partial receipt.
- Inventory movement ledger and stock reconciliation.
- FEFO allocation and expiry/recall controls.
- Low-stock and expiry views.

### Stage 4 — Point of sale and financial records
- Multi-item cart and sale lifecycle.
- Concurrency-safe batch allocation.
- Payment records and receipt generation.
- Returns, voids, refunds, and reversal workflows.
- Daily closing and reconciliation reports.

### Stage 5 — Reporting and usability
- Operational dashboards and reports.
- Responsive, accessible UI and useful empty/error states.
- Export only where data protection and authorization are handled.
- Demo dataset and repeatable demo scenarios.

### Stage 6 — Verification and release
- Unit, integration, and end-to-end tests.
- Security and dependency review.
- Migration rehearsal from a clean database and a copy of the previous schema.
- Deployment smoke tests and rollback rehearsal.
- Documentation, screenshots, architecture diagrams, and interview walkthrough.

## Definition of done

A feature is complete only when:
1. Its business rules are documented.
2. Server-side validation and authorization are implemented.
3. Database constraints and transaction boundaries protect its invariants.
4. Success, failure, boundary, and concurrency cases are tested as appropriate.
5. UI states and error handling are usable.
6. Logs and audit events exist where operationally relevant.
7. Documentation and demo steps are updated.
8. The feature passes the agreed CI checks.

## Explicit non-goals for the initial release

- Medical diagnosis or treatment recommendations.
- Automated prescription substitution or clinical decision-making.
- Claims of legal, tax, pharmacy, or healthcare regulatory compliance without a separate jurisdiction-specific review.
- Multi-tenant SaaS billing and complex enterprise integrations.
- Microservices solely for architectural appearance.
