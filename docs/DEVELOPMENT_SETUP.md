# Rebuild Development Setup

This guide applies to the isolated `rebuild/foundation` branch. The current production deployment still uses the legacy root-level `app.py`; do not point the live service at `wsgi.py` until the rebuild has passed its release gates.

## Requirements

- Python 3.12
- A local disposable MySQL database for integration work
- Git

## Local setup

1. Create and activate a virtual environment.
2. Install dependencies: `python -m pip install -r requirements.txt`.
3. Copy `.env.example` to `.env` and set a long random `FLASK_SECRET_KEY`.
4. Configure `DATABASE_URL` for a dedicated development database, or set all four `DB_HOST`, `DB_USER`, `DB_PASSWORD` and `DB_NAME` values.
5. Never use the production database as a development or test database.

The application factory is `pharmacy.create_app`. The legacy root `app.py` is intentionally left in place during the rebuild.

## Tests

Run the fast test suite with:

```bash
python -m pytest
```

The current tests use an in-memory SQLite database for basic model and application-factory behavior. This is not a substitute for MySQL integration tests. Row locking, isolation, CHECK enforcement, migrations and concurrent stock operations must be tested against the exact supported MySQL version before release.

## Database migrations

The rebuild uses Flask-Migrate/Alembic. Once the first reviewed migration is generated and committed, use:

```bash
flask --app 'pharmacy:create_app()' db upgrade
```

Do not use `db.create_all()` outside isolated tests. Do not run the legacy SQL reset scripts against any database containing data. Application startup must never create, drop or reset a database.

## Current boundary

The new package currently contains the application factory, shared extensions, initial identity/permission models, and catalog/supplier models. Business routes, procurement, batch inventory, sales, migrations and production integration are not complete yet. The health endpoints are infrastructure checks only; readiness checks database connectivity.
