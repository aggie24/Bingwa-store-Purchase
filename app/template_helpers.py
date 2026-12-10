from datetime import timedelta

from flask import current_app

from .services.phone import display_phone, mask_phone

PAYMENT_BADGES = {
    "pending": ("Awaiting payment", "secondary"),
    "processing": ("Waiting for M-PESA PIN", "info"),
    "paid": ("Paid", "success"),
    "failed": ("Payment failed", "danger"),
    "cancelled": ("Payment cancelled", "warning"),
    "expired": ("Expired", "dark"),
    # payment rows
    "initiated": ("Prompt sent", "info"),
    "unverified": ("Confirming", "info"),
    "success": ("Success", "success"),
    "error": ("Not sent", "danger"),
}
FULFILMENT_BADGES = {
    "not_started": ("Not started", "light"),
    "queued": ("Delivering", "primary"),
    "delivered": ("Delivered", "success"),
    "failed": ("Delivery failed", "danger"),
    "refunded": ("Refunded", "dark"),
}


def register(app):
    @app.template_filter("kes")
    def kes(value):
        try:
            v = float(value)
        except (TypeError, ValueError):
            return value
        return f"KES {v:,.0f}" if v == int(v) else f"KES {v:,.2f}"

    @app.template_filter("phone")
    def phone(value):
        return display_phone(value)

    @app.template_filter("masked")
    def masked(value):
        return mask_phone(value)

    @app.template_filter("eat")
    def eat(value, fmt="%d %b %Y, %H:%M"):
        """Format a naive UTC datetime in East Africa Time."""
        if not value:
            return ""
        return (value + timedelta(hours=3)).strftime(fmt)

    @app.template_global()
    def pay_badge(status):
        return PAYMENT_BADGES.get(status, (status, "secondary"))

    @app.template_global()
    def ful_badge(status):
        return FULFILMENT_BADGES.get(status, (status, "secondary"))

    @app.context_processor
    def inject():
        return {"store_name": current_app.config.get("STORE_NAME", "Bingwa Data Store"),
                "app_env": current_app.config.get("APP_ENV")}
