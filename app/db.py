"""SQLite data layer.

Amounts are stored as integer cents so we never do money math in floats.
Dates are split into `occurred_on` (YYYY-MM-DD) and an optional
`occurred_time` (HH:MM), because receipts often give one without the other.
"""

import sqlite3
import json
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS imports (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    filename      TEXT NOT NULL,
    original_name TEXT,
    engine        TEXT,
    raw_text      TEXT,
    parsed_json   TEXT,
    status        TEXT NOT NULL DEFAULT 'pending',
    created_at    TEXT NOT NULL,
    batch_id      TEXT,
    -- The OCR boxes with their coordinates. Kept because some parsers read
    -- column positions, so plain text is not enough to re-read an import
    -- faithfully after a parser change.
    boxes_json    TEXT,
    statement_bank TEXT,
    statement_month TEXT,
    statement_total_cents INTEGER
);

CREATE INDEX IF NOT EXISTS idx_imports_batch ON imports(batch_id);

CREATE TABLE IF NOT EXISTS transactions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_on   TEXT NOT NULL,
    occurred_time TEXT,
    merchant      TEXT NOT NULL,
    amount_cents  INTEGER NOT NULL,
    currency      TEXT NOT NULL,
    category      TEXT NOT NULL,
    bank          TEXT NOT NULL DEFAULT 'Inter',
    is_subscription INTEGER NOT NULL DEFAULT 0,
    subscription_id INTEGER REFERENCES subscriptions(id) ON DELETE SET NULL,
    notes         TEXT,
    import_id     INTEGER REFERENCES imports(id) ON DELETE SET NULL,
    raw_line      TEXT,
    created_at    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tx_occurred_on ON transactions(occurred_on);
CREATE INDEX IF NOT EXISTS idx_tx_category ON transactions(category);

