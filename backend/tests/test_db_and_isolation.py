"""Storage layer on a temp file, plus guards that the suite can never touch the real database."""
import os
import sqlite3
from pathlib import Path

from app import config, db

REAL_DB = Path(__file__).resolve().parents[1] / "data" / "hedgefund.sqlite"


def test_suite_is_isolated_from_the_real_database(temp_db):
    assert config.DB_PATH != REAL_DB and REAL_DB.parent not in config.DB_PATH.parents
    assert os.environ["HEDGEFUND_DATA_DIR"] and Path(os.environ["HEDGEFUND_DATA_DIR"]) != REAL_DB.parent


def test_migrate_creates_schema_and_is_idempotent(temp_db):
    conn = db.connect()
    assert db.migrate(conn) == 1
    assert db.migrate(conn) == 1
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"tickers", "prices", "splits", "fundamentals", "macro", "macro_series", "backtests", "settings", "ingest_log",
            "schema_version"} <= tables
    assert conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 1
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    conn.close()
    assert temp_db.exists()


def test_seed_universe_is_idempotent_and_marks_one_benchmark(temp_db):
    conn = db.connect()
    db.migrate(conn)
    db.seed_universe(conn)
    db.seed_universe(conn)
    rows = conn.execute("SELECT ticker, is_benchmark, cik FROM tickers").fetchall()
    assert len(rows) == len(config.UNIVERSE) + 1
    assert [r["ticker"] for r in rows if r["is_benchmark"]] == ["SPY"]
    assert conn.execute("SELECT cik FROM tickers WHERE ticker='AAPL'").fetchone()[0] == 320193
    assert conn.execute("SELECT COUNT(*) FROM macro_series").fetchone()[0] == len(config.FRED_SERIES)
    conn.close()


def test_settings_defaults_and_round_trip(temp_db):
    conn = db.connect()
    db.migrate(conn)
    s = db.get_settings(conn)
    assert (s["initial_capital"], s["cost_bps"], s["slippage_bps"], s["rebalance"], s["benchmark"]) == (100000.0, 5.0, 5.0, "monthly", "SPY")
    db.save_settings(conn, {"cost_bps": 12.5, "rebalance": "daily"})
    s2 = db.get_settings(conn)
    assert s2["cost_bps"] == 12.5 and s2["rebalance"] == "daily" and s2["slippage_bps"] == 5.0
    conn.close()


def test_prices_primary_key_rejects_duplicates(temp_db):
    conn = db.connect()
    db.migrate(conn)
    conn.execute("INSERT INTO prices VALUES ('X','2020-01-01',1,1,1,1,1,1)")
    try:
        conn.execute("INSERT INTO prices VALUES ('X','2020-01-01',2,2,2,2,2,2)")
        raised = False
    except sqlite3.IntegrityError:
        raised = True
    assert raised
    conn.close()


def test_log_ingest_and_last_ok(temp_db):
    conn = db.connect()
    db.migrate(conn)
    db.log_ingest(conn, "j1", "src", "AAPL", "http://a", "2020-01-01T00:00:00Z", 10, "h", "ok", "full")
    db.log_ingest(conn, "j2", "src", "AAPL", None, "2020-01-02T00:00:00Z", 0, None, "error", "boom")
    db.log_ingest(conn, "j3", "src", "AAPL", "http://b", "2020-01-03T00:00:00Z", 5, "h2", "ok", "incremental")
    r = db.last_ok(conn, "src", "AAPL")
    assert r["url"] == "http://b" and r["retrieved_at"] == "2020-01-03T00:00:00Z"
    assert db.last_ok(conn, "src", "MSFT") is None
    conn.close()
