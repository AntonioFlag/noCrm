"""Correspondance tiers Dolivold <-> lead noCRM, et curseur de synchro (SQLite)."""

import os
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS thirdparty_map (
    socid      INTEGER PRIMARY KEY,
    lead_id    INTEGER NOT NULL,
    data_hash  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(SCHEMA)

    def get(self, socid: int) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM thirdparty_map WHERE socid=?", (socid,)).fetchone()
        return dict(row) if row else None

    def upsert(self, socid: int, lead_id: int, data_hash: str) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO thirdparty_map(socid, lead_id, data_hash) VALUES (?,?,?)"
                " ON CONFLICT(socid) DO UPDATE SET lead_id=excluded.lead_id, data_hash=excluded.data_hash",
                (socid, lead_id, data_hash),
            )

    def delete(self, socid: int) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM thirdparty_map WHERE socid=?", (socid,))

    def get_kv(self, k: str) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return row[0] if row else None

    def set_kv(self, k: str, v: str) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT INTO kv(k, v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
