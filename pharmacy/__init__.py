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
    migrate.init_app(app, db, compare_type=True, render_as_batch=False)

    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message_category = "warning"

    from . import models  # noqa: F401
    from .routes.auth import bp as auth_bp
    from .routes.catalog import bp as catalog_bp
    from .routes.customers import bp as customers_bp
    from .routes.dashboard import bp as dashboard_bp
    from .routes.inventory import bp as inventory_bp
    from .routes.recalls import bp as recalls_bp
    from .routes.procurement import bp as procurement_bp
    from .routes.staff import bp as staff_bp
    from .routes.supplier_returns import bp as supplier_returns_bp
    from .routes.sales import bp as sales_bp
    from .services.bootstrap import register_cli

    app.register_blueprint(auth_bp)
    app.register_blueprint(catalog_bp)
    app.register_blueprint(customers_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(inventory_bp)
    app.register_blueprint(recalls_bp)
    app.register_blueprint(procurement_bp)
    app.register_blueprint(staff_bp)
    app.register_blueprint(supplier_returns_bp)
    app.register_blueprint(sales_bp)

    register_cli(app)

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