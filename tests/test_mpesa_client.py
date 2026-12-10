import base64

import pytest

from app.services.mpesa import MpesaClient, MpesaError, MpesaNotConfigured


class Resp:
    def __init__(self, status, data):
        self.status_code, self._data, self.text = status, data, str(data)

    def json(self):
        return self._data


class FakeHttp:
    def __init__(self, post_resp):
        self.post_resp = post_resp
        self.posts = []

    def get(self, url, auth, timeout):
        assert "grant_type=client_credentials" in url
        return Resp(200, {"access_token": "tok", "expires_in": "3599"})

    def post(self, url, json, headers, timeout):
        self.posts.append((url, json, headers))
        return self.post_resp


CFG = {"MPESA_ENV": "sandbox", "MPESA_CONSUMER_KEY": "k", "MPESA_CONSUMER_SECRET": "s",
       "MPESA_SHORTCODE": "174379", "MPESA_PASSKEY": "pk", "PUBLIC_BASE_URL": "https://shop.test",
       "MPESA_CALLBACK_SECRET": "sec"}


def test_stk_push_payload():
    http = FakeHttp(Resp(200, {"ResponseCode": "0", "CheckoutRequestID": "ws_CO_1"}))
    c = MpesaClient(CFG, session=http)
    out = c.stk_push("254712345678", "99.00", "BWABCDEFGH", "Data bundle")
    assert out["CheckoutRequestID"] == "ws_CO_1"
    url, body, headers = http.posts[0]
    assert url == "https://sandbox.safaricom.co.ke/mpesa/stkpush/v1/processrequest"
    assert headers["Authorization"] == "Bearer tok"
    assert body["Amount"] == 99 and body["PartyA"] == body["PhoneNumber"] == "254712345678"
    assert body["PartyB"] == "174379"
    assert body["CallBackURL"] == "https://shop.test/payments/mpesa/callback/sec"
    assert base64.b64decode(body["Password"]).decode() == "174379pk" + body["Timestamp"]


def test_production_url():
    c = MpesaClient({**CFG, "MPESA_ENV": "production"})
    assert c.base_url == "https://api.safaricom.co.ke"


def test_rejected_push_raises():
    http = FakeHttp(Resp(400, {"errorMessage": "Invalid PhoneNumber"}))
    with pytest.raises(MpesaError, match="Invalid PhoneNumber"):
        MpesaClient(CFG, session=http).stk_push("254712345678", 10, "R", "d")


def test_not_configured():
    with pytest.raises(MpesaNotConfigured):
        MpesaClient({}).access_token()
    assert not MpesaClient.is_configured({})
    assert MpesaClient.is_configured(CFG)
