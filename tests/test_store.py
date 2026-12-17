from app.extensions import db
from app.models import Order, Payment

from .conftest import plan_id


def test_home_lists_only_active_plans(client):
    r = client.get("/plans")
    assert r.status_code == 200
    assert b"1GB" in r.data and b"2.5GB" in r.data
    assert b"Hidden plan" not in r.data


def test_hidden_plan_cannot_be_bought(client, app):
    r = client.get(f"/buy/{plan_id('Hidden plan')}")
    assert r.status_code == 302


def test_guest_checkout_creates_order_and_sends_stk(client, fake_mpesa):
    pid = plan_id("1GB for 24 hours")
    r = client.post(f"/buy/{pid}", data={"plan_id": pid, "recipient_phone": "0712345678", "payer_phone": "0712345678"})
    assert r.status_code == 302
    order = Order.query.one()
    assert order.reference.startswith("BW") and len(order.reference) == 10
    assert order.user_id is None
    assert order.recipient_phone == order.payer_phone == "254712345678"
    assert str(order.amount) == "99.00"
    assert order.payment_status == Order.PAY_PROCESSING
    assert order.fulfilment_status == Order.FUL_NOT_STARTED
    assert fake_mpesa.pushes == [{"phone": "254712345678", "amount": order.amount, "ref": order.reference}]
    # the redirect lands on the order page, which the same browser can view
    page = client.get(r.headers["Location"])
    assert page.status_code == 200 and order.reference.encode() in page.data


def test_checkout_pay_from_other_number(client, fake_mpesa):
    pid = plan_id("1GB for 24 hours")
    client.post(f"/buy/{pid}", data={"plan_id": pid, "recipient_phone": "0712345678",
                                     "payer_phone": "0722000111"})
    order = Order.query.one()
    assert order.recipient_phone == "254712345678"
    assert order.payer_phone == "254722000111"
    assert fake_mpesa.pushes[0]["phone"] == "254722000111"


def test_checkout_rejects_non_safaricom(client, fake_mpesa):
    pid = plan_id("1GB for 24 hours")
    r = client.post(f"/buy/{pid}", data={"plan_id": pid, "recipient_phone": "0733123456", "payer_phone": "0712345678"})
    assert r.status_code == 200
    assert b"only sells to Safaricom" in r.data
    assert Order.query.count() == 0
    assert fake_mpesa.pushes == []


def test_stk_failure_keeps_order_and_reports(client, fake_mpesa):
    from app.services.mpesa import MpesaError
    fake_mpesa.push_error = MpesaError("boom")
    pid = plan_id("1GB for 24 hours")
    r = client.post(f"/buy/{pid}", data={"plan_id": pid, "recipient_phone": "0712345678", "payer_phone": "0712345678"}, follow_redirects=True)
    order = Order.query.one()
    assert order.payment_status == Order.PAY_PENDING
    assert order.payments.one().status == Payment.STATUS_ERROR
    assert b"could not send the M-PESA prompt" in r.data


def _place(client):
    pid = plan_id("1GB for 24 hours")
    client.post(f"/buy/{pid}", data={"plan_id": pid, "recipient_phone": "0712345678", "payer_phone": "0712345678"})
    return Order.query.order_by(Order.id.desc()).first()


def test_order_page_private_to_other_browsers(app, client):
    order = _place(client)
    other = app.test_client()
    assert other.get(f"/order/{order.reference}").status_code == 404
    assert other.get(f"/order/{order.reference}?t=wrong").status_code == 404
    assert other.get(f"/order/{order.reference}?t={order.tracking_token}").status_code == 200
    # after a valid token visit, that browser remembers it
    assert other.get(f"/order/{order.reference}").status_code == 200


def test_track_requires_matching_phone(app, client):
    order = _place(client)
    other = app.test_client()
    r = other.post("/track", data={"reference": order.reference, "phone": "0799999999"})
    assert r.status_code == 200 and b"could not find" in r.data
    r = other.post("/track", data={"reference": order.reference.lower(), "phone": "0712345678"})
    assert r.status_code == 302
    assert other.get(r.headers["Location"]).status_code == 200


def test_status_json(client):
    order = _place(client)
    r = client.get(f"/order/{order.reference}/status.json")
    assert r.get_json() == {"reference": order.reference, "payment_status": "processing",
                            "fulfilment_status": "not_started"}


def test_retry_payment_sends_new_prompt(client, fake_mpesa):
    order = _place(client)
    order.payment_status = Order.PAY_CANCELLED
    db.session.commit()
    r = client.post(f"/order/{order.reference}/pay")
    assert r.status_code == 302
    assert len(fake_mpesa.pushes) == 2
    assert order.payments.count() == 2


def test_cannot_pay_twice_once_paid(client, fake_mpesa):
    order = _place(client)
    order.payment_status = Order.PAY_PAID
    db.session.commit()
    client.post(f"/order/{order.reference}/pay")
    assert len(fake_mpesa.pushes) == 1


def test_simulator_hidden_unless_enabled(client):
    order = _place(client)
    order.payment_status = Order.PAY_PENDING
    db.session.commit()
    assert client.post(f"/order/{order.reference}/simulate/success").status_code == 404
    assert db.session.get(Order, order.id).payment_status == Order.PAY_PENDING


def test_simulator_works_in_development_only(app, client):
    order = _place(client)
    order.payment_status = Order.PAY_PENDING
    db.session.commit()
    app.config["ENABLE_PAYMENT_SIMULATOR"] = True
    app.config["APP_ENV"] = "development"
    assert client.post(f"/order/{order.reference}/simulate/success").status_code == 302
    db.session.refresh(order)
    assert order.payment_status == Order.PAY_PAID
    assert order.fulfilment_status == Order.FUL_QUEUED
    assert order.latest_payment.is_simulated

    order2 = _place(client)
    order2.payment_status = Order.PAY_PENDING
    db.session.commit()
    app.config["APP_ENV"] = "production"
    assert client.post(f"/order/{order2.reference}/simulate/success").status_code == 404


def test_payments_disabled_without_credentials(app, client, fake_mpesa):
    app.config["MPESA_CONSUMER_KEY"] = ""
    r = client.get("/plans")
    assert b"not switched on yet" in r.data
    pid = plan_id("1GB for 24 hours")
    client.post(f"/buy/{pid}", data={"plan_id": pid, "recipient_phone": "0712345678", "payer_phone": "0712345678"})
    assert Order.query.one().payment_status == Order.PAY_PENDING
    assert fake_mpesa.pushes == []