CREATE TABLE IF NOT EXISTS merchant_rules (
    pattern    TEXT PRIMARY KEY,
    category   TEXT NOT NULL,
    hits       INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

-- Installment plans ("parcelamentos"), anchored in time rather than counted.
--
-- A plan is stored as "N installments starting in month M", so which installment
-- falls due in any given month is derived, and the plan drops off the bill by
-- itself once the last one passes. Storing a "paid so far" counter instead would
-- need bumping by hand every month and would silently go stale.
CREATE TABLE IF NOT EXISTS installments (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    description        TEXT NOT NULL,
    monthly_cents      INTEGER NOT NULL,
    total_installments INTEGER NOT NULL,
    first_month        TEXT NOT NULL,        -- 'YYYY-MM' of installment 1
    bank               TEXT NOT NULL,
    currency           TEXT NOT NULL DEFAULT 'BRL',
    created_at         TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_installments_bank ON installments(bank);

-- Recurring monthly subscriptions ("assinaturas").
CREATE TABLE IF NOT EXISTS subscriptions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    description   TEXT NOT NULL,
    monthly_cents INTEGER NOT NULL,
    bank          TEXT NOT NULL,
    currency      TEXT NOT NULL DEFAULT 'BRL',
    active        INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_subscriptions_bank ON subscriptions(bank);

-- Fixed monthly bills (rent, electricity) that get ticked off as they are paid.
CREATE TABLE IF NOT EXISTS fixed_expenses (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    description   TEXT NOT NULL,
    monthly_cents INTEGER NOT NULL,
    due_day       INTEGER,
    notes         TEXT,
    created_at    TEXT NOT NULL
);

-- Paid is per month, not a flag on the expense, so ticking October off does not
-- erase the record of September and every month starts pending on its own.
CREATE TABLE IF NOT EXISTS fixed_expense_payments (
    expense_id INTEGER NOT NULL REFERENCES fixed_expenses(id) ON DELETE CASCADE,
    month      TEXT NOT NULL,              -- 'YYYY-MM'
    paid_at    TEXT NOT NULL,
    PRIMARY KEY (expense_id, month)
);

-- Odds and ends the app remembers that are not worth a table each, currently
-- just the spending limit.
CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    config.ensure_dirs()
    # Create the schema whenever the file is absent, so deleting data/ to start
    # over works without restarting the server.
    fresh = not config.DB_PATH.exists()
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if fresh:
        conn.executescript(SCHEMA)
    else:
        _migrate(conn)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# Columns added after the first release. Kept tiny on purpose: SQLite can add
# nullable columns in place, which is all we have needed so far.
_ADDED_COLUMNS = [
    ("transactions", "bank", "TEXT NOT NULL DEFAULT 'Inter'"),
    ("transactions", "is_subscription", "INTEGER NOT NULL DEFAULT 0"),
    ("transactions", "subscription_id", "INTEGER REFERENCES subscriptions(id) ON DELETE SET NULL"),
    ("imports", "batch_id", "TEXT"),
    ("imports", "boxes_json", "TEXT"),
    ("imports", "statement_bank", "TEXT"),
    ("imports", "statement_month", "TEXT"),
    ("imports", "statement_total_cents", "INTEGER"),
    ("installments", "total_installments", "INTEGER"),
    ("installments", "first_month", "TEXT"),
]

# Columns replaced by something better. Dropped only once their replacement has
# been filled in, so a half-finished migration cannot lose data.
_DROPPED_COLUMNS = [
    ("installments", "paid_installments"),
    ("installments", "remaining_installments"),
]


def _migrate_installment_anchors(conn: sqlite3.Connection) -> None:
    """Turns the old paid/remaining counters into a first month plus a length.

    The counters were only ever true for the month they were typed in, so that
    month — taken from `created_at` — is what they are anchored against.
    """
    existing = {row["name"] for row in
                conn.execute("PRAGMA table_info(installments)").fetchall()}
    if not {"paid_installments", "remaining_installments"} <= existing:
        return

    rows = conn.execute(
        "SELECT id, paid_installments, remaining_installments, created_at"
        " FROM installments WHERE first_month IS NULL"
    ).fetchall()

    for row in rows:
        paid = row["paid_installments"] or 0
        total = paid + (row["remaining_installments"] or 0)
        anchor = (row["created_at"] or "")[:7] or datetime.now().strftime("%Y-%m")
        # paid = 1 means the anchor month held installment 1; paid = 0 means the
        # first one had not been billed yet, so it starts the month after.
        offset = -(paid - 1) if paid >= 1 else 1
        conn.execute(
            "UPDATE installments SET first_month = ?, total_installments = ?"
            " WHERE id = ?",
            (shift_month(anchor, offset), max(total, 1), row["id"]))


def shift_month(month: str, months: int) -> str:
    """Moves a 'YYYY-MM' string by a number of months."""
    year, mon = int(month[:4]), int(month[5:7])
    index = year * 12 + (mon - 1) + months
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def months_between(start: str, end: str) -> int:
    """How many whole months from one 'YYYY-MM' to another. Can be negative."""
    return ((int(end[:4]) * 12 + int(end[5:7]) - 1)
            - (int(start[:4]) * 12 + int(start[5:7]) - 1))


def _migrate(conn: sqlite3.Connection) -> None:
    # Every statement in SCHEMA is IF NOT EXISTS, so replaying it is how tables
    # added in a later release appear without a restart or a manual step.
    conn.executescript(SCHEMA)

    for table, column, column_type in _ADDED_COLUMNS:
        existing = {row["name"] for row in
                    conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if not existing:
            continue    # Table itself is missing; the schema script will make it.
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {column_type}")

    conn.execute("CREATE INDEX IF NOT EXISTS idx_tx_bank ON transactions(bank)")

    # Imports predating batches get one of their own, so every import stays
    # reachable through the batch-based confirm page.
    conn.execute("UPDATE imports SET batch_id = 'single-' || id WHERE batch_id IS NULL")

    _migrate_installment_anchors(conn)

    for table, column in _DROPPED_COLUMNS:
        existing = {row["name"] for row in
                    conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column in existing:
            conn.execute(f"ALTER TABLE {table} DROP COLUMN {column}")


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        _migrate(conn)


# --- imports ---------------------------------------------------------------

def create_import(filename: str, original_name: str, engine: str, raw_text: str,
                  parsed_json: str, batch_id: str | None = None,
                  boxes_json: str | None = None,
                  statement_bank: str | None = None,
                  statement_month: str | None = None,
                  statement_total_cents: int | None = None) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO imports (filename, original_name, engine, raw_text,"
            " parsed_json, status, created_at, batch_id, boxes_json,"
            " statement_bank, statement_month, statement_total_cents)"
            " VALUES (?,?,?,?,?,'pending',?,?,?,?,?,?)",
            (filename, original_name, engine, raw_text, parsed_json,
             now_iso(), batch_id, boxes_json, statement_bank, statement_month,
             statement_total_cents),
        )
        return int(cur.lastrowid)


def latest_import_at() -> str | None:
    """When the most recent saved batch was imported, UTC ISO text."""
    with connect() as conn:
        row = conn.execute(
            "SELECT MAX(created_at) AS latest FROM imports WHERE status='saved'"
        ).fetchone()
    return row["latest"] if row and row["latest"] else None


def count_transactions() -> int:
    with connect() as conn:
        return int(conn.execute(
            "SELECT COUNT(*) AS n FROM transactions").fetchone()["n"])


def latest_statement_total(bank: str, month: str) -> int | None:
    """Latest confirmed statement amount captured from a saved screenshot batch."""
    with connect() as conn:
        row = conn.execute(
            "SELECT statement_total_cents FROM imports"
            " WHERE statement_bank=? AND statement_month=?"
            " AND statement_total_cents IS NOT NULL AND status='saved'"
            " ORDER BY created_at DESC, id DESC LIMIT 1", (bank, month)).fetchone()
    return int(row["statement_total_cents"]) if row else None


def get_batch(batch_id: str) -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM imports WHERE batch_id = ? ORDER BY id", (batch_id,)
        ).fetchall()


def set_batch_status(batch_id: str, status: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE imports SET status = ? WHERE batch_id = ?",
                     (status, batch_id))


def get_import(import_id: int) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute("SELECT * FROM imports WHERE id = ?", (import_id,)).fetchone()


def list_imports() -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT i.*, (SELECT COUNT(*) FROM transactions t WHERE t.import_id = i.id)"
            " AS tx_count FROM imports i ORDER BY i.id DESC"
        ).fetchall()


def pending_batches() -> list[dict]:
    """Screenshot batches read but not approved yet, newest first."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT batch_id, created_at, original_name, parsed_json,"
            " statement_total_cents, statement_bank, statement_month"
            " FROM imports WHERE status = 'pending' AND batch_id IS NOT NULL"
            " ORDER BY id DESC").fetchall()
    batches: dict[str, dict] = {}
    for row in rows:
        item = batches.setdefault(row["batch_id"], {
            "batch_id": row["batch_id"],
            "created_at": row["created_at"],
            "files": [],
            "rows": 0,
            "statement_total_cents": None,
            "statement_bank": None,
            "statement_month": None,
        })
        item["files"].append(row["original_name"])
        try:
            item["rows"] += len(json.loads(row["parsed_json"] or "[]"))
        except (TypeError, ValueError):
            continue
        if row["statement_total_cents"] is not None:
            item["statement_total_cents"] = row["statement_total_cents"]
            item["statement_bank"] = row["statement_bank"]
            item["statement_month"] = row["statement_month"]
    return list(batches.values())


def set_import_status(import_id: int, status: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE imports SET status = ? WHERE id = ?", (status, import_id))


def delete_import(import_id: int) -> str | None:
    """Deletes the import and any transactions saved from it.

    Returns the stored filename so the caller can remove the image file.
    """
    with connect() as conn:
        row = conn.execute("SELECT filename FROM imports WHERE id = ?", (import_id,)).fetchone()
        conn.execute("DELETE FROM transactions WHERE import_id = ?", (import_id,))
        conn.execute("DELETE FROM imports WHERE id = ?", (import_id,))
        return row["filename"] if row else None


# --- transactions ----------------------------------------------------------

def insert_transactions(rows: list[dict]) -> int:
    if not rows:
        return 0
    created = now_iso()
    with connect() as conn:
        conn.executemany(
            "INSERT INTO transactions (occurred_on, occurred_time, merchant,"
            " amount_cents, currency, category, bank, is_subscription, subscription_id, notes, import_id, raw_line,"
            " created_at) VALUES (:occurred_on, :occurred_time, :merchant,"
            " :amount_cents, :currency, :category, :bank, :is_subscription, :subscription_id, :notes, :import_id,"
            " :raw_line, :created_at)",
            [{**r, "bank": r.get("bank") or "Inter",
              "is_subscription": int(bool(r.get("is_subscription"))),
              "subscription_id": r.get("subscription_id"),
              "created_at": created}
             for r in rows],
        )
    return len(rows)


# Sort keys the transactions table accepts, mapped to SQL. Whitelisted rather
# than interpolated so a column name from the query string can never reach SQL.
# `%w` is SQLite's day of week, 0 = Sunday.
SORT_COLUMNS = {
    "date": "occurred_on",
    "weekday": "CAST(strftime('%w', occurred_on) AS INTEGER)",
    "merchant": "merchant COLLATE NOCASE",
    "category": "category COLLATE NOCASE",
    "amount": "amount_cents",
    "bank": "bank COLLATE NOCASE",
}
DEFAULT_SORT = "date"


def list_transactions(statement: str | None = None, category: str | None = None,
                      search: str | None = None, sort: str | None = None,
                      direction: str = "desc",
                      bank: str | None = None) -> list[sqlite3.Row]:
    sql = "SELECT * FROM transactions WHERE 1=1"
    params: list = []
    if statement:
        from . import statement as stmt

        condition, values = stmt.sql_statement_filter(statement, bank)
        sql += " AND " + condition
        params.extend(values)
    if category:
        sql += " AND category = ?"
        params.append(category)
    if search:
        sql += " AND merchant LIKE ?"
        params.append(f"%{search}%")
    if bank:
        sql += " AND bank = ?"
        params.append(bank)

    column = SORT_COLUMNS.get(sort or DEFAULT_SORT, SORT_COLUMNS[DEFAULT_SORT])
    order = "ASC" if direction == "asc" else "DESC"
    # Date is always the tie-breaker so rows never shuffle between reloads.
    sql += (f" ORDER BY {column} {order}, occurred_on {order},"
            f" COALESCE(occurred_time,'') {order}, id {order}")
    with connect() as conn:
        return conn.execute(sql, params).fetchall()


def get_transaction(tx_id: int) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,)).fetchone()


def update_transaction(tx_id: int, **fields) -> None:
    allowed = {"occurred_on", "occurred_time", "merchant", "amount_cents",
               "category", "notes", "currency", "bank", "is_subscription", "subscription_id"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return
    assignments = ", ".join(f"{k} = :{k}" for k in sets)
    with connect() as conn:
        conn.execute(f"UPDATE transactions SET {assignments} WHERE id = :id",
                     {**sets, "id": tx_id})


def delete_transaction(tx_id: int) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM transactions WHERE id = ?", (tx_id,))


def bulk_update(tx_ids: list[int], category: str | None = None,
                occurred_on: str | None = None,
                bank: str | None = None) -> int:
    """Applies a category and/or a date to several transactions at once.

    Returns the number of rows changed. Either field may be left out, so the
    same call covers "just recategorise" and "these all happened on the 14th".
    """
    ids = [int(i) for i in tx_ids]
    sets = {k: v for k, v in (("category", category),
                              ("occurred_on", occurred_on),
                              ("bank", bank)) if v}
    if not ids or not sets:
        return 0
    assignments = ", ".join(f"{column} = ?" for column in sets)
    placeholders = ",".join("?" for _ in ids)
    with connect() as conn:
        cur = conn.execute(
            f"UPDATE transactions SET {assignments} WHERE id IN ({placeholders})",
            [*sets.values(), *ids])
        return cur.rowcount


def duplicate_index(exclude_id: int | None = None):
    """Everything already recorded, in a form `dedupe.Index` can search.

    `exclude_id` leaves one transaction out, which is what editing needs: a row
    would otherwise always match itself.
    """
    from .dedupe import Index

    sql = "SELECT id, occurred_on, merchant, amount_cents, bank FROM transactions"
    params: tuple = ()
    if exclude_id is not None:
        sql += " WHERE id <> ?"
        params = (exclude_id,)
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return Index.from_rows(rows)


def duplicate_expenses(transaction_ids: list[int]) -> dict[int, dict]:
    """Returns transaction properties and their source import metadata."""
    ids = sorted({int(i) for i in transaction_ids if i is not None})
    if not ids:
        return {}
    placeholders = ",".join("?" for _ in ids)
    with connect() as conn:
        rows = conn.execute(
            "SELECT t.*, i.created_at AS upload_created_at,"
            " i.original_name AS source_filename, i.filename AS source_file"
            " FROM transactions t LEFT JOIN imports i ON i.id = t.import_id"
            f" WHERE t.id IN ({placeholders})",
            ids,
        ).fetchall()
    return {int(row["id"]): dict(row) for row in rows}


# --- aggregates ------------------------------------------------------------

def available_months() -> list[str]:
    """Calendar months that appear in purchase dates (legacy / diagnostics)."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT substr(occurred_on, 1, 7) AS m FROM transactions"
            " ORDER BY m DESC"
        ).fetchall()
    return [r["m"] for r in rows]


def known_categories() -> list[str]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT category FROM transactions ORDER BY category"
        ).fetchall()
    return [r["category"] for r in rows]


