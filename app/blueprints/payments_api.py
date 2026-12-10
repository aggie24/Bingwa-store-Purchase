import hmac
import logging

from flask import Blueprint, abort, current_app, jsonify, request

from ..extensions import csrf, limiter
from ..services import payments

bp = Blueprint("payments_api", __name__, url_prefix="/payments")
log = logging.getLogger(__name__)


def _client_ip():
    # Behind a reverse proxy, configure ProxyFix so remote_addr is the real client.
    return request.remote_addr or ""


@bp.route("/mpesa/callback/<secret>", methods=["POST"])
@csrf.exempt
@limiter.limit("120/minute")
def mpesa_callback(secret):
    expected = current_app.config.get("MPESA_CALLBACK_SECRET") or ""
    if not expected or not hmac.compare_digest(secret, expected):
        abort(404)
    allowed = current_app.config.get("MPESA_CALLBACK_ALLOWED_IPS") or []
    if allowed and _client_ip() not in allowed:
        log.warning("Rejected M-PESA callback from %s", _client_ip())
        abort(403)
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify(ResultCode=1, ResultDesc="Invalid JSON"), 400
    result = payments.handle_callback(payload)
    log.info("M-PESA callback processed: %s", result)
    # Always acknowledge so Safaricom does not keep retrying.
    return jsonify(ResultCode=0, ResultDesc="Accepted")
