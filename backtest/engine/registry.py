"""Results registry — SQLite, one row per run, config-hash dedup (house rule 6)."""

import sqlite3

from .data import RESULTS_DIR

DB_PATH = RESULTS_DIR / "registry.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  name TEXT NOT NULL,
  config_hash TEXT NOT NULL UNIQUE,
  config_json TEXT NOT NULL,
  universe TEXT, timeframe INTEGER, exit_type TEXT, costs_route TEXT,
  slippage_bp REAL, purpose TEXT,
  trades INTEGER, net_bps REAL, pf REAL, tstat REAL, total_net REAL,
  max_dd REAL, win_rate REAL, oos_net_bps REAL,
  validated INTEGER DEFAULT 0,
  run_dir TEXT, data_stamp TEXT
);
"""


def _conn():
    db = sqlite3.connect(DB_PATH)
    db.execute(SCHEMA)
    return db


def find(config_hash):
    with _conn() as db:
        row = db.execute(
            "SELECT id, ts, name, run_dir FROM runs WHERE config_hash=?", (config_hash,)
        ).fetchone()
    return row


def insert(row: dict):
    """Record a run. A forced re-run of the same config updates its row in
    place, so the run id stays stable for `bt runs show/compare`."""
    cols = ",".join(row)
    updates = ",".join(f"{c}=excluded.{c}" for c in row if c != "config_hash")
    with _conn() as db:
        db.execute(
            f"INSERT INTO runs ({cols}) VALUES ({','.join('?' * len(row))}) "
            f"ON CONFLICT(config_hash) DO UPDATE SET {updates}",
            list(row.values()),
        )


def list_runs(limit=50):
    with _conn() as db:
        return db.execute(
            "SELECT id, ts, name, trades, net_bps, pf, tstat, oos_net_bps, validated, "
            "config_hash FROM runs ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()


def search(term):
    with _conn() as db:
        return db.execute(
            "SELECT id, ts, name, trades, net_bps, pf, validated FROM runs "
            "WHERE name LIKE ? OR config_json LIKE ? ORDER BY id DESC",
            (f"%{term}%", f"%{term}%"),
        ).fetchall()


def get(run_id):
    with _conn() as db:
        db.row_factory = sqlite3.Row
        return db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
