"""Real network calls through the project's own source modules. Excluded by default; run with: pytest -m integration

About four requests in total. A generic client User-Agent is used on purpose (no personal contact details are sent).
"""
from datetime import date, timedelta

import pytest

from app import config
from app.sources import edgar, fred, yahoo

pytestmark = pytest.mark.integration
UA = config.DEFAULT_USER_AGENT


def test_yahoo_aapl_short_range_returns_bars_with_positive_prices():
    out = yahoo.fetch_daily("AAPL", date.today() - timedelta(days=45), UA)
    rows = out["rows"]
    assert len(rows) >= 10
    for d, o, h, l, c, a, v in rows:
        assert o > 0 and h > 0 and l > 0 and c > 0 and a > 0 and v >= 0
        assert l <= h
    dates = [r[0] for r in rows]
    assert dates == sorted(set(dates))
    assert out["url"].startswith("https://query1.finance.yahoo.com/v8/finance/chart/AAPL")
    assert len(out["sha256"]) == 64 and out["retrieved_at"]


def test_edgar_companyfacts_for_apple_has_net_income_facts():
    out = edgar.fetch_facts(320193, UA)
    ni = [r for r in out["facts"] if r["metric"] == "net_income"]
    assert len(ni) >= 20
    assert all(r["form"] in ("10-K", "10-Q") and r["filed"] and r["end"] for r in ni)
    assert any(r["val"] > 1e9 for r in ni)
    assert any(r["metric"] == "eps_diluted" for r in out["facts"])
    assert out["url"].endswith("CIK0000320193.json")


def test_edgar_submissions_for_apple_lists_aapl():
    out = edgar.fetch_submissions(320193, UA)
    assert "AAPL" in out["tickers"]
    assert out["latest_filed"] and out["latest_filed"] >= "2020-01-01"


def test_fred_dgs10_returns_rows():
    out = fred.fetch_series("DGS10", date.today() - timedelta(days=60))
    rows = out["rows"]
    assert len(rows) >= 10
    assert all(isinstance(d, str) and len(d) == 10 and 0 < v < 25 for d, v in rows)
    assert [r[0] for r in rows] == sorted(r[0] for r in rows)