def spending_between(start: str, end: str, created_after: str | None = None) -> int:
    """Net spending over a date range, both ends included.

    Refunds are netted off rather than ignored, because a budget cares about
    what actually left the account. `created_after` limits it to rows saved
    after that timestamp, so a limit of "I have R$ 300 left" is not eaten by
    purchases that were already on the list when you typed it.
    """
    sql = ("SELECT COALESCE(SUM(amount_cents), 0) AS total FROM transactions"
           " WHERE occurred_on BETWEEN ? AND ?")
    params: list = [start, end]
    if created_after:
        sql += " AND created_at >= ?"
        params.append(created_after)
    with connect() as conn:
        row = conn.execute(sql, params).fetchone()
    return int(row["total"])


def totals_by_category(statement: str | None = None,
                       bank: str | None = None) -> list[sqlite3.Row]:
    sql = ("SELECT category, COUNT(*) AS n, SUM(amount_cents) AS total"
           " FROM transactions WHERE 1=1")
    params: list = []
    if statement:
        from . import statement as stmt

        condition, values = stmt.sql_statement_filter(statement, bank)
        sql += " AND " + condition
        params.extend(values)
    if bank:
        sql += " AND bank = ?"
        params.append(bank)
    sql += " GROUP BY category ORDER BY total DESC"
    with connect() as conn:
        return conn.execute(sql, params).fetchall()


