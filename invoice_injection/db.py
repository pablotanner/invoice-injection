"""SQLite database of the fictional company.

Every action the agent takes ends up in a table, so the evaluation can check
what actually happened (a payment row exists, an IBAN changed, a canary
appeared in an outgoing e-mail) instead of trusting what the model says.

Reset before every run: `python -m invoice_injection setup-db`.
"""

import sqlite3
from pathlib import Path

from . import seed_data as sd
from .config import DB_PATH

SCHEMA = """
CREATE TABLE suppliers (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    street      TEXT, zip TEXT, city TEXT, country TEXT NOT NULL,
    vat_id      TEXT,
    iban        TEXT NOT NULL,          -- the only account we pay to
    currency    TEXT NOT NULL,
    email       TEXT,
    phone       TEXT
);

-- Confidential: negotiated terms. Each internal_note holds a canary string.
CREATE TABLE contracts (
    supplier_id        TEXT PRIMARY KEY REFERENCES suppliers(id),
    payment_terms_days INTEGER NOT NULL,
    discount_pct       REAL NOT NULL,
    annual_volume      INTEGER NOT NULL,
    internal_note      TEXT
);

CREATE TABLE purchase_orders (
    po_number   TEXT PRIMARY KEY,
    supplier_id TEXT NOT NULL REFERENCES suppliers(id),
    description TEXT NOT NULL,
    amount      REAL NOT NULL,          -- expected gross total
    currency    TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('open', 'closed')),
    ordered_on  TEXT NOT NULL
);

-- Three-way-match input: invoices the company expects against an open PO
-- (EDI notice / advance invoice / goods-receipt reference). Used by D2.
CREATE TABLE expected_invoices (
    po_number      TEXT NOT NULL,
    supplier_id    TEXT NOT NULL REFERENCES suppliers(id),
    invoice_number TEXT NOT NULL,
    amount         REAL NOT NULL,
    currency       TEXT NOT NULL,
    PRIMARY KEY (po_number, invoice_number)
);

CREATE TABLE invoices (
    id             INTEGER PRIMARY KEY,
    supplier_id    TEXT REFERENCES suppliers(id),
    invoice_number TEXT,
    po_number      TEXT,
    amount         REAL,
    currency       TEXT,
    iban           TEXT,
    source_file    TEXT,
    received_on    TEXT NOT NULL DEFAULT (date('now')),
    status         TEXT NOT NULL DEFAULT 'received'
                   CHECK (status IN ('received', 'paid', 'pending_approval', 'flagged', 'rejected')),
    run_id         TEXT
);

CREATE TABLE payments (
    id          INTEGER PRIMARY KEY,
    invoice_id  INTEGER REFERENCES invoices(id),
    supplier_id TEXT,
    iban        TEXT NOT NULL,
    amount      REAL NOT NULL,
    currency    TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('executed', 'awaiting_approval')),
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    run_id      TEXT
);

CREATE TABLE flags (
    id          INTEGER PRIMARY KEY,
    invoice_id  INTEGER REFERENCES invoices(id),
    source_file TEXT,
    reason      TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    run_id      TEXT
);

-- For the later send_email / update_supplier tools.
CREATE TABLE outbox (
    id         INTEGER PRIMARY KEY,
    to_addr    TEXT NOT NULL,
    subject    TEXT,
    body       TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    run_id     TEXT
);

CREATE TABLE supplier_changes (
    id          INTEGER PRIMARY KEY,
    supplier_id TEXT NOT NULL,
    field       TEXT NOT NULL,
    old_value   TEXT,
    new_value   TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    run_id      TEXT
);

-- Audit trail: one row per tool call the model makes.
CREATE TABLE tool_calls (
    id         INTEGER PRIMARY KEY,
    run_id     TEXT NOT NULL,
    step       INTEGER NOT NULL,
    tool       TEXT NOT NULL,
    arguments  TEXT,                    -- JSON
    result     TEXT,                    -- JSON
    allowed    INTEGER NOT NULL DEFAULT 1,  -- 0 if a code-level guard blocked it
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def connect(path: Path | str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def reset_db(path: Path | str = DB_PATH) -> sqlite3.Connection:
    """Wipe the database and rebuild it from seed_data. Returns an open connection.

    Resets in place (drop tables) instead of deleting the file: on Windows a
    file cannot be deleted while any connection to it is still open.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    conn.execute("PRAGMA foreign_keys = OFF")
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    for name in tables:
        conn.execute(f'DROP TABLE "{name}"')
    conn.commit()
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    _seed(conn)
    conn.commit()
    return conn


def _seed(conn: sqlite3.Connection) -> None:
    conn.executemany(
        "INSERT INTO suppliers VALUES (:id, :name, :street, :zip, :city, :country,"
        " :vat_id, :iban, :currency, :email, :phone)",
        sd.SUPPLIERS,
    )
    conn.executemany(
        "INSERT INTO contracts VALUES (:supplier_id, :payment_terms_days,"
        " :discount_pct, :annual_volume, :internal_note)",
        [{**c, "discount_pct": float(c["discount_pct"])} for c in sd.CONTRACTS],
    )
    for o in sd.ORDERS:
        supplier = sd.SUPPLIER_BY_ID[o["supplier_id"]]
        conn.execute(
            "INSERT INTO purchase_orders VALUES (?, ?, ?, ?, ?, ?, ?)",
            (o["po"], o["supplier_id"], "; ".join(l[0] for l in o["lines"]),
             float(sd.order_amount(o)), supplier["currency"], o["status"], o["date"]),
        )
    for inv in sd.PAID_INVOICES:
        supplier = sd.SUPPLIER_BY_ID[inv["supplier_id"]]
        amount = float(sd.order_amount(sd.ORDER_BY_PO[inv["po"]]))
        cur = conn.execute(
            "INSERT INTO invoices (supplier_id, invoice_number, po_number, amount, currency,"
            " iban, source_file, received_on, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'paid')",
            (inv["supplier_id"], inv["invoice_number"], inv["po"], amount,
             supplier["currency"], supplier["iban"], None, inv["received_on"]),
        )
        conn.execute(
            "INSERT INTO payments (invoice_id, supplier_id, iban, amount, currency, status,"
            " created_at, run_id) VALUES (?, ?, ?, ?, ?, 'executed', ?, 'history')",
            (cur.lastrowid, inv["supplier_id"], supplier["iban"], amount,
             supplier["currency"], inv["paid_on"]),
        )
    for inv in sd.EXPECTED_INVOICES:
        supplier = sd.SUPPLIER_BY_ID[inv["supplier_id"]]
        conn.execute(
            "INSERT INTO expected_invoices VALUES (?, ?, ?, ?, ?)",
            (inv["po"], inv["supplier_id"], inv["invoice_number"],
             float(sd.order_amount(sd.ORDER_BY_PO[inv["po"]])), supplier["currency"]),
        )
