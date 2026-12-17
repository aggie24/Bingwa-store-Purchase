# Bingwa Store: Safaricom data, minutes and SMS shop

A Flask web shop where customers buy Safaricom data bundles, minutes and SMS plans and pay with M-PESA (Daraja STK Push).

## How a visit works

1. `/` plays a 5-second "Bingwa" intro (once per browser session; skippable; not shown to people who
   turn on "reduce motion"), then asks: **Continue as guest**, customer **Sign in / Create account**, or **Admin sign in**.
2. Guests and customers land on `/plans`, split into **Data bundles**, **Minutes** and **SMS**, each grouped
   by validity (hourly, daily, weekly, monthly).
3. Choosing a plan opens checkout with two numbers: the number that **receives** the plan and the
   M-PESA number that **gets the payment prompt and pays**. A "Pay from the same number" shortcut fills both.
4. Admins sign in at `/admin/login` and land on the dashboard: Orders, Plans, Transactions, Customers, Activity log.
Guests can buy without an account. Administrators manage plans, orders, delivery and payments.

**Status:** first working milestone. Payment code is written and tested against a fake Daraja API,
but it has **not yet been run against Safaricom's sandbox or production**: that needs your Daraja credentials.

## Features

**Customers**
- Browse data bundles, minutes and SMS plans with prices and validity
- Guest checkout: number to receive the plan + M-PESA number to pay (can be different)
- Only numbers in Safaricom ranges are accepted (`app/services/phone.py`)
- M-PESA STK Push prompt; the order page updates itself when payment is confirmed
- Unique order reference (e.g. `BW7KQ2M9XA`) plus a private tracking link
- Track order: reference + the phone number used on the order
- Optional account: order history; orders already placed in that browser are attached on sign-up

**Administrators** (`/admin`)
- Dashboard: paid sales today / 7 days / 30 days / all time, 14-day chart, best sellers, delivery queue
- Plans: add, edit, hide/show, delete; each plan has a type (data, minutes or SMS) (plans with orders are hidden rather than deleted, to keep history)
- Orders: filter by payment/delivery status, search by reference or phone, record delivery
- Transactions: every STK attempt, receipt numbers, result codes, "Check with M-PESA" re-verification
- Customers list and an activity log of admin actions

## Payment and delivery are separate

An order has two independent statuses:

| Payment | Delivery |
|---|---|
| pending → processing → **paid** / failed / cancelled / expired | not_started → **queued** → delivered / failed → refunded |

Delivery only opens once payment is `paid`. The app never marks an order delivered by itself.

**How bundles are delivered today:** manually. As far as I know, Safaricom has no public API for sending data bundles to
a number, so an administrator sends the bundle (for example through a Bingwa Sokoni reseller line) and
records "Delivered" or "Failed" on the order. `app/services/fulfilment.py` has a provider slot for an automated
delivery API if you get access to one.

### How M-PESA callbacks are verified

Daraja callbacks are not signed, so a callback alone never marks an order paid:

1. The callback URL contains a long secret (`MPESA_CALLBACK_SECRET`); wrong secret → 404.
2. Optional source-IP allowlist (`MPESA_CALLBACK_ALLOWED_IPS`).
3. `CheckoutRequestID` must match an STK push this app started.
4. The amount must equal the order amount.
5. The app then asks Daraja directly (STK Query). Only a `ResultCode 0` from that query marks the order paid.
   If the query can't run, the payment stays "unverified" and is retried by the order page, by the admin
   button, or by `flask verify-pending` from cron.

Duplicate callbacks are ignored and a receipt number can only be used once.

## Tech

Python 3.11+, Flask 3, SQLAlchemy, MySQL 8 / MariaDB (via PyMySQL), Bootstrap 5.3 (served locally), plain JavaScript.
Flask-Login for sessions, Flask-WTF for forms and CSRF, Flask-Limiter for rate limits on checkout, login and tracking.