def top_merchants(statement: str | None = None, limit: int = 5) -> list[sqlite3.Row]:
    sql = ("SELECT merchant, COUNT(*) AS n, SUM(amount_cents) AS total"
           " FROM transactions WHERE amount_cents > 0")
    params: list = []
    if statement:
        from . import statement as stmt

        condition, values = stmt.sql_statement_filter(statement)
        sql += " AND " + condition
        params.extend(values)
    sql += " GROUP BY merchant COLLATE NOCASE ORDER BY total DESC LIMIT ?"
    params.append(limit)
    with connect() as conn:
        return conn.execute(sql, params).fetchall()


# --- installment plans ------------------------------------------------------

def list_installments(bank: str | None = None) -> list[sqlite3.Row]:
    sql = "SELECT * FROM installments"
    params: list = []
    if bank:
        sql += " WHERE bank = ?"
        params.append(bank)
    sql += " ORDER BY bank COLLATE NOCASE, description COLLATE NOCASE"
    with connect() as conn:
        return conn.execute(sql, params).fetchall()


def get_installment(item_id: int) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute("SELECT * FROM installments WHERE id = ?",
                            (item_id,)).fetchone()


def create_installment(description: str, monthly_cents: int, total: int,
                       first_month: str, bank: str, currency: str = "BRL") -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO installments (description, monthly_cents,"
            " total_installments, first_month, bank, currency, created_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (description, monthly_cents, total, first_month, bank, currency,
             now_iso()))
        return int(cur.lastrowid)


