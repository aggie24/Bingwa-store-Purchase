"""Small, idempotent schema upgrades run by `flask init-db`.

`db.create_all()` creates missing tables but never changes existing ones, so
columns added after the first deploy are added here. Each step checks before
it alters, so running it on every start is safe.
"""
from sqlalchemy import inspect, text

from .extensions import db

ADDED_COLUMNS = {
    "plans": [
        ("plan_type", "VARCHAR(10) NOT NULL DEFAULT 'data'"),
        ("quantity", "INTEGER NULL"),
    ],
    "orders": [
        ("plan_type", "VARCHAR(10) NOT NULL DEFAULT 'data'"),
        ("quantity", "INTEGER NULL"),
    ],
}


def upgrade():
    # Inspect everything first: inspecting inside the write transaction can
    # roll it back when the engine shares one connection (SQLite).
    insp = inspect(db.engine)
    present = {t: {c["name"] for c in insp.get_columns(t)} for t in ADDED_COLUMNS if insp.has_table(t)}
    applied = []
    with db.engine.begin() as conn:
        for table, existing in present.items():
            for name, ddl in ADDED_COLUMNS[table]:
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
                    applied.append(f"{table}.{name}")
            # Backfill: older rows stored their size only in data_mb.
            conn.execute(text(f"UPDATE {table} SET quantity = data_mb WHERE quantity IS NULL"))
    return applied
