from app.extensions import db
from app.models import AuditLog, Order, Plan, User

from .conftest import callback_payload, login, plan_id

CB = "/payments/mpesa/callback/cb-secret"


def _register(client, email="jane@example.com"):
    return client.post("/account/register", data={
        "full_name": "Jane", "email": email, "phone": "0712345678",
        "password": "password123", "confirm": "password123"})


def test_register_claims_guest_orders_and_shows_history(client):
    pid = plan_id("1GB for 24 hours")
    client.post(f"/buy/{pid}", data={"plan_id": pid, "recipient_phone": "0712345678", "payer_phone": "0712345678"})
    order = Order.query.one()
    assert _register(client).status_code == 302
    user = User.query.filter_by(email="jane@example.com").one()
    assert user.phone == "254712345678" and user.role == "customer"
    db.session.refresh(order)
    assert order.user_id == user.id
    r = client.get("/account/orders")
    assert order.reference.encode() in r.data


def test_duplicate_email_rejected(client):
    _register(client)
    client.post("/account/logout")
    r = _register(client)
    assert b"already exists" in r.data


def test_login_logout_and_bad_password(client):
    _register(client)
    client.post("/account/logout")
    r = login(client, "jane@example.com", "wrong")
    assert b"incorrect" in r.data
    r = login(client, "JANE@example.com", "password123")
    assert r.status_code == 302 and r.headers["Location"].endswith("/plans")


def test_open_redirect_blocked(client):
    _register(client)
    client.post("/account/logout")
    r = client.post("/account/login?next=https://evil.example/", data={"email": "jane@example.com",
                                                                        "password": "password123"})
    assert "evil" not in r.headers["Location"]


def test_logged_in_order_is_linked(client):
    _register(client)
    pid = plan_id("1GB for 24 hours")
    client.post(f"/buy/{pid}", data={"plan_id": pid, "recipient_phone": "0712345678", "payer_phone": "0712345678"})
    assert Order.query.one().user.email == "jane@example.com"


def test_admin_pages_need_admin(app, client):
    r = client.get("/admin/")
    assert r.status_code == 302 and "/admin/login" in r.headers["Location"]
    _register(client)
    for url in ["/admin/", "/admin/plans", "/admin/orders", "/admin/transactions", "/admin/customers",
                "/admin/activity", "/admin/plans/new"]:
        assert client.get(url).status_code == 403, url


def test_admin_pages_render(admin_client):
    for url in ["/admin/", "/admin/plans", "/admin/orders", "/admin/transactions", "/admin/customers",
                "/admin/activity", "/admin/plans/new", "/admin/orders?payment=paid&q=0712345678"]:
        assert admin_client.get(url).status_code == 200, url


def test_admin_login_redirects_to_dashboard(client):
    r = client.post("/admin/login", data={"email": "admin@example.com", "password": "admin-password-123"})
    assert r.headers["Location"].endswith("/admin/")


def test_plan_crud(admin_client):
    r = admin_client.post("/admin/plans/new", data={
        "name": "5GB for 30 days", "plan_type": "data", "category": "monthly", "quantity": 5120,
        "validity_hours": 720, "price": "800", "description": "", "sort_order": 3, "is_active": "y"})
    assert r.status_code == 302
    plan = Plan.query.filter_by(name="5GB for 30 days").one()
    assert plan.data_label == "5GB" and plan.validity_label == "1 month"

    r = admin_client.post(f"/admin/plans/{plan.id}/edit", data={
        "name": "5GB for 30 days", "plan_type": "data", "category": "monthly", "quantity": 5120,
        "validity_hours": 720, "price": "750", "sort_order": 3, "is_active": "y"})
    assert r.status_code == 302
    assert str(db.session.get(Plan, plan.id).price) == "750.00"

    admin_client.post(f"/admin/plans/{plan.id}/toggle")
    assert db.session.get(Plan, plan.id).is_active is False

    admin_client.post(f"/admin/plans/{plan.id}/delete")
    assert db.session.get(Plan, plan.id) is None
    assert AuditLog.query.filter_by(action="plan.delete").count() == 1


def test_plan_price_must_be_whole_shillings(admin_client):
    r = admin_client.post("/admin/plans/new", data={
        "name": "X", "plan_type": "data", "category": "daily", "quantity": 10, "validity_hours": 1,
        "price": "10.50", "sort_order": 0})
    assert r.status_code == 200
    assert Plan.query.filter_by(name="X").count() == 0


