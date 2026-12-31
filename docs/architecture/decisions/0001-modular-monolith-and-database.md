# ADR 0001: Modular monolith and persistence strategy

- **Status:** Accepted as the initial implementation direction
- **Date:** 2026-12-31

## Context

The existing application is a small Flask application with MySQL persistence and server-rendered templates. The target is a substantially more realistic pharmacy operations system with procurement, batch inventory, point of sale, returns, auditability, and automated verification.

The system is a single portfolio project with one initial pharmacy deployment. There is no demonstrated need to operate independently deployable services.

## Decisions

### 1. Use a modular monolith

Keep one deployable application, but separate responsibilities into clear modules:
- application creation and configuration;
- HTTP blueprints and request/response concerns;
- application services and transaction orchestration;
- domain rules and value objects;
- persistence models and repositories;
- templates and static assets;
- migrations and tests.

Do not introduce microservices unless independent scaling, ownership, or integration requirements later justify them.

### 2. Retain MySQL initially; improve persistence discipline

The existing project is configured around MySQL. The first modernization should not combine a full application rewrite with an unproven database migration. Use SQLAlchemy and Alembic to improve transaction management, schema evolution, and testability while retaining MySQL compatibility.

SQLite may be used for fast isolated tests only where its behavior is representative. Critical locking, isolation, constraints, and migration tests must also run against the selected MySQL version in CI or a dedicated integration environment.

A move to PostgreSQL can be reconsidered after the domain model and tests are established, with an explicit compatibility assessment and migration rehearsal.

### 3. Use explicit migrations

No application startup path may drop, recreate, or silently mutate an existing database schema. Alembic migrations must be reviewed and applied deliberately. Destructive reset scripts, if ever needed for local demos, must require an explicit development-only command and reject production configuration.

### 4. Treat inventory as a ledger-backed domain

Stock movements are first-class records. Receipts, sales, returns, adjustments, write-offs, and reversals must be traceable. A cached/current batch balance may be maintained for efficient reads, but it must be reconcilable to the movement ledger.

### 5. Keep business rules out of route handlers

Routes authenticate, authorize, validate request shape, call application services, and render/return results. Services coordinate transactions. Domain logic enforces invariants. Persistence code does not decide business policy.

## Consequences

- The initial architecture remains deployable on the current style of hosting.
- The project can be tested incrementally without requiring a frontend rewrite.
- MySQL-specific locking behavior must be tested explicitly.
- The schema and service layer may be more elaborate than the original app, but the complexity supports actual business requirements rather than service decomposition for its own sake.
- Database migrations and a separate development database are mandatory before changing production data.
