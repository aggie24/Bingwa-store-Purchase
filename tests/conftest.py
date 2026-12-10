import itertools
from decimal import Decimal

import pytest

from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Plan, User


class FakeMpesa:
    """Stands in for the Daraja API in tests. Records calls; never touches the network."""

    def __init__(self):
        self.pushes = []
        self.queries = []
        self.query_result = {"ResultCode": "0", "ResultDesc": "The service request is processed successfully."}
        self.push_error = None
        self.query_error = None
        self._ids = itertools.count(1)

    def stk_push(self, phone, amount, account_reference, description):
        if self.push_error:
            raise self.push_error
        n = next(self._ids)
        self.pushes.append(dict(phone=phone, amount=amount, ref=account_reference))
        return {"MerchantRequestID": f"M-{n}", "CheckoutRequestID": f"ws_CO_{n}",
                "ResponseCode": "0", "CustomerMessage": "Success. Request accepted for processing"}

    def stk_query(self, checkout_request_id):
        self.queries.append(checkout_request_id)
        if self.query_error:
            raise self.query_error
        return dict(self.query_result)


@pytest.fixture
def fake_mpesa():
    return FakeMpesa()


@pytest.fixture
def app(fake_mpesa):
    app = create_app(TestConfig)
    app.extensions["mpesa_client_factory"] = lambda: fake_mpesa
    with app.app_context():
        db.drop_all()
        db.create_all()
        db.session.add_all([
            Plan(name="1GB for 24 hours", category="daily", data_mb=1024, validity_hours=24,
                 price=Decimal("99"), sort_order=1),
            Plan(name="2.5GB for 7 days", category="weekly", data_mb=2560, validity_hours=168,
                 price=Decimal("300"), sort_order=2),
            Plan(name="Hidden plan", category="daily", data_mb=100, validity_hours=1,
                 price=Decimal("5"), is_active=False),
        ])
        admin = User(full_name="Admin", email="admin@example.com", role=User.ROLE_ADMIN)
        admin.set_password("admin-password-123")
        db.session.add(admin)
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, email, password):
    return client.post("/account/login", data={"email": email, "password": password})


@pytest.fixture
def admin_client(client):
    login(client, "admin@example.com", "admin-password-123")
    return client


def plan_id(name):
    return Plan.query.filter_by(name=name).one().id


def callback_payload(checkout_id, code=0, amount=99, receipt="QAB1CD2EF3", phone=254712345678):
    stk = {"MerchantRequestID": "M-1", "CheckoutRequestID": checkout_id, "ResultCode": code,
           "ResultDesc": "The service request is processed successfully." if code == 0 else "Request cancelled by user"}
    if code == 0:
        stk["CallbackMetadata"] = {"Item": [
            {"Name": "Amount", "Value": amount},
            {"Name": "MpesaReceiptNumber", "Value": receipt},
            {"Name": "TransactionDate", "Value": 20261210120000},
            {"Name": "PhoneNumber", "Value": phone},
        ]}
    return {"Body": {"stkCallback": stk}}
