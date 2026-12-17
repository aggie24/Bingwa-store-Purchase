from urllib.parse import urlparse

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user

from ..extensions import db, limiter
from ..forms import ChangePasswordForm, LoginForm, RegisterForm
from ..models import Order, User, utcnow
from ..services.audit import audit

bp = Blueprint("account", __name__, url_prefix="/account")


def _safe_next(target):
    if not target:
        return None
    parts = urlparse(target)
    if parts.scheme or parts.netloc or not target.startswith("/") or target.startswith("//"):
        return None
    return target


def _claim_session_orders(user):
    """Attach guest orders placed in this browser session to the new account."""
    refs = session.get("tracked_orders", [])
    if not refs:
        return
    for order in Order.query.filter(Order.reference.in_(refs), Order.user_id.is_(None)).all():
        order.user_id = user.id


@bp.route("/register", methods=["GET", "POST"])
@limiter.limit("5/minute;30/hour", methods=["POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("store.index"))
    form = RegisterForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        if User.query.filter_by(email=email).first():
            form.email.errors.append("An account with this email already exists. Sign in instead.")
        else:
            user = User(full_name=form.full_name.data.strip(), email=email,
                        phone=getattr(form.phone, "normalized", None) if form.phone.data else None)
            user.set_password(form.password.data)
            db.session.add(user)
            db.session.flush()
            _claim_session_orders(user)
            db.session.commit()
            login_user(user)
            flash("Your account is ready. Pick a plan to get started.", "success")
            return redirect(url_for("store.index"))
    return render_template("account/register.html", form=form)


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10/minute;50/hour", methods=["POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("admin.dashboard" if current_user.is_admin else "store.index"))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.strip().lower()).first()
        if user and user.check_password(form.password.data) and user.is_active:
            session.clear()  # prevent session fixation
            login_user(user, remember=form.remember.data)
            user.last_login_at = utcnow()
            if user.is_admin:
                audit("admin.login", user.email, request.remote_addr, actor=user)
            db.session.commit()
            dest = _safe_next(request.args.get("next"))
            return redirect(dest or url_for("admin.dashboard" if user.is_admin else "store.index"))
        flash("Email or password is incorrect.", "danger")
    return render_template("account/login.html", form=form, admin_mode=False)


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    # Clear first: logout_user() then records that the "remember me" cookie must be
    # deleted. Clearing afterwards erased that note and left people signed in.
    session.clear()
    logout_user()
    return redirect(url_for("store.welcome"))


@bp.route("/orders")
@login_required
def orders():
    page = request.args.get("page", 1, type=int)
    pagination = (current_user.orders.order_by(Order.created_at.desc())
                  .paginate(page=page, per_page=15, error_out=False))
    return render_template("account/orders.html", pagination=pagination)


@bp.route("/password", methods=["GET", "POST"])
@login_required
def change_password():
    form = ChangePasswordForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.current.data):
            form.current.errors.append("Current password is incorrect.")
        else:
            current_user.set_password(form.password.data)
            db.session.commit()
            flash("Password changed.", "success")
            return redirect(url_for("account.orders"))
    return render_template("account/password.html", form=form)
