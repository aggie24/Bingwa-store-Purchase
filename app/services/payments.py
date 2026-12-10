"""Payment orchestration: STK Push initiation, callback handling, verification.

Daraja callbacks are not signed, so a callback alone never marks an order
paid. Checks applied:
  1. The callback URL contains a long secret (MPESA_CALLBACK_SECRET).
  2. Optional source-IP allowlist (MPESA_CALLBACK_ALLOWED_IPS).
  3. CheckoutRequestID must match a payment we started.
  4. Amount must equal the order amount.
  5. The result is confirmed with an STK Query call to Daraja before the
     order is marked paid. If that query cannot run, the payment stays
     "unverified" and is re-checked later.
"""
import json
import logging
from datetime import timedelta
from decimal import Decimal

from flask import current_app
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models import Order, Payment, utcnow
from . import fulfilment
from .mpesa import MpesaClient, MpesaError, MpesaNotConfigured

log = logging.getLogger(__name__)

CANCEL_CODES = {"1032"}          # cancelled by user
PENDING_QUERY_CODES = {"500.001.1001"}  # "The transaction is being processed"


class PaymentError(Exception):
    pass


def payments_enabled():
    return MpesaClient.is_configured(current_app.config)


def simulator_enabled():
    cfg = current_app.config
    return bool(cfg.get("ENABLE_PAYMENT_SIMULATOR")) and cfg.get("APP_ENV") != "production"


def _client():
    factory = current_app.extensions.get("mpesa_client_factory")
    if factory:
        return factory()
    return MpesaClient(current_app.config)


def initiate_stk_push(order, payer_phone=None):
    if not order.is_payable:
        raise PaymentError("This order cannot be paid again.")
    phone = payer_phone or order.payer_phone
    payment = Payment(order=order, phone=phone, amount=order.amount)
    db.session.add(payment)
    db.session.flush()
    try:
        resp = _client().stk_push(
            phone=phone,
            amount=order.amount,
            account_reference=order.reference,
            description="Data bundle",
        )
    except MpesaNotConfigured as exc:
        payment.status = Payment.STATUS_ERROR
        payment.result_desc = str(exc)
        db.session.commit()
        raise PaymentError("M-PESA payments are not set up yet. Your order is saved; try again later.") from exc
    except MpesaError as exc:
        payment.status = Payment.STATUS_ERROR
        payment.result_desc = str(exc)[:255]
        db.session.commit()
        log.warning("STK push failed for %s: %s", order.reference, exc)
        raise PaymentError("We could not send the M-PESA prompt. Check the number and try again.") from exc

    payment.merchant_request_id = resp.get("MerchantRequestID")
    payment.checkout_request_id = resp.get("CheckoutRequestID")
    payment.result_desc = resp.get("CustomerMessage") or resp.get("ResponseDescription")
    order.payment_status = Order.PAY_PROCESSING
    db.session.commit()
    return payment


def _metadata(stk):
    items = (stk.get("CallbackMetadata") or {}).get("Item") or []
    return {i.get("Name"): i.get("Value") for i in items if isinstance(i, dict)}


def _mark_paid(payment, receipt=None, simulated=False):
    order = payment.order
    payment.status = Payment.STATUS_SUCCESS
    payment.is_simulated = simulated
    if receipt:
        payment.mpesa_receipt = receipt
    if order.payment_status != Order.PAY_PAID:
        order.payment_status = Order.PAY_PAID
        order.paid_at = utcnow()
        fulfilment.enqueue(order)


def _mark_failed(payment, code, desc):
    order = payment.order
    payment.status = Payment.STATUS_CANCELLED if str(code) in CANCEL_CODES else Payment.STATUS_FAILED
    payment.result_code = str(code)
    payment.result_desc = (desc or "")[:255]
    if order.payment_status in {Order.PAY_PROCESSING, Order.PAY_PENDING}:
        order.payment_status = (
            Order.PAY_CANCELLED if str(code) in CANCEL_CODES else Order.PAY_FAILED
        )


