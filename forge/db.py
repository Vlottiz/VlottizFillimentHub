"""SQLite storage. Everything lives in one file you can copy to back up."""

from __future__ import annotations

import json
import functools
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS printers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '{}',
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS filaments (
    id INTEGER PRIMARY KEY,
    brand TEXT, name TEXT NOT NULL, material TEXT NOT NULL,
    colour_name TEXT, colour_hex TEXT,
    diameter REAL DEFAULT 1.75, weight_g REAL, price REAL, currency TEXT,
    purchased_on TEXT, store TEXT, url TEXT,
    spools INTEGER DEFAULT 1, spools_left INTEGER,
    notes TEXT, spec TEXT NOT NULL DEFAULT '{}',
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY,
    filament_id INTEGER REFERENCES filaments(id) ON DELETE SET NULL,
    printer_id INTEGER REFERENCES printers(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    material TEXT,
    inherits TEXT,
    settings TEXT NOT NULL DEFAULT '{}',
    sources TEXT NOT NULL DEFAULT '{}',
    notes TEXT NOT NULL DEFAULT '[]',
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS profile_versions (
    id INTEGER PRIMARY KEY,
    profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    settings TEXT NOT NULL, sources TEXT NOT NULL,
    reason TEXT, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS calibrations (
    id INTEGER PRIMARY KEY,
    profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    test TEXT NOT NULL, inputs TEXT NOT NULL DEFAULT '{}',
    setting TEXT, old_value TEXT, new_value TEXT,
    applied INTEGER DEFAULT 0, notes TEXT,
    photos TEXT NOT NULL DEFAULT '[]',
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS exports (
    id INTEGER PRIMARY KEY,
    profile_id INTEGER REFERENCES profiles(id) ON DELETE SET NULL,
    preset_name TEXT, content TEXT NOT NULL,
    target TEXT, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS troubleshoots (
    id INTEGER PRIMARY KEY,
    profile_id INTEGER REFERENCES profiles(id) ON DELETE CASCADE,
    trial_profile_id INTEGER REFERENCES profiles(id) ON DELETE SET NULL,
    description TEXT,
    photos TEXT NOT NULL DEFAULT '[]',
    diagnosis TEXT NOT NULL DEFAULT '{}',
    changes TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'diagnosed',
    created REAL NOT NULL,
    updated REAL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS spools (
    id INTEGER PRIMARY KEY,
    profile_id INTEGER REFERENCES profiles(id) ON DELETE SET NULL,
    filament_id INTEGER REFERENCES filaments(id) ON DELETE SET NULL,
    number INTEGER NOT NULL DEFAULT 1,
    net_g REAL, tare_g REAL, remaining_g REAL,
    status TEXT NOT NULL DEFAULT 'active',
    notes TEXT,
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (
    id INTEGER PRIMARY KEY,
    spool_id INTEGER REFERENCES spools(id) ON DELETE SET NULL,
    profile_id INTEGER REFERENCES profiles(id) ON DELETE SET NULL,
    printer_id INTEGER REFERENCES printers(id) ON DELETE SET NULL,
    slot INTEGER,
    kind TEXT NOT NULL DEFAULT 'print',
    job TEXT,
    grams REAL NOT NULL DEFAULT 0,
    counted_g REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'counted',
    data TEXT NOT NULL DEFAULT '{}',
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS dry_log (
    id INTEGER PRIMARY KEY,
    spool_id INTEGER NOT NULL REFERENCES spools(id) ON DELETE CASCADE,
    temp_c REAL, hours REAL, notes TEXT,
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    message TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '{}',
    seen INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS fan_log (
    printer_id INTEGER NOT NULL REFERENCES printers(id) ON DELETE CASCADE,
    at INTEGER NOT NULL,
    driver REAL, chamber REAL, fan REAL, rpm REAL,
    PRIMARY KEY (printer_id, at)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS friends (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    their_id TEXT,
    topic TEXT NOT NULL UNIQUE,
    key TEXT NOT NULL,
    relay TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'waiting',
    data TEXT NOT NULL DEFAULT '{}',
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS shares (
    id INTEGER PRIMARY KEY,
    friend_id INTEGER NOT NULL REFERENCES friends(id) ON DELETE CASCADE,
    direction TEXT NOT NULL,
    msg_id TEXT NOT NULL,
    profile_id INTEGER REFERENCES profiles(id) ON DELETE SET NULL,
    name TEXT,
    data TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL,
    sent_at REAL,
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS orca_snapshots (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL, name TEXT, content TEXT NOT NULL,
    created REAL NOT NULL
);
"""

def _locked(fn):
    """The app serves requests on several threads but shares one connection: take turns."""
    @functools.wraps(fn)
    def wrapper(self, *a, **kw):
        with self.lock:
            return fn(self, *a, **kw)
    return wrapper


JSON_COLS = {"data", "spec", "settings", "sources", "notes", "inputs", "photos", "diagnosis", "changes", "walls", "high_flow"}


def new_spool_uid() -> str:
    """8 characters, no look-alikes (0/O, 1/I/L): short enough for a small QR code or an RFID tag."""
    import secrets
    alphabet = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
    return "".join(secrets.choice(alphabet) for _ in range(8))


class DB:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        """Add columns that newer versions need to databases made by older ones."""
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(profiles)")}
        if "trial_of" not in cols:
            self.conn.execute("ALTER TABLE profiles ADD COLUMN trial_of INTEGER")
        if "walls" not in cols:
            self.conn.execute("ALTER TABLE profiles ADD COLUMN walls TEXT NOT NULL DEFAULT '{}'")
        if "shared_from" not in cols:  # a friend's filament: their username
            self.conn.execute("ALTER TABLE profiles ADD COLUMN shared_from TEXT")
        if "high_flow" not in cols:  # the profile's values for a high-flow hotend
            self.conn.execute("ALTER TABLE profiles ADD COLUMN high_flow TEXT NOT NULL DEFAULT '{}'")
        scols = {r[1] for r in self.conn.execute("PRAGMA table_info(spools)")}
        if "price" not in scols:
            self.conn.execute("ALTER TABLE spools ADD COLUMN price REAL")
        if "opened" not in scols:
            self.conn.execute("ALTER TABLE spools ADD COLUMN opened REAL")
        if "uid" not in scols:  # a permanent id for the spool's tag (QR now, RFID/NFC later)
            self.conn.execute("ALTER TABLE spools ADD COLUMN uid TEXT")
        for (sid,) in self.conn.execute("SELECT id FROM spools WHERE uid IS NULL").fetchall():
            self.conn.execute("UPDATE spools SET uid = ? WHERE id = ?", (new_spool_uid(), sid))
        self.conn.commit()

    # -- generic helpers -------------------------------------------------
    @staticmethod
    def _row(row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        out = dict(row)
        for k in JSON_COLS & out.keys():
            # filaments.notes is plain text; profiles.notes is a JSON list
            if out[k] is None:
                continue
            try:
                out[k] = json.loads(out[k])
            except (TypeError, ValueError):
                pass
        return out

    @_locked
    def all(self, sql: str, args=()) -> list[dict]:
        return [self._row(r) for r in self.conn.execute(sql, args).fetchall()]

    @_locked
    def one(self, sql: str, args=()) -> dict | None:
        return self._row(self.conn.execute(sql, args).fetchone())

    @_locked
    def insert(self, table: str, values: dict) -> int:
        values = {k: (json.dumps(v) if k in JSON_COLS and not isinstance(v, str) else v)
                  for k, v in values.items()}
        values.setdefault("created", time.time())
        cols = ", ".join(values)
        qs = ", ".join("?" for _ in values)
        cur = self.conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({qs})", list(values.values()))
        self.conn.commit()
        return cur.lastrowid

    @_locked
    def update(self, table: str, row_id: int, values: dict) -> None:
        if not values:
            return
        values = {k: (json.dumps(v) if k in JSON_COLS and not isinstance(v, str) else v)
                  for k, v in values.items()}
        sets = ", ".join(f"{k} = ?" for k in values)
        self.conn.execute(f"UPDATE {table} SET {sets} WHERE id = ?", [*values.values(), row_id])
        self.conn.commit()

    @_locked
    def prune_snapshots(self, keep: int = 10, days: float = 30) -> int:
        """Orca snapshots: keep the newest `keep` of each preset file, and everything from the last `days` days."""
        cur = self.conn.execute("""
            DELETE FROM orca_snapshots WHERE created < ? AND id NOT IN (
                SELECT s2.id FROM orca_snapshots s2 WHERE s2.path = orca_snapshots.path ORDER BY s2.id DESC LIMIT ?)""",
            (time.time() - days * 86400, keep))
        self.conn.commit()
        return cur.rowcount

    @_locked
    def log_fans(self, rows: list[tuple], keep_days: float) -> None:
        """Driver fan readings, one row a minute: (printer id, time, driver °C, chamber °C, fan %, rpm)."""
        have = {r[0] for r in self.conn.execute("SELECT id FROM printers")}
        self.conn.executemany("INSERT OR REPLACE INTO fan_log VALUES (?, ?, ?, ?, ?, ?)", [r for r in rows if r[0] in have])
        self.conn.execute("DELETE FROM fan_log WHERE at < ?", (time.time() - keep_days * 86400,))
        self.conn.commit()

    @_locked
    def fan_rows(self, printer_id: int, start: float, end: float) -> list[tuple]:
        return [tuple(r) for r in self.conn.execute(
            "SELECT at + 30, driver, chamber, fan, rpm FROM fan_log WHERE printer_id = ? AND at >= ? AND at + 30 < ? ORDER BY at",
            (printer_id, start - 60, end))]

    @_locked
    def delete(self, table: str, row_id: int) -> None:
        self.conn.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))
        self.conn.commit()

    # -- app settings (JSON values) ---------------------------------------
    @_locked
    def get_setting(self, key: str, default=None):
        row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    @_locked
    def set_setting(self, key: str, value) -> None:
        self.conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                          "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, json.dumps(value)))
        self.conn.commit()

    # -- profiles with history -------------------------------------------
    @_locked
    def save_profile_version(self, profile_id: int, reason: str) -> None:
        p = self.one("SELECT settings, sources FROM profiles WHERE id = ?", (profile_id,))
        if p:
            self.insert("profile_versions", {
                "profile_id": profile_id, "settings": p["settings"],
                "sources": p["sources"], "reason": reason,
            })

    def set_profile_settings(self, profile_id: int, settings: dict, sources: dict, reason: str) -> None:
        self.update("profiles", profile_id, {
            "settings": settings, "sources": sources, "updated": time.time(),
        })
        self.save_profile_version(profile_id, reason)
