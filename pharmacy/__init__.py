"""Pharmacy Operations Platform application package."""

from flask import Flask, jsonify

from .config import Config
from .extensions import csrf, db, login_manager, migrate


def create_app(config_overrides=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if config_overrides:
        app.config.update(config_overrides)

    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("Set FLASK_SECRET_KEY before starting the application.")
    if not app.config.get("SQLALCHEMY_DATABASE_URI"):
        app.config["SQLALCHEMY_DATABASE_URI"] = Config._database_uri()

    db.init_app(app)
    migrate.init_app(app, db, compare_type=True)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message_category = "warning"

    # Import models so Alembic discovers all mapped tables.
    from . import models  # noqa: F401

    @app.get("/health/live")
    def liveness():
        return jsonify(status="ok"), 200

    @app.get("/health/ready")
    def readiness():
        from sqlalchemy import text

        try:
            db.session.execute(text("SELECT 1"))
        except Exception:
            app.logger.exception("Database readiness check failed")
            return jsonify(status="unavailable"), 503
        return jsonify(status="ok"), 200

    return app
