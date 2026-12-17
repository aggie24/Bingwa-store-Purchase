from datetime import timedelta
from functools import wraps

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask import session
from flask_login import current_user, login_required, login_user

from ..extensions import limiter
from ..forms import LoginForm
from sqlalchemy import func, or_

from ..extensions import db
from ..forms import ConfirmForm, FulfilmentForm, PlanForm
from ..models import AuditLog, Order, Payment, Plan, User, utcnow
from ..services import fulfilment, payments
from ..services.audit import audit
from ..services.phone import InvalidPhone, normalize_ke_phone

bp = Blueprint("admin", __name__, url_prefix="/admin")


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for("admin.login", next=request.full_path.rstrip("?")))
        if not current_user.is_admin:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10/minute;50/hour", methods=["POST"])
def login():
    if current_user.is_authenticated and current_user.is_admin:
        return redirect(url_for("admin.dashboard"))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.strip().lower()).first()
        if user and user.check_password(form.password.data) and user.is_active and user.is_admin:
            session.clear()
            login_user(user, remember=form.remember.data)
            user.last_login_at = utcnow()
            audit("admin.login", user.email, request.remote_addr, actor=user)
            db.session.commit()
            from .account import _safe_next
            dest = _safe_next(request.args.get("next"))
            return redirect(dest if dest and dest.startswith("/admin") else url_for("admin.dashboard"))
        # Same message whether the account is missing, wrong password or not an admin.
        flash("Email or password is incorrect, or this account is not an administrator.", "danger")
    return render_template("account/login.html", form=form, admin_mode=True)


def _revenue_since(start):
    q = db.session.query(func.coalesce(func.sum(Order.amount), 0), func.count(Order.id)).filter(
        Order.payment_status == Order.PAY_PAID)
    if start is not None:
        q = q.filter(Order.paid_at >= start)
    total, count = q.one()
    return total, count


@bp.route("/")
@admin_required
def dashboard():
    now = utcnow()
    # Kenya is UTC+3; "today" means the Nairobi calendar day.
    nairobi_now = now + timedelta(hours=3)
    today_start = nairobi_now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(hours=3)
    stats = {
        "today": _revenue_since(today_start),
        "week": _revenue_since(now - timedelta(days=7)),
        "month": _revenue_since(now - timedelta(days=30)),
        "all": _revenue_since(None),
    }
    queue_count = Order.query.filter(Order.payment_status == Order.PAY_PAID,
                                     Order.fulfilment_status.in_([Order.FUL_QUEUED, Order.FUL_FAILED])).count()
    unverified = Payment.query.filter_by(status=Payment.STATUS_UNVERIFIED).count()

    # Daily paid sales for the last 14 days (computed in Python for DB portability)
    since = today_start - timedelta(days=13)
    rows = Order.query.with_entities(Order.paid_at, Order.amount).filter(
        Order.payment_status == Order.PAY_PAID, Order.paid_at >= since).all()
    days = [(since + timedelta(days=i)) for i in range(14)]
    series = {(d + timedelta(hours=3)).date(): 0 for d in days}
    for paid_at, amount in rows:
        key = (paid_at + timedelta(hours=3)).date()
        if key in series:
            series[key] += float(amount)
    chart = [{"label": k.strftime("%d %b"), "value": v} for k, v in series.items()]
    max_value = max([c["value"] for c in chart] + [1])

    top_plans = (db.session.query(Order.plan_name, func.count(Order.id), func.sum(Order.amount))
                 .filter(Order.payment_status == Order.PAY_PAID)
                 .group_by(Order.plan_name).order_by(func.count(Order.id).desc()).limit(5).all())
    recent = Order.query.order_by(Order.created_at.desc()).limit(8).all()
    return render_template("admin/dashboard.html", stats=stats, queue_count=queue_count,
                           unverified=unverified, chart=chart, max_value=max_value,
                           top_plans=top_plans, recent=recent,
                           payments_enabled=payments.payments_enabled())


# ---------- Plans ----------

@bp.route("/plans")
@admin_required
def plans():
    items = Plan.query.order_by(Plan.plan_type, Plan.category, Plan.sort_order, Plan.price).all()
    return render_template("admin/plans.html", plans=items, form=ConfirmForm())


@bp.route("/plans/new", methods=["GET", "POST"])
@admin_required
def plan_new():
    form = PlanForm()
    if form.validate_on_submit():
        plan = Plan()
        form.populate_obj(plan)
        plan.sort_order = plan.sort_order or 0
        plan.data_mb = plan.quantity if plan.plan_type == "data" else 0
        db.session.add(plan)
        db.session.flush()
        audit("plan.create", f"plan:{plan.id}", f"{plan.name} KES {plan.price}")
        db.session.commit()
        flash(f"Added {plan.name}.", "success")
        return redirect(url_for("admin.plans"))
    return render_template("admin/plan_form.html", form=form, plan=None)


@bp.route("/plans/<int:plan_id>/edit", methods=["GET", "POST"])
@admin_required
def plan_edit(plan_id):
    plan = db.session.get(Plan, plan_id) or abort(404)
    form = PlanForm(obj=plan)
    if form.validate_on_submit():
        before = f"{plan.name} KES {plan.price} {plan.item_label} {plan.validity_hours}h active={plan.is_active}"
        form.populate_obj(plan)
        plan.sort_order = plan.sort_order or 0
        plan.data_mb = plan.quantity if plan.plan_type == "data" else 0
        after = f"{plan.name} KES {plan.price} {plan.item_label} {plan.validity_hours}h active={plan.is_active}"
        audit("plan.update", f"plan:{plan.id}", f"{before} -> {after}")
        db.session.commit()
        flash(f"Saved {plan.name}.", "success")
        return redirect(url_for("admin.plans"))
    return render_template("admin/plan_form.html", form=form, plan=plan)


