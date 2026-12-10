import pytest

from app.services.phone import InvalidPhone, mask_phone, normalize_ke_phone, normalize_safaricom


@pytest.mark.parametrize("raw", ["0712345678", "+254712345678", "254712345678", "712345678", "0712 345 678",
                                 "0712-345-678"])
def test_normalizes_common_formats(raw):
    assert normalize_safaricom(raw) == "254712345678"


@pytest.mark.parametrize("raw", ["0110123456", "0757123456", "0799123456", "0748123456"])
def test_accepts_safaricom_ranges(raw):
    assert normalize_safaricom(raw).startswith("254")


@pytest.mark.parametrize("raw", ["0733123456", "0780123456", "0770123456", "0747123456"])
def test_rejects_other_networks(raw):
    with pytest.raises(InvalidPhone):
        normalize_safaricom(raw)


@pytest.mark.parametrize("raw", ["", "abc", "07123", "07123456789", None])
def test_rejects_malformed(raw):
    with pytest.raises(InvalidPhone):
        normalize_ke_phone(raw)


def test_mask():
    assert mask_phone("254712345678") == "0712***678"


def test_database_url_normalised(monkeypatch):
    from app.config import _database_url
    monkeypatch.setenv("X_DB", "mysql://u:p@h:3306/railway")
    assert _database_url("X_DB", "") == "mysql+pymysql://u:p@h:3306/railway?charset=utf8mb4"