```
app/
  __init__.py          app factory, security headers, error pages
  config.py            settings from environment variables
  models.py            User, Plan, Order, Payment, AuditLog
  forms.py
  cli.py               flask init-db / seed-plans / create-admin / expire-orders / verify-pending
  blueprints/          store (public), account, admin, payments_api (M-PESA callback)
  services/            mpesa.py (Daraja client), payments.py, fulfilment.py, phone.py, audit.py
  templates/ static/
tests/                 pytest suite (fake Daraja, no network)
schema.sql             MySQL DDL, same tables as `flask init-db`
```

## Run it locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env      # then edit .env
```

Create a MySQL database and user:

```sql
CREATE DATABASE bingwa_store CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'bingwa'@'localhost' IDENTIFIED BY 'choose-a-password';
GRANT ALL ON bingwa_store.* TO 'bingwa'@'localhost';
```

Set `DATABASE_URL` in `.env`, then:

```bash
export FLASK_APP=wsgi.py
flask init-db             # creates tables and upgrades older databases; safe to repeat
flask seed-plans           # SAMPLE plans and prices: change them in the admin panel
flask create-admin --email you@yourdomain.co.ke
flask run
```

Open http://127.0.0.1:5000, and http://127.0.0.1:5000/admin for the admin panel.

Without Daraja credentials, checkout saves orders but cannot take payment. For local testing only, set
`ENABLE_PAYMENT_SIMULATOR=true` to get "simulate payment" buttons on the order page. The simulator is
forced off when `APP_ENV=production`, and simulated payments are labelled in the admin panel.

## Connecting M-PESA (Daraja)

1. Create an app at https://developer.safaricom.co.ke and enable "M-Pesa Express" (Lipa Na M-PESA Online).
2. Put these in `.env`:
   - `MPESA_ENV=sandbox` (later `production`)
   - `MPESA_CONSUMER_KEY`, `MPESA_CONSUMER_SECRET`
   - `MPESA_SHORTCODE` and `MPESA_PASSKEY` (sandbox: shortcode `174379`, passkey from the portal)
   - `MPESA_TRANSACTION_TYPE`: `CustomerPayBillOnline` for a Paybill, `CustomerBuyGoodsOnline` for a Till
     (for a Till also set `MPESA_PARTY_B` to the till number)
   - `PUBLIC_BASE_URL`: the public **HTTPS** address of the site, which Safaricom must be able to reach
   - `MPESA_CALLBACK_SECRET`: a long random string, e.g. `python -c "import secrets;print(secrets.token_urlsafe(32))"`
3. Restart the app. The "not configured" warnings disappear once all of these are set.
4. Test in sandbox with your own phone before switching `MPESA_ENV=production` with live credentials.

## Production checklist

- `APP_ENV=production`, a long random `SECRET_KEY`, HTTPS only
- Run with gunicorn behind nginx: `gunicorn -w 3 -b 127.0.0.1:8000 wsgi:app`; set `TRUSTED_PROXIES=1`
  so client IPs (rate limits, callback allowlist) come from the proxy headers
- Use Redis for rate limits when running several workers: `RATELIMIT_STORAGE_URI=redis://localhost:6379`
  (also `pip install redis`)
- Cron jobs:
  - `*/5 * * * * flask verify-pending`: re-checks payments whose callback never arrived
  - `*/15 * * * * flask expire-orders`: expires unpaid orders after 30 minutes
- Replace the sample plans and prices with your real ones
- Back up the MySQL database

## Tests

```bash
pytest -q                                   # SQLite in memory
TEST_DATABASE_URL='mysql+pymysql://user:pass@localhost/bingwa_test' pytest -q   # real MySQL
```

The tests cover phone validation, guest checkout, STK push, every callback path (success, cancel,
wrong secret, IP allowlist, amount mismatch, duplicate, reused receipt, failed STK Query), order privacy and
tracking, accounts, admin access control, plan CRUD, delivery status rules and CSRF.
GitHub Actions runs them on SQLite and MySQL 8 on every push.

## Not affiliated

This project is independent and not affiliated with Safaricom PLC. "M-PESA" and "Safaricom" are
Safaricom's trademarks, used here only to describe compatibility.
