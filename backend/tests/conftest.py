"""Test isolation.

HEDGEFUND_DATA_DIR must be set BEFORE `app.config` is first imported, because config computes DATA_DIR / DB_PATH
(and main.py opens app.log there) at import time. Without this, importing the app would touch the real
backend/data directory that the live server uses.
"""
import os
import tempfile

_IMPORT_TIME_DIR = tempfile.mkdtemp(prefix="hf-tests-import-")
os.environ["HEDGEFUND_DATA_DIR"] = _IMPORT_TIME_DIR

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from helpers import weekdays, quarterly_facts  # noqa: E402


@pytest.fixture(autouse=True)
def no_api_keys(monkeypatch):
    """main.py loads .env at import; make sure no test can ever reach a keyed external API."""
    for k in ("ANTHROPIC_API_KEY", "ALPHAVANTAGE_API_KEY", "FRED_API_KEY"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "hedgefund.sqlite")
    return config.DB_PATH


# Real allow-listed Host (config.ALLOWED_HOSTS); the guard is exercised, never disabled.
BASE_URL = "http://127.0.0.1:8101"

MARKET_DATES = weekdays("2019-09-02", 200)


def seed_market(conn):
    """Small synthetic market: SPY, AAPL, MSFT prices, DGS3MO + T10Y2Y, EPS facts for AAPL and MSFT."""
    rng = np.random.default_rng(7)
    rows = []
    for t, drift in (("SPY", 0.0004), ("AAPL", 0.0007), ("MSFT", 0.0003)):
        px = 100.0
        for d in MARKET_DATES:
            px *= float(np.exp(rng.normal(drift, 0.01)))
            rows.append((t, str(d), px * 0.999, px * 1.01, px * 0.99, px, px, 1e6))
    conn.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?,?,?)", rows)
    conn.executemany("INSERT INTO macro VALUES (?,?,?)",
                     [("DGS3MO", str(d), 1.5) for d in MARKET_DATES] +
                     [("T10Y2Y", str(d), 0.5 if i < 100 else -0.5) for i, d in enumerate(MARKET_DATES)])
    for t, base in (("AAPL", 1.0), ("MSFT", 2.0)):
        for f in quarterly_facts(2018, 8, base, lag_days=40):
            conn.execute("INSERT INTO fundamentals VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         (t, "eps_diluted", f["start"], f["end"], int(f["end"][:4]), "Q", f["form"], f["filed"], f["val"],
                          "USD/shares", f"0000{t == 'AAPL' and 320193 or 789019}-{f['end'][2:4]}-{f['end'][5:7]}{f['end'][8:10]}"))
    conn.commit()


@pytest.fixture
def api(temp_db, monkeypatch):
    """TestClient against a temp DB with synthetic data. The startup ingest is stubbed (never any network)."""
    from fastapi.testclient import TestClient
    from app import db, ingest, main
    calls = []
    monkeypatch.setattr(ingest, "start_job", lambda *a, **k: calls.append((a, k)) or "stub")
    main._hits.clear()
    conn = db.connect()
    db.migrate(conn)
    db.seed_universe(conn)
    seed_market(conn)
    conn.close()
    with TestClient(main.app, base_url=BASE_URL) as c:
        c.ingest_calls = calls
        yield c
    main._hits.clear()


@pytest.fixture
def empty_api(temp_db, monkeypatch):
    """TestClient against a brand-new empty DB (no prices)."""
    from fastapi.testclient import TestClient
    from app import ingest, main
    calls = []
    monkeypatch.setattr(ingest, "start_job", lambda *a, **k: calls.append((a, k)) or "stub")
    main._hits.clear()
    with TestClient(main.app, base_url=BASE_URL) as c:
        c.ingest_calls = calls
        yield c
    main._hits.clear()
