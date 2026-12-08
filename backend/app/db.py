"""SQLite storage: WAL, schema_version table, ordered migrations."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from . import config

MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        """
        CREATE TABLE tickers (
            ticker TEXT PRIMARY KEY, name TEXT, cik INTEGER, sector TEXT,
            is_benchmark INTEGER NOT NULL DEFAULT 0,
            cik_status TEXT, price_source TEXT NOT NULL DEFAULT 'yahoo',
            added_at TEXT NOT NULL
        );
        CREATE TABLE prices (
            ticker TEXT NOT NULL, date TEXT NOT NULL,
            open REAL, high REAL, low REAL, close REAL, adj_close REAL, volume REAL,
            PRIMARY KEY (ticker, date)
        ) WITHOUT ROWID;
        CREATE TABLE splits (
            ticker TEXT NOT NULL, date TEXT NOT NULL, numerator REAL, denominator REAL,
            PRIMARY KEY (ticker, date)
        );
        CREATE TABLE fundamentals (
            ticker TEXT NOT NULL, metric TEXT NOT NULL,
            period_start TEXT NOT NULL DEFAULT '', period_end TEXT NOT NULL,
            fiscal_year INTEGER, fiscal_period TEXT, form TEXT, filed TEXT NOT NULL,
            value REAL, unit TEXT, accession TEXT,
            PRIMARY KEY (ticker, metric, period_start, period_end)
        );
        CREATE INDEX idx_fund_ticker_filed ON fundamentals (ticker, filed);
        CREATE TABLE macro_series (id TEXT PRIMARY KEY, title TEXT, units TEXT);
        CREATE TABLE macro (
            series TEXT NOT NULL, date TEXT NOT NULL, value REAL NOT NULL,
            PRIMARY KEY (series, date)
        ) WITHOUT ROWID;
        CREATE TABLE backtests (
            id TEXT PRIMARY KEY, name TEXT, strategy TEXT, created_at TEXT NOT NULL,
            start TEXT, "end" TEXT, metrics_json TEXT, benchmark_metrics_json TEXT,
            result_blob BLOB NOT NULL, decisions_blob BLOB
        );
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE ingest_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, source TEXT, target TEXT,
            url TEXT, retrieved_at TEXT, rows INTEGER, sha256 TEXT,
            status TEXT, message TEXT, extra TEXT
        );
        CREATE INDEX idx_ingest_src ON ingest_log (source, target, id);
        """,
    ),
]


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect() -> sqlite3.Connection:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def migrate(conn: sqlite3.Connection) -> int:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
    cur = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()[0]
    for version, sql in MIGRATIONS:
        if version > cur:
            conn.executescript("BEGIN;" + sql + f"INSERT INTO schema_version VALUES ({version}, '{utcnow()}'); COMMIT;")
            cur = version
    return cur


def seed_universe(conn: sqlite3.Connection) -> None:
    now = utcnow()
    for t, name, cik, sector in config.UNIVERSE:
        conn.execute(
            "INSERT OR IGNORE INTO tickers (ticker,name,cik,sector,is_benchmark,added_at) VALUES (?,?,?,?,0,?)",
            (t, name, cik, sector, now),
        )
    t, name, cik, sector = config.BENCHMARK_ENTRY
    conn.execute(
        "INSERT OR IGNORE INTO tickers (ticker,name,cik,sector,is_benchmark,added_at) VALUES (?,?,?,?,1,?)",
        (t, name, cik, sector, now),
    )
    for sid, (title, units) in config.FRED_SERIES.items():
        conn.execute("INSERT OR IGNORE INTO macro_series (id,title,units) VALUES (?,?,?)", (sid, title, units))
    conn.commit()


def get_settings(conn: sqlite3.Connection) -> dict:
    out = dict(config.DEFAULT_SETTINGS)
    out["sec_user_agent"] = config.env("SEC_USER_AGENT") or config.DEFAULT_USER_AGENT
    for r in conn.execute("SELECT key, value FROM settings"):
        out[r["key"]] = json.loads(r["value"])
    return out


def save_settings(conn: sqlite3.Connection, values: dict) -> None:
    for k, v in values.items():
        conn.execute("INSERT OR REPLACE INTO settings (key,value) VALUES (?,?)", (k, json.dumps(v)))
    conn.commit()


def log_ingest(conn, job_id, source, target, url, retrieved_at, rows, sha256, status, message, extra=None) -> None:
    conn.execute(
        "INSERT INTO ingest_log (job_id,source,target,url,retrieved_at,rows,sha256,status,message,extra) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (job_id, source, target, url, retrieved_at, rows, sha256, status, message, json.dumps(extra) if extra else None),
    )
    conn.commit()


def last_ok(conn, source: str, target: str):
    return conn.execute(
        "SELECT url, retrieved_at FROM ingest_log WHERE source=? AND target=? AND status='ok' ORDER BY id DESC LIMIT 1",
        (source, target),
    ).fetchone()