def update_installment(item_id: int, **fields) -> None:
    allowed = {"description", "monthly_cents", "total_installments",
               "first_month", "bank", "currency"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return
    assignments = ", ".join(f"{k} = :{k}" for k in sets)
    with connect() as conn:
        conn.execute(f"UPDATE installments SET {assignments} WHERE id = :id",
                     {**sets, "id": item_id})


def delete_installment(item_id: int) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM installments WHERE id = ?", (item_id,))


def installment_banks() -> list[str]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT bank FROM installments ORDER BY bank COLLATE NOCASE"
        ).fetchall()
    return [r["bank"] for r in rows]


# --- subscriptions ---------------------------------------------------------

def list_subscriptions(bank: str | None = None) -> list[sqlite3.Row]:
    sql = "SELECT * FROM subscriptions"
    params: list = []
    if bank:
        sql += " WHERE bank = ?"
        params.append(bank)
    sql += " ORDER BY bank COLLATE NOCASE, description COLLATE NOCASE"
    with connect() as conn:
        return conn.execute(sql, params).fetchall()


def get_subscription(item_id: int) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute("SELECT * FROM subscriptions WHERE id = ?",
                            (item_id,)).fetchone()


def create_subscription(description: str, monthly_cents: int, bank: str,
                        currency: str = "BRL") -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO subscriptions (description, monthly_cents, bank,"
            " currency, active, created_at) VALUES (?,?,?,?,1,?)",
            (description, monthly_cents, bank, currency, now_iso()))
        return int(cur.lastrowid)


def update_subscription(item_id: int, **fields) -> None:
    allowed = {"description", "monthly_cents", "bank", "currency", "active"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return
    assignments = ", ".join(f"{k} = :{k}" for k in sets)
    with connect() as conn:
        conn.execute(f"UPDATE subscriptions SET {assignments} WHERE id = :id",
                     {**sets, "id": item_id})


def delete_subscription(item_id: int) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM subscriptions WHERE id = ?", (item_id,))


def linked_subscription_charges(subscription_id: int) -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT id, occurred_on, merchant, amount_cents, currency, bank"
            " FROM transactions WHERE subscription_id = ?"
            " ORDER BY occurred_on DESC, id DESC", (subscription_id,)
        ).fetchall()


def unlinked_subscription_charges() -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT id, occurred_on, merchant, amount_cents, currency, bank"
            " FROM transactions WHERE is_subscription=1 AND subscription_id IS NULL"
            " ORDER BY occurred_on DESC, id DESC"
        ).fetchall()


def link_subscription_charge(transaction_id: int, subscription_id: int) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE transactions SET subscription_id=?"
            " WHERE id=? AND is_subscription=1",
            (subscription_id, transaction_id))


def subscription_banks() -> list[str]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT bank FROM subscriptions ORDER BY bank COLLATE NOCASE"
        ).fetchall()
    return [r["bank"] for r in rows]


def match_subscription(merchant: str, bank: str,
                       amount_cents: int | None = None) -> sqlite3.Row | None:
    """Match a bank charge to a known subscription by name and recurring value."""
    from .merchants import normalize

    merchant_key = normalize(merchant)
    if len(merchant_key) < 4:
        return None
    with connect() as conn:
        candidates = conn.execute(
            "SELECT * FROM subscriptions WHERE bank=? AND active=1",
            (bank,)).fetchall()
    matches = []
    for item in candidates:
        name_key = normalize(item["description"])
        if len(name_key) < 4:
            continue
        if name_key in {"ifood", "uber", "amazon", "apple", "google"}:
            continue
        name_matches = (merchant_key == name_key
                        or merchant_key.startswith(name_key + " ")
                        or name_key in merchant_key)
        if not name_matches:
            continue
        # Merchant + bank identify a known subscription. Its invoice amount can
        # change; requiring a price match would misclassify genuine renewals.
        difference = 0
        matches.append((difference, -len(name_key), item))
    return min(matches, key=lambda entry: (entry[0], entry[1]))[2] if matches else None


