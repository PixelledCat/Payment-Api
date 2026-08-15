"""SQLite persistence with AES-256-GCM at-rest encryption of private keys.

Mirrors src/services/cryptoService.js + src/database/dealsStore.js.
"""

import base64
import hashlib
import json
import os
import sqlite3
import threading
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    coin TEXT NOT NULL,
    address TEXT NOT NULL,
    amount REAL,
    label TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    secret TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    txids TEXT NOT NULL DEFAULT '[]',
    received REAL NOT NULL DEFAULT 0,
    confirmations INTEGER NOT NULL DEFAULT 0,
    rates TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_orders_address ON orders(address);
"""


class Store:
    def __init__(self, db_path, secret_key_hex):
        os.makedirs(os.path.dirname(os.path.abspath(db_path)) or ".", exist_ok=True)
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.conn.executescript(_SCHEMA)
        # migration: rates column added later
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(orders)")}
        if "rates" not in cols:
            self.conn.execute("ALTER TABLE orders ADD COLUMN rates TEXT NOT NULL DEFAULT '{}'")
        self.conn.commit()
        self.aes = AESGCM(hashlib.sha256(secret_key_hex.encode()).digest())

    def create_order(self, order_id, coin, address, amount, label, secret_json, rates_json="{}"):
        now = int(time.time())
        with self.lock:
            self.conn.execute(
                "INSERT INTO orders (id, coin, address, amount, label, secret, created_at, updated_at, rates)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (order_id, coin, address, amount, label, self._encrypt(secret_json), now, now, rates_json),
            )
            self.conn.commit()

    def get_order(self, order_id):
        with self.lock:
            row = self.conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return self._decrypt_row(row) if row else None

    def list_orders(self, status=None, label=None, address=None):
        sql = "SELECT * FROM orders"
        args = []
        conds = []
        if status:
            conds.append("status = ?")
            args.append(status)
        if label:
            conds.append("label = ?")
            args.append(label)
        if address:
            conds.append("address = ?")
            args.append(address)
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        with self.lock:
            rows = self.conn.execute(sql, args).fetchall()
        return [self._decrypt_row(r) for r in rows]

    def update_order(self, order_id, **fields):
        if not fields:
            return
        fields["updated_at"] = int(time.time())
        if "txids" in fields:
            fields["txids"] = json.dumps(fields["txids"])
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self.lock:
            self.conn.execute(f"UPDATE orders SET {cols} WHERE id = ?", (*fields.values(), order_id))
            self.conn.commit()

    def order_by_address(self, address):
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM orders WHERE address = ? ORDER BY created_at DESC LIMIT 1", (address,)
            ).fetchone()
        return self._decrypt_row(row) if row else None

    # --- at-rest encryption ---

    def _encrypt(self, plaintext):
        nonce = os.urandom(12)
        ct = self.aes.encrypt(nonce, plaintext.encode(), None)
        return base64.b64encode(nonce + ct).decode()

    def _decrypt(self, blob):
        raw = base64.b64decode(blob)
        return self.aes.decrypt(raw[:12], raw[12:], None).decode()

    def _decrypt_row(self, row):
        d = dict(row)
        d["secret"] = json.loads(self._decrypt(d["secret"]))
        d["txids"] = json.loads(d["txids"])
        d["rates"] = json.loads(d.get("rates") or "{}")
        return d
