from decimal import Decimal

from sqlalchemy import text

from app.extensions import db
from app.models import Order, Plan, User

from .conftest import login, plan_id


def test_welcome_offers_guest_customer_admin(client):
    r = client.get("/")
    assert r.status_code == 200
    for needle in (b"Continue as guest", b"Sign in", b"Create account", b"Admin sign in", b"intro-word"):
        assert needle in r.data
    assert client.get("/guest").headers["Location"].endswith("/plans")


def test_signed_in_admin_still_sees_welcome(client):
    login(client, "admin@example.com", "admin-password-123")
    r = client.get("/")
    assert r.status_code == 200 and b"intro-word" in r.data
    assert b"Signed in as" in r.data and b"Go to admin dashboard" in r.data
    assert b"Continue as guest" not in r.data
    r = client.post("/account/logout")
    assert r.headers["Location"].endswith("/")
    assert b"Continue as guest" in client.get("/").data


def test_signed_in_customer_still_sees_welcome(client):
    client.post("/account/register", data={"full_name": "C", "email": "c@example.com",
                                           "password": "password123", "confirm": "password123"})
    r = client.get("/")
    assert r.status_code == 200 and b"Go to plans" in r.data and b"Go to admin dashboard" not in r.data


def test_admin_login_refuses_customers(app, client):
    client.post("/account/register", data={"full_name": "C", "email": "c@example.com",
                                           "password": "password123", "confirm": "password123"})
    client.post("/account/logout")
    r = client.post("/admin/login", data={"email": "c@example.com", "password": "password123"})
    assert r.status_code == 200 and b"not an administrator" in r.data
    assert client.get("/admin/").status_code == 302


def test_admin_login_next_only_inside_admin(client):
    r = client.post("/admin/login?next=/account/orders",
                    data={"email": "admin@example.com", "password": "admin-password-123"})
    assert r.headers["Location"].endswith("/admin/")


def _add(name, ptype, qty, price=10):
    p = Plan(name=name, plan_type=ptype, category="daily", quantity=qty, validity_hours=24,
             price=Decimal(price), data_mb=qty if ptype == "data" else 0)
    db.session.add(p); db.session.commit()
    return p


def test_plans_page_has_three_types(client):
    _add("50 minutes", "minutes", 50)
    _add("200 SMS", "sms", 200)
    r = client.get("/plans")
    for needle in (b"Data bundles", b"Minutes", b"SMS", b"50 mins", b"200 SMS", b"1GB"):
        assert needle in r.data
    r = client.get("/plans?type=sms")
    assert b'id="type-sms" role="tabpanel"' in r.data.replace(b'tab-pane fade show active" id', b'X" id') or b"show active\" id=\"type-sms\"" in r.data


def test_checkout_requires_both_numbers(client, fake_mpesa):
    pid = plan_id("1GB for 24 hours")
    r = client.post(f"/buy/{pid}", data={"plan_id": pid, "recipient_phone": "0712345678"})
    assert r.status_code == 200 and b"M-PESA number that will pay" in r.data
    assert Order.query.count() == 0


def test_order_snapshots_type_and_amount(client, fake_mpesa):
    p = _add("200 SMS", "sms", 200, price=10)
    client.post(f"/buy/{p.id}", data={"plan_id": p.id, "recipient_phone": "0712345678",
                                      "payer_phone": "0722000111"})
    o = Order.query.one()
    assert (o.plan_type, o.quantity, o.item_label) == ("sms", 200, "200 SMS")
    assert fake_mpesa.pushes[0]["phone"] == "254722000111"


def test_admin_creates_minutes_plan(admin_client):
    r = admin_client.post("/admin/plans/new", data={
        "name": "50 minutes till midnight", "plan_type": "minutes", "category": "daily", "quantity": 50,
        "validity_hours": 24, "price": "51", "sort_order": 0, "is_active": "y"})
    assert r.status_code == 302
    p = Plan.query.filter_by(name="50 minutes till midnight").one()
    assert p.item_label == "50 mins" and p.data_mb == 0


def test_upgrade_adds_columns_to_old_schema(app):
    from app.migrations import upgrade
    db.drop_all()
    with db.engine.begin() as c:
        c.execute(text("CREATE TABLE plans (id INTEGER PRIMARY KEY, name VARCHAR(120) NOT NULL, "
                       "category VARCHAR(20) NOT NULL, data_mb INTEGER NOT NULL, validity_hours INTEGER NOT NULL, "
                       "price NUMERIC(10,2) NOT NULL, description VARCHAR(255), is_active BOOLEAN NOT NULL, "
                       "sort_order INTEGER NOT NULL, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"))
        c.execute(text("INSERT INTO plans VALUES (1,'1GB','daily',1024,24,99,NULL,1,0,'2026-01-01','2026-01-01')"))
    applied = upgrade()
    assert "plans.plan_type" in applied and "plans.quantity" in applied
    assert upgrade() == []  # idempotent
    db.create_all()
    db.session.expire_all()  # the fixture's own plan 1 is still in the session cache
    p = db.session.get(Plan, 1)
    assert p.plan_type == "data" and p.quantity == 1024 and p.item_label == "1GB"


def test_init_db_seeds_missing_types_only(app, monkeypatch):
    monkeypatch.setenv("SEED_SAMPLE_PLANS", "true")
    before = Plan.query.filter_by(plan_type="data").count()
    app.test_cli_runner().invoke(args=["init-db"])
    assert Plan.query.filter_by(plan_type="data").count() == before  # data already existed
    assert Plan.query.filter_by(plan_type="minutes").count() > 0
    assert Plan.query.filter_by(plan_type="sms").count() > 0


def test_logout_clears_remember_me(client):
    client.post("/account/login", data={"email": "admin@example.com", "password": "admin-password-123",
                                        "remember": "y"})
    assert client.get_cookie("remember_token") is not None
    client.post("/account/logout")
    assert client.get_cookie("remember_token") is None
    assert client.get("/admin/").status_code == 302