@bp.route("/plans/<int:plan_id>/toggle", methods=["POST"])
@admin_required
def plan_toggle(plan_id):
    plan = db.session.get(Plan, plan_id) or abort(404)
    if not ConfirmForm().validate_on_submit():
        abort(400)
    plan.is_active = not plan.is_active
    audit("plan.toggle", f"plan:{plan.id}", f"active={plan.is_active}")
    db.session.commit()
    flash(f"{plan.name} is now {'visible' if plan.is_active else 'hidden'}.", "success")
    return redirect(url_for("admin.plans"))


@bp.route("/plans/<int:plan_id>/delete", methods=["POST"])
@admin_required
def plan_delete(plan_id):
    plan = db.session.get(Plan, plan_id) or abort(404)
    if not ConfirmForm().validate_on_submit():
        abort(400)
    if plan.orders.count():
        plan.is_active = False
        audit("plan.deactivate", f"plan:{plan.id}", "delete requested but plan has orders")
        db.session.commit()
        flash(f"{plan.name} has orders, so it was hidden instead of deleted. Order history is kept.", "warning")
    else:
        name = plan.name
        audit("plan.delete", f"plan:{plan.id}", name)
        db.session.delete(plan)
        db.session.commit()
        flash(f"Deleted {name}.", "success")
    return redirect(url_for("admin.plans"))


# ---------- Orders ----------

@bp.route("/orders")
@admin_required
def orders():
    q = Order.query
    pay = request.args.get("payment")
    ful = request.args.get("fulfilment")
    search = (request.args.get("q") or "").strip()
    if pay in Order.PAYMENT_STATUSES:
        q = q.filter(Order.payment_status == pay)
    if ful in Order.FULFILMENT_STATUSES:
        q = q.filter(Order.fulfilment_status == ful)
    if search:
        conds = [Order.reference == search.upper()]
        try:
            msisdn = normalize_ke_phone(search)
            conds += [Order.recipient_phone == msisdn, Order.payer_phone == msisdn]
        except InvalidPhone:
            pass
        q = q.filter(or_(*conds))
    page = request.args.get("page", 1, type=int)
    pagination = q.order_by(Order.created_at.desc()).paginate(page=page, per_page=25, error_out=False)
    return render_template("admin/orders.html", pagination=pagination, pay=pay, ful=ful, search=search,
                           Order=Order)


@bp.route("/orders/<reference>", methods=["GET", "POST"])
@admin_required
def order_detail(reference):
    order = Order.query.filter_by(reference=reference).first_or_404()
    form = FulfilmentForm(status=order.fulfilment_status, note=order.fulfilment_note)
    if form.validate_on_submit():
        try:
            fulfilment.set_fulfilment_status(order, form.status.data, form.note.data, current_user)
            flash("Delivery status updated.", "success")
            return redirect(url_for("admin.order_detail", reference=order.reference))
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return render_template("admin/order_detail.html", order=order, form=form, confirm=ConfirmForm(),
                           payments_list=order.payments.all())


@bp.route("/payments/<int:payment_id>/verify", methods=["POST"])
@admin_required
def payment_verify(payment_id):
    payment = db.session.get(Payment, payment_id) or abort(404)
    if not ConfirmForm().validate_on_submit():
        abort(400)
    if not payments.payments_enabled():
        flash("M-PESA is not configured, so the payment cannot be checked.", "warning")
    else:
        result = payments.verify_payment(payment)
        audit("payment.verify", f"payment:{payment.id}", result)
        db.session.commit()
        flash(f"M-PESA says: {result.replace('_', ' ')}.", "info")
    return redirect(url_for("admin.order_detail", reference=payment.order.reference))


# ---------- Transactions ----------

@bp.route("/transactions")
@admin_required
def transactions():
    q = Payment.query
    status = request.args.get("status")
    if status:
        q = q.filter(Payment.status == status)
    search = (request.args.get("q") or "").strip()
    if search:
        q = q.join(Order).filter(or_(Payment.mpesa_receipt == search.upper(),
                                     Order.reference == search.upper()))
    page = request.args.get("page", 1, type=int)
    pagination = q.order_by(Payment.created_at.desc()).paginate(page=page, per_page=30, error_out=False)
    statuses = [Payment.STATUS_INITIATED, Payment.STATUS_UNVERIFIED, Payment.STATUS_SUCCESS,
                Payment.STATUS_FAILED, Payment.STATUS_CANCELLED, Payment.STATUS_ERROR]
    return render_template("admin/transactions.html", pagination=pagination, status=status,
                           statuses=statuses, search=search)


# ---------- Customers & audit ----------

@bp.route("/customers")
@admin_required
def customers():
    page = request.args.get("page", 1, type=int)
    pagination = (User.query.filter_by(role=User.ROLE_CUSTOMER).order_by(User.created_at.desc())
                  .paginate(page=page, per_page=30, error_out=False))
    return render_template("admin/customers.html", pagination=pagination)


@bp.route("/activity")
@admin_required
def activity():
    page = request.args.get("page", 1, type=int)
    pagination = AuditLog.query.order_by(AuditLog.created_at.desc()).paginate(
        page=page, per_page=50, error_out=False)
    return render_template("admin/activity.html", pagination=pagination)
