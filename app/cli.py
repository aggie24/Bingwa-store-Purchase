import getpass
import os
from decimal import Decimal

import click

from .extensions import db
from .models import Plan, User

SAMPLE_PLANS = [
    # name, category, data_mb, validity_hours, price
    ("1GB for 1 hour", "hourly", 1024, 1, 19),
    ("1.5GB for 3 hours", "hourly", 1536, 3, 49),
    ("250MB for 24 hours", "daily", 250, 24, 20),
    ("1GB for 24 hours", "daily", 1024, 24, 99),
    ("1.25GB till midnight", "daily", 1280, 24, 55),
    ("350MB for 7 days", "weekly", 350, 168, 47),
    ("2.5GB for 7 days", "weekly", 2560, 168, 300),
    ("6GB for 7 days", "weekly", 6144, 168, 700),
    ("1.2GB for 30 days", "monthly", 1229, 720, 250),
    ("2.5GB for 30 days", "monthly", 2560, 720, 500),
]


def register(app):
    @app.cli.command("init-db")
    def init_db():
        """Create all tables (safe to run repeatedly)."""
        db.create_all()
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
        if Plan.query.count() == 0 and os.environ.get("SEED_SAMPLE_PLANS", "").lower() in {"1", "true", "yes"}:
            for i, (name, cat, mb, hours, price) in enumerate(SAMPLE_PLANS):
                db.session.add(Plan(name=name, category=cat, data_mb=mb, validity_hours=hours,
                                    price=Decimal(price), sort_order=i))
            db.session.commit()
            click.echo("Added sample plans.")

    @app.cli.command("seed-plans")
    @click.option("--force", is_flag=True, help="Add sample plans even if plans exist.")
    def seed_plans(force):
        """Add SAMPLE bundle plans. Edit prices in the admin panel before going live."""
        if Plan.query.count() and not force:
            click.echo("Plans already exist; nothing added. Use --force to add anyway.")
            return
        for i, (name, cat, mb, hours, price) in enumerate(SAMPLE_PLANS):
            db.session.add(Plan(name=name, category=cat, data_mb=mb, validity_hours=hours,
                                price=Decimal(price), sort_order=i))
        db.session.commit()
        click.echo(f"Added {len(SAMPLE_PLANS)} sample plans. Review prices before launch.")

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
