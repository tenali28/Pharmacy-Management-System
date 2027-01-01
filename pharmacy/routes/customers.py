
"""Customer directory, maintenance, and purchase-history routes."""

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from ..extensions import db
from ..models import Customer, Sale
from ..services.audit import record_audit_event
from ..services.customers import (
    CustomerOperationError,
    create_customer,
    deactivate_customer,
    get_customer,
    search_customers,
    update_customer,
)
from .auth import permission_required


bp = Blueprint("customers", __name__, url_prefix="/customers")


@bp.get("")
@login_required
@permission_required("customers.view")
def index():
    query = request.args.get("q", "").strip()
    page = request.args.get("page", 1, type=int) or 1

    try:
        results = search_customers(query, page=page, per_page=26)
    except CustomerOperationError as exc:
        abort(400, description=str(exc))

    return render_template(
        "customers/index.html",
        customers=results[:25],
        query=query,
        page=page,
        has_next=len(results) > 25,
    )


@bp.route("/new", methods=["GET", "POST"])
@login_required
@permission_required("customers.manage")
def create():
    if request.method == "POST":
        try:
            customer = create_customer(request.form.to_dict())
            db.session.flush()

            record_audit_event(
                actor_id=current_user.id,
                action="customers.customer.created",
                entity_type="customer",
                entity_id=customer.id,
                details={"customer_code": customer.customer_code},
            )
            db.session.commit()

            flash("Customer created successfully.", "success")
            return redirect(
                url_for("customers.detail", customer_id=customer.id)
            )

        except CustomerOperationError as exc:
            db.session.rollback()
            flash(str(exc), "error")

        except IntegrityError:
            db.session.rollback()
            flash(
                "The customer could not be saved because of a data conflict. "
                "Please try again.",
                "error",
            )

        except Exception:
            db.session.rollback()
            current_app.logger.exception("Could not create customer")
            flash("The customer could not be created.", "error")

    return render_template(
        "customers/form.html",
        customer=None,
        form_title="Add customer",
    )


@bp.get("/<int:customer_id>")
@login_required
@permission_required("customers.view")
def detail(customer_id):
    customer = get_customer(customer_id)

    if customer is None:
        abort(404)

    page = request.args.get("page", 1, type=int) or 1
    if page < 1:
        abort(400)

    sales = db.session.scalars(
        select(Sale)
        .where(Sale.customer_id == customer.id)
        .options(
            selectinload(Sale.cashier),
            selectinload(Sale.lines),
            selectinload(Sale.payments),
        )
        .order_by(Sale.created_at.desc(), Sale.id.desc())
        .offset((page - 1) * 25)
        .limit(26)
    ).all()

    return render_template(
        "customers/detail.html",
        customer=customer,
        sales=sales[:25],
        page=page,
        has_next=len(sales) > 25,
    )


@bp.route("/<int:customer_id>/edit", methods=["GET", "POST"])
@login_required
@permission_required("customers.manage")
def edit(customer_id):
    customer = get_customer(customer_id)

    if customer is None:
        abort(404)

    if request.method == "POST":
        try:
            update_customer(customer.id, request.form.to_dict())

            record_audit_event(
                actor_id=current_user.id,
                action="customers.customer.updated",
                entity_type="customer",
                entity_id=customer.id,
                details={"customer_code": customer.customer_code},
            )
            db.session.commit()

            flash("Customer updated successfully.", "success")
            return redirect(
                url_for("customers.detail", customer_id=customer.id)
            )

        except CustomerOperationError as exc:
            db.session.rollback()
            flash(str(exc), "error")

        except Exception:
            db.session.rollback()
            current_app.logger.exception("Could not update customer")
            flash("The customer could not be updated.", "error")

    return render_template(
        "customers/form.html",
        customer=customer,
        form_title="Edit customer",
    )


@bp.post("/<int:customer_id>/deactivate")
@login_required
@permission_required("customers.manage")
def deactivate(customer_id):
    customer = get_customer(customer_id)

    if customer is None:
        abort(404)

    try:
        deactivate_customer(customer.id)

        record_audit_event(
            actor_id=current_user.id,
            action="customers.customer.deactivated",
            entity_type="customer",
            entity_id=customer.id,
            details={"customer_code": customer.customer_code},
        )
        db.session.commit()

        flash(
            "Customer deactivated. Purchase history has been preserved.",
            "success",
        )

    except CustomerOperationError as exc:
        db.session.rollback()
        flash(str(exc), "error")

    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not deactivate customer")
        flash("The customer could not be deactivated.", "error")

    return redirect(url_for("customers.index"))
