-- MySQL 8 / MariaDB 10.6+ schema for the Bingwa store.
-- Generated from app/models.py. `flask init-db` creates the same tables and upgrades older ones.

SET NAMES utf8mb4;

CREATE TABLE plans (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	name VARCHAR(120) NOT NULL, 
	plan_type VARCHAR(10) NOT NULL DEFAULT 'data', 
	category VARCHAR(20) NOT NULL, 
	quantity INTEGER, 
	data_mb INTEGER NOT NULL, 
	validity_hours INTEGER NOT NULL, 
	price NUMERIC(10, 2) NOT NULL, 
	description VARCHAR(255), 
	is_active BOOL NOT NULL, 
	sort_order INTEGER NOT NULL, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE INDEX ix_plans_category ON plans (category);
CREATE INDEX ix_plans_is_active ON plans (is_active);
CREATE INDEX ix_plans_plan_type ON plans (plan_type);

CREATE TABLE users (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	full_name VARCHAR(120) NOT NULL, 
	email VARCHAR(190) NOT NULL, 
	phone VARCHAR(12), 
	password_hash VARCHAR(255) NOT NULL, 
	`role` VARCHAR(20) NOT NULL, 
	is_active_account BOOL NOT NULL, 
	created_at DATETIME NOT NULL, 
	last_login_at DATETIME, 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE UNIQUE INDEX ix_users_email ON users (email);
CREATE INDEX ix_users_phone ON users (phone);

CREATE TABLE audit_logs (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	actor_id INTEGER, 
	action VARCHAR(60) NOT NULL, 
	target VARCHAR(60), 
	detail VARCHAR(500), 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(actor_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE INDEX ix_audit_logs_created_at ON audit_logs (created_at);

CREATE TABLE orders (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	reference VARCHAR(16) NOT NULL, 
	tracking_token VARCHAR(64) NOT NULL, 
	user_id INTEGER, 
	plan_id INTEGER NOT NULL, 
	plan_name VARCHAR(120) NOT NULL, 
	plan_type VARCHAR(10) NOT NULL DEFAULT 'data', 
	quantity INTEGER, 
	data_mb INTEGER NOT NULL, 
	validity_hours INTEGER NOT NULL, 
	amount NUMERIC(10, 2) NOT NULL, 
	recipient_phone VARCHAR(12) NOT NULL, 
	payer_phone VARCHAR(12) NOT NULL, 
	payment_status VARCHAR(20) NOT NULL, 
	fulfilment_status VARCHAR(20) NOT NULL, 
	fulfilment_note VARCHAR(255), 
	fulfilled_at DATETIME, 
	paid_at DATETIME, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (tracking_token), 
	FOREIGN KEY(user_id) REFERENCES users (id), 
	FOREIGN KEY(plan_id) REFERENCES plans (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE INDEX ix_orders_created_at ON orders (created_at);
CREATE INDEX ix_orders_fulfilment_status ON orders (fulfilment_status);
CREATE INDEX ix_orders_payment_status ON orders (payment_status);
CREATE INDEX ix_orders_plan_id ON orders (plan_id);
CREATE INDEX ix_orders_recipient_phone ON orders (recipient_phone);
CREATE UNIQUE INDEX ix_orders_reference ON orders (reference);
CREATE INDEX ix_orders_user_id ON orders (user_id);

CREATE TABLE payments (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	order_id INTEGER NOT NULL, 
	method VARCHAR(20) NOT NULL, 
	phone VARCHAR(12) NOT NULL, 
	amount NUMERIC(10, 2) NOT NULL, 
	merchant_request_id VARCHAR(64), 
	checkout_request_id VARCHAR(64), 
	mpesa_receipt VARCHAR(32), 
	status VARCHAR(20) NOT NULL, 
	result_code VARCHAR(10), 
	result_desc VARCHAR(255), 
	callback_payload TEXT, 
	is_simulated BOOL NOT NULL, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(order_id) REFERENCES orders (id), 
	UNIQUE (mpesa_receipt)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE UNIQUE INDEX ix_payments_checkout_request_id ON payments (checkout_request_id);
CREATE INDEX ix_payments_created_at ON payments (created_at);
CREATE INDEX ix_payments_order_id ON payments (order_id);
CREATE INDEX ix_payments_status ON payments (status);

