import getpass
import os
from decimal import Decimal

import click

from .extensions import db
from .models import Plan, User

SAMPLE_PLANS = [
    # name, type, validity group, quantity (MB / minutes / SMS), validity_hours, price (KES)
    # SAMPLE prices only: set real ones in the admin panel before launch.
    ("1GB for 1 hour", "data", "hourly", 1024, 1, 19),
    ("1.5GB for 3 hours", "data", "hourly", 1536, 3, 49),
    ("250MB for 24 hours", "data", "daily", 250, 24, 20),
    ("1GB for 24 hours", "data", "daily", 1024, 24, 99),
    ("1.25GB till midnight", "data", "daily", 1280, 24, 55),
    ("350MB for 7 days", "data", "weekly", 350, 168, 47),
    ("2.5GB for 7 days", "data", "weekly", 2560, 168, 300),
    ("6GB for 7 days", "data", "weekly", 6144, 168, 700),
    ("1.2GB for 30 days", "data", "monthly", 1229, 720, 250),
    ("2.5GB for 30 days", "data", "monthly", 2560, 720, 500),
    ("45 minutes for 3 hours", "minutes", "hourly", 45, 3, 22),
    ("50 minutes till midnight", "minutes", "daily", 50, 24, 51),
    ("100 minutes for 2 days", "minutes", "daily", 100, 48, 100),
    ("300 minutes for 7 days", "minutes", "weekly", 300, 168, 250),
    ("20 SMS for 24 hours", "sms", "daily", 20, 24, 5),
    ("200 SMS for 24 hours", "sms", "daily", 200, 24, 10),
    ("1,000 SMS for 7 days", "sms", "weekly", 1000, 168, 30),
    ("1,500 SMS for 30 days", "sms", "monthly", 1500, 720, 100),
]


def add_sample_plans(only_missing_types=True):
    """Add sample plans for every type that has none yet. Returns how many were added."""
    have = {t for (t,) in db.session.query(Plan.plan_type).distinct()} if only_missing_types else set()
    added = 0
    for i, (name, ptype, cat, qty, hours, price) in enumerate(SAMPLE_PLANS):
        if ptype in have:
            continue
        db.session.add(Plan(name=name, plan_type=ptype, category=cat, quantity=qty,
                            data_mb=qty if ptype == "data" else 0, validity_hours=hours,
                            price=Decimal(price), sort_order=i))
        added += 1
    db.session.commit()
    return added


def register(app):
    @app.cli.command("init-db")
    def init_db():
        """Create all tables (safe to run repeatedly)."""
        from .migrations import upgrade
        db.create_all()
        applied = upgrade()
        if applied:
            click.echo("Upgraded columns: " + ", ".join(applied))
        click.echo("Database tables are ready.")
        # First deploy on a host without a shell: create the admin from env vars once.
        email = (os.environ.get("ADMIN_EMAIL") or "").strip().lower()
        password = os.environ.get("ADMIN_PASSWORD") or ""
        if email and not User.query.filter_by(role=User.ROLE_ADMIN).first():
            if len(password) < 12:
                click.echo("ADMIN_EMAIL is set but ADMIN_PASSWORD is shorter than 12 characters; no admin created.")
            else:
                user = User.query.filter_by(email=email).first() or User(full_name="Administrator", email=email)
                user.role = User.ROLE_ADMIN
                user.set_password(password)
                db.session.add(user)
                db.session.commit()
                click.echo(f"Created admin {email}.")
        if os.environ.get("SEED_SAMPLE_PLANS", "").lower() in {"1", "true", "yes"}:
            added = add_sample_plans(only_missing_types=True)
            if added:
                click.echo(f"Added {added} sample plans.")

    @app.cli.command("seed-plans")
    @click.option("--force", is_flag=True, help="Add all sample plans even if that type already has plans.")
    def seed_plans(force):
        """Add SAMPLE bundle plans. Edit prices in the admin panel before going live."""
        added = add_sample_plans(only_missing_types=not force)
        click.echo(f"Added {added} sample plans. Review prices before launch.")

    @app.cli.command("create-admin")
    @click.option("--email", default=lambda: os.environ.get("ADMIN_EMAIL", ""))
    @click.option("--name", default="Administrator")
    def create_admin(email, name):
        """Create an administrator (or promote an existing user)."""
        email = (email or click.prompt("Admin email")).strip().lower()
        password = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Password (min 12 chars): ")
        if len(password) < 12:
            raise click.ClickException("Admin passwords must be at least 12 characters.")
        user = User.query.filter_by(email=email).first()
        if user:
            user.role = User.ROLE_ADMIN
        else:
            user = User(full_name=name, email=email, role=User.ROLE_ADMIN)
            db.session.add(user)
        user.set_password(password)
        db.session.commit()
        click.echo(f"Admin ready: {email}")

    @app.cli.command("expire-orders")
    def expire_orders():
        """Mark unpaid orders older than the TTL as expired (run from cron)."""
        from .services.payments import expire_stale_orders
        click.echo(f"Expired {expire_stale_orders()} orders.")

    @app.cli.command("verify-pending")
    def verify_pending():
        """Re-check unverified / processing payments with Daraja (run from cron)."""
        from .models import Payment
        from .services.payments import payments_enabled, verify_payment
        if not payments_enabled():
            raise click.ClickException("M-PESA is not configured.")
        rows = Payment.query.filter(Payment.status.in_(
            [Payment.STATUS_UNVERIFIED, Payment.STATUS_INITIATED]),
            Payment.checkout_request_id.isnot(None)).all()
        for p in rows:
            click.echo(f"{p.order.reference}: {verify_payment(p)}")