def handle_callback(payload):
    """Process a Daraja STK callback. Returns a short status string for logging."""
    try:
        stk = payload["Body"]["stkCallback"]
        checkout_id = stk["CheckoutRequestID"]
        code = str(stk["ResultCode"])
    except (KeyError, TypeError):
        return "malformed"

    payment = Payment.query.filter_by(checkout_request_id=checkout_id).first()
    if payment is None:
        log.warning("Callback for unknown CheckoutRequestID %s", checkout_id)
        return "unknown"
    if payment.status == Payment.STATUS_SUCCESS:
        receipt = _metadata(stk).get("MpesaReceiptNumber")
        if str(code) == "0" and receipt and not payment.mpesa_receipt:
            payment.mpesa_receipt = str(receipt)
            payment.callback_payload = json.dumps(payload)[:60000]
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
        return "duplicate"

    payment.callback_payload = json.dumps(payload)[:60000]
    payment.result_code = code
    payment.result_desc = (stk.get("ResultDesc") or "")[:255]

    if code != "0":
        _mark_failed(payment, code, stk.get("ResultDesc"))
        db.session.commit()
        return "failed"

    meta = _metadata(stk)
    receipt = meta.get("MpesaReceiptNumber")
    try:
        amount = Decimal(str(meta.get("Amount")))
    except Exception:
        amount = None
    if amount is None or amount != Decimal(payment.order.amount):
        payment.status = Payment.STATUS_FAILED
        payment.result_desc = f"Amount mismatch: got {meta.get('Amount')}, expected {payment.order.amount}"
        payment.order.payment_status = Order.PAY_FAILED
        db.session.commit()
        log.error("Amount mismatch on %s", payment.order.reference)
        return "amount_mismatch"

    if receipt:
        payment.mpesa_receipt = str(receipt)
    payment.status = Payment.STATUS_UNVERIFIED
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        log.error("Duplicate M-PESA receipt %s", receipt)
        return "duplicate_receipt"

    return verify_payment(payment)


def verify_payment(payment):
    """Confirm a payment with Daraja's STK Query API. Idempotent."""
    if payment.status == Payment.STATUS_SUCCESS:
        return "paid"
    if not payment.checkout_request_id:
        return "no_checkout_id"
    try:
        resp = _client().stk_query(payment.checkout_request_id)
    except MpesaError as exc:
        text = str(exc)
        if any(c in text for c in PENDING_QUERY_CODES):
            return "pending"
        log.warning("STK query failed for %s: %s", payment.order.reference, exc)
        return "query_error"

    code = str(resp.get("ResultCode", ""))
    if code == "0":
        _mark_paid(payment, receipt=payment.mpesa_receipt)
        db.session.commit()
        return "paid"
    if code == "":
        return "pending"
    _mark_failed(payment, code, resp.get("ResultDesc"))
    db.session.commit()
    return "failed"


def refresh_order_payment(order, min_age_seconds=20):
    """Used by status polling: re-check a processing payment with Daraja."""
    if order.payment_status != Order.PAY_PROCESSING or not payments_enabled():
        return
    payment = order.latest_payment
    if not payment or payment.status not in {Payment.STATUS_INITIATED, Payment.STATUS_UNVERIFIED}:
        return
    if (utcnow() - payment.updated_at).total_seconds() < min_age_seconds:
        return
    payment.updated_at = utcnow()  # throttle repeated queries
    db.session.commit()
    verify_payment(payment)


def simulate_payment(order, success=True):
    """Development only: fake a payment result. Refused in production."""
    if not simulator_enabled():
        raise PaymentError("The payment simulator is disabled.")
    payment = Payment(order=order, phone=order.payer_phone, amount=order.amount, is_simulated=True,
                      checkout_request_id=f"SIM-{order.reference}-{utcnow().timestamp():.0f}")
    db.session.add(payment)
    if success:
        _mark_paid(payment, receipt=None, simulated=True)
        payment.result_desc = "Simulated payment (development only)"
    else:
        _mark_failed(payment, "1032", "Simulated cancellation (development only)")
    db.session.commit()
    return payment


def expire_stale_orders():
    ttl = current_app.config.get("PENDING_ORDER_TTL_MINUTES", 30)
    cutoff = utcnow() - timedelta(minutes=ttl)
    stale = Order.query.filter(
        Order.payment_status.in_([Order.PAY_PENDING, Order.PAY_FAILED, Order.PAY_CANCELLED]),
        Order.created_at < cutoff,
    ).all()
    for o in stale:
        o.payment_status = Order.PAY_EXPIRED
    db.session.commit()
    return len(stale)
