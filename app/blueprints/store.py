from decimal import Decimal

from flask import (Blueprint, abort, current_app, flash, jsonify, redirect, render_template,
                   request, session, url_for)
from flask_login import current_user

from ..extensions import db, limiter
from ..forms import CheckoutForm, ConfirmForm, TrackOrderForm
from ..models import Order, Plan
from ..services import payments
from ..services.phone import mask_phone

bp = Blueprint("store", __name__)

TRACK_SESSION_KEY = "tracked_orders"


def _remember_order(order):
    refs = session.get(TRACK_SESSION_KEY, [])
    if order.reference not in refs:
        refs = (refs + [order.reference])[-20:]
        session[TRACK_SESSION_KEY] = refs


def _can_view(order, token=None):
    if token and token == order.tracking_token:
        return True
    if order.reference in session.get(TRACK_SESSION_KEY, []):
        return True
    if current_user.is_authenticated and (current_user.is_admin or order.user_id == current_user.id):
        return True
    return False


@bp.route("/")
def welcome():
    """Landing page: short intro animation, then choose guest, customer or admin.

    Always shown, even to someone already signed in: they get a "continue" button
    and a sign-out button instead of the sign-in choices.
    """
    return render_template("store/welcome.html")


@bp.route("/guest")
def continue_as_guest():
    session["guest"] = True
    return redirect(url_for("store.index"))


@bp.route("/plans")
def index():
    plans = (Plan.query.filter_by(is_active=True)
             .order_by(Plan.sort_order, Plan.price).all())
    cat_order = [k for k, _ in Plan.CATEGORIES]
    sections = []
    for ptype, label in Plan.TYPES:
        items = [p for p in plans if (p.plan_type or "data") == ptype]
        groups = []
        for cat, cat_label in Plan.CATEGORIES:
            in_cat = [p for p in items if p.category == cat]
            if in_cat:
                groups.append((cat_label, in_cat))
        sections.append((ptype, label, groups))
    active = request.args.get("type")
    if active not in {t for t, _ in Plan.TYPES}:
        active = "data"
    return render_template("store/index.html", sections=sections, active=active,
                           payments_enabled=payments.payments_enabled())


@bp.route("/buy/<int:plan_id>", methods=["GET", "POST"])
@limiter.limit("20/minute;100/hour", methods=["POST"])
def checkout(plan_id):
    plan = db.session.get(Plan, plan_id)
    if not plan or not plan.is_active:
        flash("That bundle is no longer available. Pick another one.", "warning")
        return redirect(url_for("store.index"))

    form = CheckoutForm(plan_id=plan.id)
    if request.method == "GET" and current_user.is_authenticated and current_user.phone:
        form.recipient_phone.data = "0" + current_user.phone[3:]
        form.payer_phone.data = "0" + current_user.phone[3:]

    if form.validate_on_submit():
        recipient = form.recipient_phone.normalized
        payer = form.payer_phone.normalized

        order = Order(
            reference=Order.new_reference(),
            tracking_token=Order.new_tracking_token(),
            user_id=current_user.id if current_user.is_authenticated else None,
            plan=plan,
            plan_name=plan.name,
            plan_type=plan.plan_type or "data",
            quantity=plan.amount_value,
            data_mb=plan.data_mb or 0,
            validity_hours=plan.validity_hours,
            amount=Decimal(plan.price),
            recipient_phone=recipient,
            payer_phone=payer,
        )
        db.session.add(order)
        db.session.commit()
        _remember_order(order)

        if payments.payments_enabled():
            try:
                payments.initiate_stk_push(order)
                flash("Check your phone and enter your M-PESA PIN to pay.", "info")
            except payments.PaymentError as exc:
                flash(str(exc), "danger")
        return redirect(url_for("store.order_status", reference=order.reference, t=order.tracking_token))

    return render_template("store/checkout.html", plan=plan, form=form,
                           payments_enabled=payments.payments_enabled())


@bp.route("/order/<reference>")
def order_status(reference):
    order = Order.query.filter_by(reference=reference.upper()).first()
    token = request.args.get("t")
    if not order or not _can_view(order, token):
        abort(404)
    if token == order.tracking_token:
        _remember_order(order)
    payments.refresh_order_payment(order)
    return render_template("store/order_status.html", order=order, form=ConfirmForm(),
                           payments_enabled=payments.payments_enabled(),
                           simulator=payments.simulator_enabled(), mask_phone=mask_phone)


@bp.route("/order/<reference>/status.json")
@limiter.limit("60/minute")
def order_status_json(reference):
    order = Order.query.filter_by(reference=reference.upper()).first()
    if not order or not _can_view(order, request.args.get("t")):
        abort(404)
    payments.refresh_order_payment(order)
    return jsonify(reference=order.reference, payment_status=order.payment_status,
                   fulfilment_status=order.fulfilment_status)


@bp.route("/order/<reference>/pay", methods=["POST"])
@limiter.limit("5/minute;20/hour")
def retry_payment(reference):
    order = Order.query.filter_by(reference=reference.upper()).first()
    if not order or not _can_view(order):
        abort(404)
    form = ConfirmForm()
    if not form.validate_on_submit():
        abort(400)
    if not order.plan or not order.plan.is_active:
        flash("This bundle is no longer on sale. Place a new order.", "warning")
    elif not payments.payments_enabled():
        flash("M-PESA payments are not set up yet. Try again later.", "warning")
    else:
        try:
            payments.initiate_stk_push(order)
            flash("We sent a new M-PESA prompt to your phone.", "info")
        except payments.PaymentError as exc:
            flash(str(exc), "danger")
    return redirect(url_for("store.order_status", reference=order.reference))


@bp.route("/order/<reference>/simulate/<outcome>", methods=["POST"])
def simulate(reference, outcome):
    if not payments.simulator_enabled():
        abort(404)
    order = Order.query.filter_by(reference=reference.upper()).first()
    if not order or not _can_view(order) or not order.is_payable:
        abort(404)
    form = ConfirmForm()
    if not form.validate_on_submit():
        abort(400)
    payments.simulate_payment(order, success=(outcome == "success"))
    flash("Simulated payment recorded (development only).", "secondary")
    return redirect(url_for("store.order_status", reference=order.reference))


@bp.route("/track", methods=["GET", "POST"])
@limiter.limit("10/minute;60/hour", methods=["POST"])
def track():
    form = TrackOrderForm()
    if form.validate_on_submit():
        ref = form.reference.data.strip().upper()
        phone = form.phone.normalized
        order = Order.query.filter_by(reference=ref).first()
        if order and phone in {order.recipient_phone, order.payer_phone}:
            _remember_order(order)
            return redirect(url_for("store.order_status", reference=order.reference))
        flash("We could not find an order with that reference and phone number. "
              "Check both and try again.", "warning")
    return render_template("store/track.html", form=form)


@bp.route("/help")
def help_page():
    return render_template("store/help.html")
