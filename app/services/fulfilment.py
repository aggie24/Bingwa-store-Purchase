"""Data bundle fulfilment, kept separate from payment.

A paid order enters the fulfilment queue. Delivery is done by a provider.
The only provider shipped is ManualProvider: an administrator sends the
bundle (for example through the Bingwa Sokoni reseller channel) and then
marks the order delivered or failed in the admin panel.

To automate later, write a provider with a ``deliver(order)`` method that
returns (delivered: bool, note: str) and select it with FULFILMENT_PROVIDER.
Never mark an order delivered without confirmation from the provider.
"""
from ..extensions import db
from ..models import Order, utcnow
from .audit import audit


class ManualProvider:
    name = "manual"
    automatic = False

    def deliver(self, order):  # pragma: no cover - manual provider never auto-delivers
        return False, "Awaiting manual delivery by an administrator."


PROVIDERS = {"manual": ManualProvider}


def get_provider(app_config):
    return PROVIDERS.get(app_config.get("FULFILMENT_PROVIDER", "manual"), ManualProvider)()


def enqueue(order):
    if order.payment_status != Order.PAY_PAID:
        raise ValueError("Only paid orders can be queued for delivery.")
    if order.fulfilment_status == Order.FUL_NOT_STARTED:
        order.fulfilment_status = Order.FUL_QUEUED
        order.fulfilment_note = "Payment confirmed. Waiting for delivery."


ALLOWED_TRANSITIONS = {
    Order.FUL_QUEUED: {Order.FUL_DELIVERED, Order.FUL_FAILED},
    Order.FUL_FAILED: {Order.FUL_QUEUED, Order.FUL_DELIVERED, Order.FUL_REFUNDED},
    Order.FUL_DELIVERED: set(),
    Order.FUL_REFUNDED: set(),
    Order.FUL_NOT_STARTED: set(),
}


def set_fulfilment_status(order, new_status, note, actor):
    if order.payment_status != Order.PAY_PAID:
        raise ValueError("This order has not been paid, so it cannot be delivered.")
    allowed = ALLOWED_TRANSITIONS.get(order.fulfilment_status, set())
    if new_status not in allowed:
        raise ValueError(
            f"Cannot change delivery status from '{order.fulfilment_status}' to '{new_status}'."
        )
    old = order.fulfilment_status
    order.fulfilment_status = new_status
    order.fulfilment_note = (note or "").strip()[:255] or None
    if new_status == Order.FUL_DELIVERED:
        order.fulfilled_at = utcnow()
    audit("order.fulfilment", order.reference, f"{old} -> {new_status}: {note or ''}", actor=actor)
    db.session.commit()
