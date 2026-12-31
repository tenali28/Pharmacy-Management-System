"""Authentication routes and permission guards."""

from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_user, logout_user

from ..extensions import db, login_manager
from ..models import User
from ..services.audit import record_audit_event


bp = Blueprint("auth", __name__, url_prefix="/auth")
MAX_FAILED_LOGINS = 5
LOCKOUT_DURATION = timedelta(minutes=15)


def _utc(value):
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _safe_next(value):
    if not value:
        return None
    target = urlsplit(value)
    if target.scheme or target.netloc or not value.startswith("/") or value.startswith("//"):
        return None
    return value


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(username=username).first()
        now = datetime.now(timezone.utc)
        locked_until = _utc(user.locked_until) if user else None

        if user and user.is_active and locked_until and locked_until > now:
            flash("Unable to sign in with those credentials. Try again later.", "error")
            return render_template("auth/login.html"), 429

        if user and user.is_active and user.check_password(password):
            user.failed_login_count = 0
            user.locked_until = None
            user.last_login_at = now
            login_user(user, remember=False, fresh=True)
            record_audit_event(
                actor_id=user.id,
                action="auth.login",
                entity_type="user",
                entity_id=user.id,
            )
            db.session.commit()
            current_app.logger.info("Successful staff login for user_id=%s", user.id)
            return redirect(_safe_next(request.args.get("next")) or url_for("dashboard.index"))

        if user and user.is_active:
            user.failed_login_count = (user.failed_login_count or 0) + 1
            if user.failed_login_count >= MAX_FAILED_LOGINS:
                user.locked_until = now + LOCKOUT_DURATION
            db.session.commit()
        current_app.logger.warning("Failed staff login attempt for username=%s", username[:80])
        flash("Unable to sign in with those credentials.", "error")

    return render_template("auth/login.html")


@bp.post("/logout")
def logout():
    if current_user.is_authenticated:
        user_id = current_user.id
        record_audit_event(
            actor_id=user_id,
            action="auth.logout",
            entity_type="user",
            entity_id=user_id,
        )
        db.session.commit()
        logout_user()
    return redirect(url_for("auth.login"))


def permission_required(permission_code):
    def decorator(view):
        from functools import wraps

        @wraps(view)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                return login_manager.unauthorized()
            if not current_user.has_permission(permission_code):
                abort(403)
            return view(*args, **kwargs)

        return wrapped
    return decorator
