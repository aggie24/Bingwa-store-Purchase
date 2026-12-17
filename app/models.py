import secrets
from datetime import datetime, timezone
from decimal import Decimal

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow():
    # Naive UTC timestamps: MySQL DATETIME has no time zone.
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    ROLE_CUSTOMER = "customer"
    ROLE_ADMIN = "admin"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(190), unique=True, nullable=False, index=True)
    phone = db.Column(db.String(12), nullable=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default=ROLE_CUSTOMER)
    is_active_account = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_login_at = db.Column(db.DateTime, nullable=True)

    orders = db.relationship("Order", back_populates="user", lazy="dynamic")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self):
        return self.role == self.ROLE_ADMIN

    @property
    def is_active(self):
        return self.is_active_account


class Plan(db.Model):
    __tablename__ = "plans"

    TYPES = [
        ("data", "Data bundles"),
        ("minutes", "Minutes"),
        ("sms", "SMS"),
    ]
    # Validity groups shown inside each type
    CATEGORIES = [
        ("hourly", "Hourly"),
        ("daily", "Daily"),
        ("weekly", "Weekly"),
        ("monthly", "Monthly"),
    ]

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    plan_type = db.Column(db.String(10), nullable=False, default="data", server_default="data", index=True)
    category = db.Column(db.String(20), nullable=False, default="daily", index=True)
    # Size of the offer: MB for data, minutes for voice, number of messages for SMS.
    quantity = db.Column(db.Integer, nullable=True)
    data_mb = db.Column(db.Integer, nullable=False, default=0)  # kept for older rows; equals quantity for data
    validity_hours = db.Column(db.Integer, nullable=False)
    price = db.Column(db.Numeric(10, 2), nullable=False)
    description = db.Column(db.String(255), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    orders = db.relationship("Order", back_populates="plan", lazy="dynamic")

    @property
    def amount_value(self):
        return self.quantity if self.quantity is not None else (self.data_mb or 0)

    @property
    def item_label(self):
        return item_label(self.plan_type or "data", self.amount_value)

    # Older templates and code call it data_label
    data_label = item_label

    @property
    def type_label(self):
        return dict(self.TYPES).get(self.plan_type, "Data bundles")

    @property
    def validity_label(self):
        h = self.validity_hours
        if h % (24 * 30) == 0:
            n = h // (24 * 30)
            return f"{n} month" + ("s" if n > 1 else "")
        if h % (24 * 7) == 0:
            n = h // (24 * 7)
            return f"{n} week" + ("s" if n > 1 else "")
        if h % 24 == 0:
            n = h // 24
            return f"{n} day" + ("s" if n > 1 else "")
        return f"{h} hour" + ("s" if h > 1 else "")

    @property
    def category_label(self):
        return dict(self.CATEGORIES).get(self.category, self.category.title())


def item_label(plan_type, qty):
    qty = int(qty or 0)
    if plan_type == "minutes":
        return f"{qty} min" + ("s" if qty != 1 else "")
    if plan_type == "sms":
        return f"{qty:,} SMS"
    if qty >= 1024:
        gb = qty / 1024
        return f"{gb:g}GB" if gb == int(gb) else f"{gb:.2f}".rstrip("0").rstrip(".") + "GB"
    return f"{qty}MB"


class Order(db.Model):
    __tablename__ = "orders"

    # Payment and fulfilment are tracked separately.
    PAY_PENDING = "pending"        # created, STK not yet accepted / awaiting PIN
    PAY_PROCESSING = "processing"  # STK push sent, waiting for callback
    PAY_PAID = "paid"
    PAY_FAILED = "failed"
    PAY_CANCELLED = "cancelled"
    PAY_EXPIRED = "expired"
    PAYMENT_STATUSES = [PAY_PENDING, PAY_PROCESSING, PAY_PAID, PAY_FAILED, PAY_CANCELLED, PAY_EXPIRED]

    FUL_NOT_STARTED = "not_started"
    FUL_QUEUED = "queued"          # paid, waiting for delivery
    FUL_DELIVERED = "delivered"
    FUL_FAILED = "failed"
    FUL_REFUNDED = "refunded"
    FULFILMENT_STATUSES = [FUL_NOT_STARTED, FUL_QUEUED, FUL_DELIVERED, FUL_FAILED, FUL_REFUNDED]

    id = db.Column(db.Integer, primary_key=True)
    reference = db.Column(db.String(16), unique=True, nullable=False, index=True)
    tracking_token = db.Column(db.String(64), unique=True, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    plan_id = db.Column(db.Integer, db.ForeignKey("plans.id"), nullable=False, index=True)

    # Snapshot of the plan at purchase time (plans can be edited later)
    plan_name = db.Column(db.String(120), nullable=False)
    plan_type = db.Column(db.String(10), nullable=False, default="data", server_default="data")
    quantity = db.Column(db.Integer, nullable=True)
    data_mb = db.Column(db.Integer, nullable=False, default=0)
    validity_hours = db.Column(db.Integer, nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)

    recipient_phone = db.Column(db.String(12), nullable=False, index=True)  # gets the bundle
    payer_phone = db.Column(db.String(12), nullable=False)                  # pays via M-PESA

    payment_status = db.Column(db.String(20), nullable=False, default=PAY_PENDING, index=True)
    fulfilment_status = db.Column(db.String(20), nullable=False, default=FUL_NOT_STARTED, index=True)
    fulfilment_note = db.Column(db.String(255), nullable=True)
    fulfilled_at = db.Column(db.DateTime, nullable=True)
    paid_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="orders")
    plan = db.relationship("Plan", back_populates="orders")
    payments = db.relationship(
        "Payment", back_populates="order", lazy="dynamic", order_by="Payment.created_at.desc()"
    )

    @staticmethod
    def new_reference():
        # BW + 8 unambiguous characters, e.g. BW7KQ2M9XA
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        while True:
            ref = "BW" + "".join(secrets.choice(alphabet) for _ in range(8))
            if not Order.query.filter_by(reference=ref).first():
                return ref

    @staticmethod
    def new_tracking_token():
        return secrets.token_urlsafe(32)

    @property
    def item_label(self):
        return item_label(self.plan_type or "data", self.quantity if self.quantity is not None else self.data_mb)

    data_label = item_label

    @property
    def validity_label(self):
        return Plan(validity_hours=self.validity_hours).validity_label

    @property
    def latest_payment(self):
        return self.payments.first()

    @property
    def is_payable(self):
        return self.payment_status in {self.PAY_PENDING, self.PAY_FAILED, self.PAY_CANCELLED}


class Payment(db.Model):
    """One row per STK Push attempt."""

    __tablename__ = "payments"

    STATUS_INITIATED = "initiated"
    STATUS_SUCCESS = "success"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"
    STATUS_ERROR = "error"  # request to Daraja itself failed
    STATUS_UNVERIFIED = "unverified"  # success callback received, STK Query not yet confirmed

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False, index=True)
    method = db.Column(db.String(20), nullable=False, default="mpesa_stk")
    phone = db.Column(db.String(12), nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    merchant_request_id = db.Column(db.String(64), nullable=True)
    checkout_request_id = db.Column(db.String(64), nullable=True, unique=True, index=True)
    mpesa_receipt = db.Column(db.String(32), nullable=True, unique=True)
    status = db.Column(db.String(20), nullable=False, default=STATUS_INITIATED, index=True)
    result_code = db.Column(db.String(10), nullable=True)
    result_desc = db.Column(db.String(255), nullable=True)
    callback_payload = db.Column(db.Text, nullable=True)
    is_simulated = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    order = db.relationship("Order", back_populates="payments")


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    action = db.Column(db.String(60), nullable=False)
    target = db.Column(db.String(60), nullable=True)
    detail = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    actor = db.relationship("User")


def money(value):
    return Decimal(value).quantize(Decimal("0.01"))