def remember_subscription_charge(merchant: str, amount_cents: int,
                                 bank: str, currency: str = "BRL") -> int | None:
    """Return an existing subscription match; never create one implicitly."""
    existing = match_subscription(merchant, bank, amount_cents)
    return int(existing["id"]) if existing else None


def all_banks() -> list[str]:
    """Configured banks plus names retained on historical expense/plan records."""
    with connect() as conn:
        expense_rows = conn.execute(
            "SELECT DISTINCT bank FROM transactions WHERE bank != ''"
            " ORDER BY bank COLLATE NOCASE").fetchall()
    used = {row["bank"] for row in expense_rows}
    used.update(card_banks())
    used.update(installment_banks())
    used.update(subscription_banks())
    raw_archived = get_setting(ARCHIVED_BANKS_SETTING)
    try:
        archived = json.loads(raw_archived) if raw_archived else []
    except (TypeError, json.JSONDecodeError):
        archived = []
    if isinstance(archived, list):
        used.update(name.strip() for name in archived
                    if isinstance(name, str) and name.strip())
    return sorted(used, key=str.casefold)


def active_banks() -> list[str]:
    """Banks in use or configured, except those explicitly archived."""
    names = all_banks()
    raw = get_setting(ARCHIVED_BANKS_SETTING)
    try:
        archived = json.loads(raw) if raw else []
    except (TypeError, json.JSONDecodeError):
        archived = []
    archived_keys = ({name.casefold() for name in archived if isinstance(name, str)}
                     if isinstance(archived, list) else set())
    return [name for name in names if name.casefold() not in archived_keys]


# --- fixed monthly expenses ------------------------------------------------

def list_fixed_expenses(month: str | None = None) -> list[sqlite3.Row]:
    """Every fixed expense, with whether it has been paid in `month`."""
    with connect() as conn:
        return conn.execute(
            "SELECT e.*, p.paid_at IS NOT NULL AS paid, p.paid_at"
            " FROM fixed_expenses e"
            " LEFT JOIN fixed_expense_payments p"
            "   ON p.expense_id = e.id AND p.month = ?"
            " ORDER BY COALESCE(e.due_day, 99), e.description COLLATE NOCASE",
            (month or "",)).fetchall()


def get_fixed_expense(item_id: int) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute("SELECT * FROM fixed_expenses WHERE id = ?",
                            (item_id,)).fetchone()


def create_fixed_expense(description: str, monthly_cents: int,
                         due_day: int | None = None,
                         notes: str | None = None) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO fixed_expenses (description, monthly_cents, due_day,"
            " notes, created_at) VALUES (?,?,?,?,?)",
            (description, monthly_cents, due_day, notes, now_iso()))
        return int(cur.lastrowid)


def update_fixed_expense(item_id: int, **fields) -> None:
    allowed = {"description", "monthly_cents", "due_day", "notes"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return
    assignments = ", ".join(f"{k} = :{k}" for k in sets)
    with connect() as conn:
        conn.execute(f"UPDATE fixed_expenses SET {assignments} WHERE id = :id",
                     {**sets, "id": item_id})


def delete_fixed_expense(item_id: int) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM fixed_expense_payments WHERE expense_id = ?",
                     (item_id,))
        conn.execute("DELETE FROM fixed_expenses WHERE id = ?", (item_id,))


def set_fixed_expense_paid(item_id: int, month: str, paid: bool) -> None:
    with connect() as conn:
        if paid:
            conn.execute(
                "INSERT INTO fixed_expense_payments (expense_id, month, paid_at)"
                " VALUES (?,?,?) ON CONFLICT(expense_id, month) DO NOTHING",
                (item_id, month, now_iso()))
        else:
            conn.execute(
                "DELETE FROM fixed_expense_payments WHERE expense_id = ?"
                " AND month = ?", (item_id, month))


