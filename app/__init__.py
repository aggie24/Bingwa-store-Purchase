import logging
import os

from dotenv import load_dotenv
from flask import Flask, render_template
from werkzeug.middleware.proxy_fix import ProxyFix

load_dotenv()

from .config import get_config  # noqa: E402
from .extensions import csrf, db, limiter, login_manager  # noqa: E402


def create_app(config_object=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_object or get_config())

    if app.config.get("APP_ENV") == "production":
        if app.config["SECRET_KEY"] in ("", "dev-insecure-secret", "change-me-to-a-long-random-string"):
            raise RuntimeError("Set a strong SECRET_KEY before running in production.")
        app.config["ENABLE_PAYMENT_SIMULATOR"] = False
        if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
            raise RuntimeError("Set DATABASE_URL to a MySQL database before running in production.")
    if int(os.environ.get("TRUSTED_PROXIES", "0")):
        n = int(os.environ["TRUSTED_PROXIES"])
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=n, x_proto=n, x_host=n)

    logging.basicConfig(level=logging.INFO)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)

    from .models import User

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    from .blueprints import account, admin, payments_api, store
    app.register_blueprint(store.bp)
    app.register_blueprint(account.bp)
    app.register_blueprint(admin.bp)
    app.register_blueprint(payments_api.bp)

    from . import cli, template_helpers
    cli.register(app)
    template_helpers.register(app)

    @app.route("/healthz")
    def healthz():
        from sqlalchemy import text
        db.session.execute(text("SELECT 1"))
        return {"ok": True}

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    for code in (400, 403, 404, 429, 500):
        app.register_error_handler(code, lambda e, c=code: (render_template("errors/error.html", code=c), c))

    return app
