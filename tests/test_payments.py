from app.extensions import db
from app.models import Order, Payment
from app.services.mpesa import MpesaError

from .conftest import callback_payload, plan_id

CB = "/payments/mpesa/callback/cb-secret"


def _place(client):
    pid = plan_id("1GB for 24 hours")
    client.post(f"/buy/{pid}", data={"plan_id": pid, "recipient_phone": "0712345678", "payer_phone": "0712345678"})
    order = Order.query.order_by(Order.id.desc()).first()
    return order, order.latest_payment


def test_wrong_secret_is_404(client):
    order, pay = _place(client)
    r = client.post("/payments/mpesa/callback/nope", json=callback_payload(pay.checkout_request_id))
    assert r.status_code == 404
    assert db.session.get(Order, order.id).payment_status == Order.PAY_PROCESSING


def test_callback_does_not_need_csrf(app, client):
    order, pay = _place(client)
    app.config["WTF_CSRF_ENABLED"] = True
    r = client.post(CB, json=callback_payload(pay.checkout_request_id))
    assert r.status_code == 200


def test_success_callback_is_confirmed_with_query(client, fake_mpesa):
    order, pay = _place(client)
    r = client.post(CB, json=callback_payload(pay.checkout_request_id))
    assert r.get_json()["ResultCode"] == 0
    db.session.refresh(order); db.session.refresh(pay)
    assert fake_mpesa.queries == [pay.checkout_request_id]
    assert pay.status == Payment.STATUS_SUCCESS
    assert pay.mpesa_receipt == "QAB1CD2EF3"
    assert order.payment_status == Order.PAY_PAID and order.paid_at
    assert order.fulfilment_status == Order.FUL_QUEUED  # paid != delivered


def test_success_callback_not_trusted_when_query_says_otherwise(client, fake_mpesa):
    fake_mpesa.query_result = {"ResultCode": "1032", "ResultDesc": "Request cancelled by user"}
    order, pay = _place(client)
    client.post(CB, json=callback_payload(pay.checkout_request_id))
    db.session.refresh(order)
    assert order.payment_status == Order.PAY_CANCELLED
    assert order.fulfilment_status == Order.FUL_NOT_STARTED


def test_query_outage_leaves_payment_unverified_then_recovers(client, admin_client, fake_mpesa):
    fake_mpesa.query_error = MpesaError("network down")
    order, pay = _place(client)
    client.post(CB, json=callback_payload(pay.checkout_request_id))
    db.session.refresh(order); db.session.refresh(pay)
    assert pay.status == Payment.STATUS_UNVERIFIED
    assert order.payment_status == Order.PAY_PROCESSING
    fake_mpesa.query_error = None
    r = admin_client.post(f"/admin/payments/{pay.id}/verify")
    assert r.status_code == 302
    db.session.refresh(order)
    assert order.payment_status == Order.PAY_PAID


def test_amount_mismatch_rejected(client, fake_mpesa):
    order, pay = _place(client)
    client.post(CB, json=callback_payload(pay.checkout_request_id, amount=1))
    db.session.refresh(order); db.session.refresh(pay)
    assert order.payment_status == Order.PAY_FAILED
    assert "mismatch" in pay.result_desc
    assert fake_mpesa.queries == []


def test_cancelled_callback(client):
    order, pay = _place(client)
    client.post(CB, json=callback_payload(pay.checkout_request_id, code=1032))
    db.session.refresh(order)
    assert order.payment_status == Order.PAY_CANCELLED
    assert order.is_payable


def test_unknown_and_malformed_callbacks_are_acknowledged(client):
    assert client.post(CB, json=callback_payload("ws_CO_unknown")).status_code == 200
    assert client.post(CB, json={"foo": 1}).status_code == 200
    assert client.post(CB, data="not json", content_type="text/plain").status_code == 400


def test_duplicate_callback_is_idempotent(client, fake_mpesa):
    order, pay = _place(client)
    client.post(CB, json=callback_payload(pay.checkout_request_id))
    client.post(CB, json=callback_payload(pay.checkout_request_id))
    assert len(fake_mpesa.queries) == 1
    db.session.refresh(order)
    assert order.payment_status == Order.PAY_PAID


def test_receipt_cannot_be_reused_for_another_order(client):
    o1, p1 = _place(client)
    client.post(CB, json=callback_payload(p1.checkout_request_id, receipt="SAME123"))
    o2, p2 = _place(client)
    client.post(CB, json=callback_payload(p2.checkout_request_id, receipt="SAME123"))
    db.session.refresh(o2)
    assert o2.payment_status == Order.PAY_PROCESSING


def test_ip_allowlist(app, client):
    order, pay = _place(client)
    app.config["MPESA_CALLBACK_ALLOWED_IPS"] = ["196.201.214.200"]
    r = client.post(CB, json=callback_payload(pay.checkout_request_id))
    assert r.status_code == 403
    r = client.post(CB, json=callback_payload(pay.checkout_request_id),
                    environ_base={"REMOTE_ADDR": "196.201.214.200"})
    assert r.status_code == 200


def test_status_polling_queries_daraja_when_callback_missing(client, fake_mpesa):
    from datetime import timedelta
    order, pay = _place(client)
    pay.updated_at = pay.updated_at - timedelta(minutes=2)
    db.session.commit()
    r = client.get(f"/order/{order.reference}/status.json")
    assert r.get_json()["payment_status"] == "paid"


def test_status_polling_pending_query(client, fake_mpesa):
    from datetime import timedelta
    fake_mpesa.query_error = MpesaError("M-PESA rejected the request (500): 500.001.1001 The transaction is being processed")
    order, pay = _place(client)
    pay.updated_at = pay.updated_at - timedelta(minutes=2)
    db.session.commit()
    assert client.get(f"/order/{order.reference}/status.json").get_json()["payment_status"] == "processing"


def test_expire_stale_orders(app, client):
    from datetime import timedelta
    from app.services.payments import expire_stale_orders
    order, pay = _place(client)
    order.payment_status = Order.PAY_PENDING
    order.created_at = order.created_at - timedelta(hours=2)
    db.session.commit()
    assert expire_stale_orders() == 1
    assert db.session.get(Order, order.id).payment_status == Order.PAY_EXPIRED