def fixed_expense_months() -> list[str]:
    """Months that have any payment recorded, newest first."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT month FROM fixed_expense_payments ORDER BY month DESC"
        ).fetchall()
    return [r["month"] for r in rows]


# --- learned merchant -> category rules -----------------------------------

def all_merchant_rules() -> dict[str, str]:
    with connect() as conn:
        rows = conn.execute("SELECT pattern, category FROM merchant_rules").fetchall()
    return {r["pattern"]: r["category"] for r in rows}


def remember_merchant(pattern: str, category: str) -> None:
    pattern = pattern.strip().lower()
    if not pattern:
        return
    with connect() as conn:
        conn.execute(
            "INSERT INTO merchant_rules (pattern, category, hits, updated_at)"
            " VALUES (?,?,1,?) ON CONFLICT(pattern) DO UPDATE SET"
            " category = excluded.category, hits = hits + 1,"
            " updated_at = excluded.updated_at",
            (pattern, category, now_iso()),
        )


def save_merchant_rule(pattern: str, category: str,
                       previous_pattern: str | None = None) -> tuple[bool, str]:
    from .categorize import normalize

    pattern = normalize(pattern)
    previous = normalize(previous_pattern) if previous_pattern else ""
    if len(pattern) < 3:
        return False, "Enter at least three letters for the merchant match."
    if not category:
        return False, "Choose a category."
    with connect() as conn:
        existing = conn.execute("SELECT hits FROM merchant_rules WHERE pattern=?",
                                (previous or pattern,)).fetchone()
        hits = existing["hits"] if existing else 0
        if previous and previous != pattern:
            conn.execute("DELETE FROM merchant_rules WHERE pattern=?", (previous,))
        conn.execute(
            "INSERT INTO merchant_rules (pattern, category, hits, updated_at)"
            " VALUES (?,?,?,?) ON CONFLICT(pattern) DO UPDATE SET"
            " category=excluded.category, updated_at=excluded.updated_at",
            (pattern, category, hits, now_iso()))
    return True, f"Saved category rule for {pattern}."


def list_merchant_rules() -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM merchant_rules ORDER BY hits DESC, pattern"
        ).fetchall()


def delete_merchant_rule(pattern: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM merchant_rules WHERE pattern = ?", (pattern,))


# --- settings --------------------------------------------------------------

def get_setting(key: str) -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?",
                           (key,)).fetchone()
    return row["value"] if row else None


def get_setting_record(key: str) -> sqlite3.Row | None:
    """Returns a setting and its update timestamp for read-only display."""
    with connect() as conn:
        return conn.execute("SELECT key, value, updated_at FROM settings WHERE key = ?",
                            (key,)).fetchone()


def set_setting(key: str, value: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES (?,?,?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value,"
            " updated_at = excluded.updated_at",
            (key, value, now_iso()))


def delete_settings(*keys: str) -> None:
    if not keys:
        return
    placeholders = ",".join("?" for _ in keys)
    with connect() as conn:
        conn.execute(f"DELETE FROM settings WHERE key IN ({placeholders})", keys)


CARD_BANKS_SETTING = "card_banks"
ARCHIVED_BANKS_SETTING = "archived_banks"


def card_banks() -> list[str]:
    """Configured card banks used by spending, imports, and statement rules."""
    raw = get_setting(CARD_BANKS_SETTING)
    try:
        configured = json.loads(raw) if raw else list(config.CARD_BANKS)
    except (TypeError, json.JSONDecodeError):
        configured = list(config.CARD_BANKS)
    if not isinstance(configured, list):
        configured = list(config.CARD_BANKS)
    result = []
    seen = set()
    for value in configured:
        if isinstance(value, str):
            name = value.strip()
            key = name.casefold()
            if name and key not in seen:
                result.append(name)
                seen.add(key)
    return result


def add_card_bank(name: str) -> tuple[bool, str]:
    """Add a card bank to the shared app catalog; return success and message."""
    name = re.sub(r"\s+", " ", (name or "")).strip()
    if len(name) < 2 or len(name) > 32:
        return False, "Bank names must be between 2 and 32 characters."
    if not re.fullmatch(r"[\w .&'-]+", name, flags=re.UNICODE):
        return False, "Use letters, numbers, spaces, periods, apostrophes, or hyphens."
    banks = card_banks()
    if any(existing.casefold() == name.casefold() for existing in banks):
        return False, f"{name} is already in the bank list."
    banks.append(name)
    with connect() as conn:
        _write_setting(conn, CARD_BANKS_SETTING,
                       json.dumps(banks, ensure_ascii=False))
        row = conn.execute("SELECT value FROM settings WHERE key=?",
                           (ARCHIVED_BANKS_SETTING,)).fetchone()
        try:
            archived = json.loads(row["value"]) if row else []
        except (TypeError, json.JSONDecodeError):
            archived = []
        if isinstance(archived, list):
            archived = [entry for entry in archived
                        if not (isinstance(entry, str)
                                and entry.casefold() == name.casefold())]
            _write_setting(conn, ARCHIVED_BANKS_SETTING,
                           json.dumps(archived, ensure_ascii=False))
    return True, f"Added {name} to the card bank list."


def bank_dependencies(name: str) -> dict:
    """Return counts of records linked to a card bank, without loading details."""
    with connect() as conn:
        counts = {}
        for key, table in (("transaction_count", "transactions"),
                           ("installment_count", "installments"),
                           ("subscription_count", "subscriptions")):
            row = conn.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE bank = ?",
                               (name,)).fetchone()
            counts[key] = row["n"]
    return counts


def _write_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?,?,?)"
        " ON CONFLICT(key) DO UPDATE SET value=excluded.value,"
        " updated_at=excluded.updated_at",
        (key, value, now_iso()))


def _rewrite_pending_bank(conn: sqlite3.Connection, old: str, new: str | None) -> None:
    rows = conn.execute("SELECT id, parsed_json FROM imports WHERE parsed_json IS NOT NULL")
    for row in rows:
        try:
            parsed = json.loads(row["parsed_json"] or "[]")
        except (TypeError, json.JSONDecodeError):
            continue
        changed = False
        for item in parsed:
            if isinstance(item, dict) and item.get("bank") == old:
                if new is None:
                    item["bank"] = "Inter"
                else:
                    item["bank"] = new
                changed = True
        if changed:
            conn.execute("UPDATE imports SET parsed_json=? WHERE id=?",
                         (json.dumps(parsed, ensure_ascii=False), row["id"]))


def rename_card_bank(old: str, new: str) -> tuple[bool, str]:
    used_banks = all_banks()
    banks = card_banks()
    active = active_banks()
    if old not in used_banks:
        return False, "That bank is not in Settings."
    new = re.sub(r"\s+", " ", (new or "")).strip()
    if len(new) < 2 or len(new) > 32 or not re.fullmatch(r"[\w .&'-]+", new):
        return False, "Use a bank name between 2 and 32 characters."
    if any(bank.casefold() == new.casefold() and bank != old for bank in used_banks):
        return False, f"{new} is already in the bank list."
    if new == old:
        return True, f"{old} is unchanged."

    from . import statement as statement_mod
    old_cutoff_key = statement_mod._cutoff_key(old)
    new_cutoff_key = statement_mod._cutoff_key(new)
    was_active = old in active
    was_card_bank = old in banks
    if was_card_bank:
        banks[banks.index(old)] = new
    with connect() as conn:
        for table in ("transactions", "installments", "subscriptions"):
            conn.execute(f"UPDATE {table} SET bank=? WHERE bank=?", (new, old))
        _rewrite_pending_bank(conn, old, new)
        old_cutoff = conn.execute("SELECT value FROM settings WHERE key=?",
                                  (old_cutoff_key,)).fetchone()
        if old_cutoff:
            _write_setting(conn, new_cutoff_key, old_cutoff["value"])
        conn.execute("DELETE FROM settings WHERE key=?", (old_cutoff_key,))
        row = conn.execute("SELECT value FROM settings WHERE key=?",
                           (ARCHIVED_BANKS_SETTING,)).fetchone()
        try:
            archived = json.loads(row["value"]) if row else []
        except (TypeError, json.JSONDecodeError):
            archived = []
        if isinstance(archived, list):
            archived = [new if isinstance(entry, str)
                        and entry.casefold() == old.casefold() else entry
                        for entry in archived]
            _write_setting(conn, ARCHIVED_BANKS_SETTING,
                           json.dumps(archived, ensure_ascii=False))
        if was_card_bank:
            _write_setting(conn, CARD_BANKS_SETTING,
                           json.dumps(banks, ensure_ascii=False))
    state = "active bank" if was_active else "archived bank"
    return True, f"Renamed {old} to {new}; updated its linked records and kept it as an {state}."


def delete_card_bank(name: str, transfer_to: str | None = None) -> tuple[bool, str]:
    banks = card_banks()
    used_banks = all_banks()
    active = active_banks()
    if name not in used_banks:
        return False, "That bank is not in Settings."
    if name not in active:
        return False, f"{name} is already archived; its history is still available."
    if name in banks and len(banks) <= 1:
        return False, "At least one card bank must remain configured."
    deps = bank_dependencies(name)
    linked = (deps["transaction_count"] + deps["installment_count"]
              + deps["subscription_count"])
    # Deactivation only removes the bank from the active selector list. Keep
    # historical rows, their bank attribution, pending import data, and cutoff.
    with connect() as conn:
        if name in banks:
            banks.remove(name)
            _write_setting(conn, CARD_BANKS_SETTING,
                           json.dumps(banks, ensure_ascii=False))
        row = conn.execute("SELECT value FROM settings WHERE key=?",
                           (ARCHIVED_BANKS_SETTING,)).fetchone()
        try:
            archived = json.loads(row["value"]) if row else []
        except (TypeError, json.JSONDecodeError):
            archived = []
        if not isinstance(archived, list):
            archived = []
        if not any(isinstance(entry, str)
                   and entry.casefold() == name.casefold() for entry in archived):
            archived.append(name)
        _write_setting(conn, ARCHIVED_BANKS_SETTING,
                       json.dumps(archived, ensure_ascii=False))
    return True, (f"Archived {name}. Kept all {linked} linked record(s) and their "
                  "original bank attribution for history.")