def test_delete_plan_with_orders_hides_it(app, client, admin_client):
    pid = plan_id("1GB for 24 hours")
    other = app.test_client()
    other.post(f"/buy/{pid}", data={"plan_id": pid, "recipient_phone": "0712345678", "payer_phone": "0712345678"})
    admin_client.post(f"/admin/plans/{pid}/delete")
    plan = db.session.get(Plan, pid)
    assert plan is not None and plan.is_active is False


def test_price_change_does_not_alter_existing_orders(app, admin_client):
    pid = plan_id("1GB for 24 hours")
    guest = app.test_client()
    guest.post(f"/buy/{pid}", data={"plan_id": pid, "recipient_phone": "0712345678", "payer_phone": "0712345678"})
    admin_client.post(f"/admin/plans/{pid}/edit", data={
        "name": "1GB for 24 hours", "plan_type": "data", "category": "daily", "quantity": 1024,
        "validity_hours": 24, "price": "120", "sort_order": 1, "is_active": "y"})
    assert str(Order.query.one().amount) == "99.00"


def test_fulfilment_flow(app, admin_client):
    pid = plan_id("1GB for 24 hours")
    guest = app.test_client()
    guest.post(f"/buy/{pid}", data={"plan_id": pid, "recipient_phone": "0712345678", "payer_phone": "0712345678"})
    order = Order.query.one()

    # unpaid order cannot be marked delivered
    r = admin_client.post(f"/admin/orders/{order.reference}", data={"status": "delivered", "note": ""},
                          follow_redirects=True)
    assert b"has not been paid" in r.data
    db.session.refresh(order)
    assert order.fulfilment_status == Order.FUL_NOT_STARTED

    guest.post(CB, json=callback_payload(order.latest_payment.checkout_request_id))
    db.session.refresh(order)
    assert order.fulfilment_status == Order.FUL_QUEUED

    r = admin_client.post(f"/admin/orders/{order.reference}", data={"status": "delivered", "note": "Sent 14:05"})
    assert r.status_code == 302
    db.session.refresh(order)
    assert order.fulfilment_status == Order.FUL_DELIVERED and order.fulfilled_at
    # customer sees it
    page = guest.get(f"/order/{order.reference}")
    assert b"Delivered" in page.data and b"Sent 14:05" in page.data
    # delivered is final
    r = admin_client.post(f"/admin/orders/{order.reference}", data={"status": "failed", "note": ""},
                          follow_redirects=True)
    assert b"Cannot change delivery status" in r.data

    dash = admin_client.get("/admin/")
    assert b"KES 99" in dash.data


def test_admin_can_view_any_order_page(app, admin_client):
    pid = plan_id("1GB for 24 hours")
    app.test_client().post(f"/buy/{pid}", data={"plan_id": pid, "recipient_phone": "0712345678", "payer_phone": "0712345678"})
    order = Order.query.one()
    assert admin_client.get(f"/order/{order.reference}").status_code == 200
    assert admin_client.get(f"/admin/orders/{order.reference}").status_code == 200


def test_csrf_enforced_outside_tests(app, client):
    app.config["WTF_CSRF_ENABLED"] = True
    pid = plan_id("1GB for 24 hours")
    r = client.post(f"/buy/{pid}", data={"plan_id": pid, "recipient_phone": "0712345678", "payer_phone": "0712345678"})
    assert r.status_code == 400
    assert Order.query.count() == 0


def test_cli_admin_with_any_email_can_log_in(app, client):
    u = User(full_name="Ops", email="ops@shop.test", role=User.ROLE_ADMIN)
    u.set_password("ops-password-123")
    db.session.add(u); db.session.commit()
    r = login(client, "ops@shop.test", "ops-password-123")
    assert r.status_code == 302 and r.headers["Location"].endswith("/admin/")


def test_init_db_bootstraps_admin_from_env(app, monkeypatch):
    db.session.delete(User.query.filter_by(email="admin@example.com").one()); db.session.commit()
    monkeypatch.setenv("ADMIN_EMAIL", "Boss@Shop.co.ke")
    monkeypatch.setenv("ADMIN_PASSWORD", "long-enough-pass")
    runner = app.test_cli_runner()
    assert "Created admin" in runner.invoke(args=["init-db"]).output
    assert User.query.filter_by(email="boss@shop.co.ke").one().is_admin
    # second run does nothing and never resets the password
    monkeypatch.setenv("ADMIN_PASSWORD", "another-password-x")
    assert "Created admin" not in runner.invoke(args=["init-db"]).output
    assert User.query.filter_by(email="boss@shop.co.ke").one().check_password("long-enough-pass")
