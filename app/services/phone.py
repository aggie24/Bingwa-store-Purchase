"""Kenyan / Safaricom phone number helpers.

Prefix lists cannot be perfect because of number portability; they catch
typos and obvious non-Safaricom numbers. Keep this list in sync with
Communications Authority allocations.
"""
import re

# Three-digit prefixes after the leading 0 (07XX / 01XX).
SAFARICOM_PREFIXES = (
    {f"7{n:02d}" for n in range(0, 30)}          # 0700-0729
    | {f"74{n}" for n in range(0, 7)}             # 0740-0746
    | {"748"}
    | {"757", "758", "759"}
    | {"768", "769"}
    | {f"79{n}" for n in range(0, 10)}            # 0790-0799
    | {"110", "111", "112", "113", "114", "115"}  # 0110-0115
)


class InvalidPhone(ValueError):
    pass


def normalize_ke_phone(raw):
    """Return the number as 2547XXXXXXXX / 2541XXXXXXXX or raise InvalidPhone."""
    if raw is None:
        raise InvalidPhone("Enter a phone number.")
    digits = re.sub(r"[\s\-()]", "", str(raw))
    if digits.startswith("+"):
        digits = digits[1:]
    if not digits.isdigit():
        raise InvalidPhone("Use digits only, for example 0712345678.")
    if digits.startswith("254") and len(digits) == 12:
        local = digits[3:]
    elif digits.startswith("0") and len(digits) == 10:
        local = digits[1:]
    elif len(digits) == 9 and digits[0] in "17":
        local = digits
    else:
        raise InvalidPhone("Enter a 10-digit number such as 0712345678.")
    return "254" + local


def is_safaricom(msisdn):
    return msisdn.startswith("254") and msisdn[3:6] in SAFARICOM_PREFIXES


def normalize_safaricom(raw):
    msisdn = normalize_ke_phone(raw)
    if not is_safaricom(msisdn):
        raise InvalidPhone("This store only sells to Safaricom lines. Check the number and try again.")
    return msisdn


def display_phone(msisdn):
    if msisdn and msisdn.startswith("254") and len(msisdn) == 12:
        return "0" + msisdn[3:]
    return msisdn or ""


def mask_phone(msisdn):
    local = display_phone(msisdn)
    if len(local) == 10:
        return local[:4] + "***" + local[-3:]
    return local
