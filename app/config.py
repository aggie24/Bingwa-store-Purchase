import os


def _bool(name, default=False):
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _database_url(name, default):
    url = os.environ.get(name) or default
    # Railway / most hosts hand out mysql://...; SQLAlchemy needs the driver named.
    if url.startswith("mysql://"):
        url = "mysql+pymysql://" + url[len("mysql://"):]
    if url.startswith("mysql+pymysql://") and "charset=" not in url:
        url += ("&" if "?" in url else "?") + "charset=utf8mb4"
    return url


class Config:
    APP_ENV = os.environ.get("APP_ENV", "development")
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-insecure-secret")
    SQLALCHEMY_DATABASE_URI = _database_url("DATABASE_URL", "sqlite:///bingwa_dev.sqlite")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "pool_recycle": 280}
    STORE_NAME = os.environ.get("STORE_NAME", "Bingwa Data Store")

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_HTTPONLY = True
    WTF_CSRF_TIME_LIMIT = None

    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_ENABLED = True

    MPESA_ENV = os.environ.get("MPESA_ENV", "sandbox")
    MPESA_CONSUMER_KEY = os.environ.get("MPESA_CONSUMER_KEY", "")
    MPESA_CONSUMER_SECRET = os.environ.get("MPESA_CONSUMER_SECRET", "")
    MPESA_SHORTCODE = os.environ.get("MPESA_SHORTCODE", "")
    MPESA_PASSKEY = os.environ.get("MPESA_PASSKEY", "")
    MPESA_TRANSACTION_TYPE = os.environ.get("MPESA_TRANSACTION_TYPE", "CustomerPayBillOnline")
    MPESA_PARTY_B = os.environ.get("MPESA_PARTY_B", "")
    PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
    MPESA_CALLBACK_SECRET = os.environ.get("MPESA_CALLBACK_SECRET", "")
    MPESA_CALLBACK_ALLOWED_IPS = [
        ip.strip() for ip in os.environ.get("MPESA_CALLBACK_ALLOWED_IPS", "").split(",") if ip.strip()
    ]
    MPESA_TIMEOUT_SECONDS = 30

    ENABLE_PAYMENT_SIMULATOR = _bool("ENABLE_PAYMENT_SIMULATOR")

    # Orders left unpaid this long are marked expired.
    PENDING_ORDER_TTL_MINUTES = 30


class ProductionConfig(Config):
    SESSION_COOKIE_SECURE = True
    REMEMBER_COOKIE_SECURE = True
    ENABLE_PAYMENT_SIMULATOR = False


class TestConfig(Config):
    TESTING = True
    APP_ENV = "testing"
    SECRET_KEY = "test-secret"
    SQLALCHEMY_DATABASE_URI = _database_url("TEST_DATABASE_URL", "sqlite:///:memory:")
    SQLALCHEMY_ENGINE_OPTIONS = {}
    WTF_CSRF_ENABLED = False
    RATELIMIT_ENABLED = False
    MPESA_CONSUMER_KEY = "test-key"
    MPESA_CONSUMER_SECRET = "test-secret"
    MPESA_SHORTCODE = "174379"
    MPESA_PASSKEY = "test-passkey"
    PUBLIC_BASE_URL = "https://example.test"
    MPESA_CALLBACK_SECRET = "cb-secret"
    MPESA_CALLBACK_ALLOWED_IPS = []
    ENABLE_PAYMENT_SIMULATOR = False


def get_config():
    env = os.environ.get("APP_ENV", "development")
    return ProductionConfig if env == "production" else Config
