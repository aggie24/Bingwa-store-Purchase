"""Thin client for Safaricom Daraja: OAuth, STK Push and STK Query."""
import base64
import logging
import time
from datetime import datetime
from decimal import Decimal

import requests

log = logging.getLogger(__name__)

BASE_URLS = {
    "sandbox": "https://sandbox.safaricom.co.ke",
    "production": "https://api.safaricom.co.ke",
}


class MpesaError(Exception):
    pass


class MpesaNotConfigured(MpesaError):
    pass


class MpesaClient:
    def __init__(self, config, session=None):
        self.env = config.get("MPESA_ENV", "sandbox")
        self.base_url = BASE_URLS.get(self.env, BASE_URLS["sandbox"])
        self.consumer_key = config.get("MPESA_CONSUMER_KEY")
        self.consumer_secret = config.get("MPESA_CONSUMER_SECRET")
        self.shortcode = config.get("MPESA_SHORTCODE")
        self.passkey = config.get("MPESA_PASSKEY")
        self.transaction_type = config.get("MPESA_TRANSACTION_TYPE", "CustomerPayBillOnline")
        self.party_b = config.get("MPESA_PARTY_B") or self.shortcode
        self.public_base_url = config.get("PUBLIC_BASE_URL", "")
        self.callback_secret = config.get("MPESA_CALLBACK_SECRET", "")
        self.timeout = config.get("MPESA_TIMEOUT_SECONDS", 30)
        self.http = session or requests.Session()
        self._token = None
        self._token_expiry = 0

    @staticmethod
    def is_configured(config):
        required = [
            "MPESA_CONSUMER_KEY",
            "MPESA_CONSUMER_SECRET",
            "MPESA_SHORTCODE",
            "MPESA_PASSKEY",
            "PUBLIC_BASE_URL",
            "MPESA_CALLBACK_SECRET",
        ]
        return all(config.get(k) for k in required)

    @property
    def callback_url(self):
        return f"{self.public_base_url}/payments/mpesa/callback/{self.callback_secret}"

    def _ensure_configured(self):
        if not all([self.consumer_key, self.consumer_secret, self.shortcode, self.passkey,
                    self.public_base_url, self.callback_secret]):
            raise MpesaNotConfigured("M-PESA credentials are not configured.")

    def access_token(self):
        self._ensure_configured()
        if self._token and time.time() < self._token_expiry:
            return self._token
        try:
            resp = self.http.get(
                f"{self.base_url}/oauth/v1/generate?grant_type=client_credentials",
                auth=(self.consumer_key, self.consumer_secret),
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise MpesaError(f"Could not reach M-PESA: {exc}") from exc
        if resp.status_code != 200:
            raise MpesaError(f"M-PESA auth failed ({resp.status_code}).")
        data = resp.json()
        self._token = data["access_token"]
        self._token_expiry = time.time() + int(data.get("expires_in", 3599)) - 60
        return self._token

    def _password(self, timestamp):
        raw = f"{self.shortcode}{self.passkey}{timestamp}".encode()
        return base64.b64encode(raw).decode()

    @staticmethod
    def _timestamp():
        return datetime.now().strftime("%Y%m%d%H%M%S")

    def _post(self, path, payload):
        token = self.access_token()
        try:
            resp = self.http.post(
                f"{self.base_url}{path}",
                json=payload,
                headers={"Authorization": f"Bearer {token}"},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise MpesaError(f"Could not reach M-PESA: {exc}") from exc
        try:
            data = resp.json()
        except ValueError:
            data = {}
        if resp.status_code != 200:
            msg = data.get("errorMessage") or data.get("ResponseDescription") or resp.text[:200]
            raise MpesaError(f"M-PESA rejected the request ({resp.status_code}): {msg}")
        return data

    def stk_push(self, phone, amount, account_reference, description):
        timestamp = self._timestamp()
        amount_int = int(Decimal(amount).to_integral_value())
        payload = {
            "BusinessShortCode": self.shortcode,
            "Password": self._password(timestamp),
            "Timestamp": timestamp,
            "TransactionType": self.transaction_type,
            "Amount": amount_int,
            "PartyA": phone,
            "PartyB": self.party_b,
            "PhoneNumber": phone,
            "CallBackURL": self.callback_url,
            "AccountReference": account_reference[:12],
            "TransactionDesc": description[:13],
        }
        data = self._post("/mpesa/stkpush/v1/processrequest", payload)
        if str(data.get("ResponseCode")) != "0":
            raise MpesaError(data.get("ResponseDescription") or "STK push was not accepted.")
        return data

    def stk_query(self, checkout_request_id):
        timestamp = self._timestamp()
        payload = {
            "BusinessShortCode": self.shortcode,
            "Password": self._password(timestamp),
            "Timestamp": timestamp,
            "CheckoutRequestID": checkout_request_id,
        }
        return self._post("/mpesa/stkpushquery/v1/query", payload)
