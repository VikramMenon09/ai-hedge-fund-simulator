"""Settings, default universe, FRED series catalogue and logging setup."""
from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BACKEND_DIR.parent
DATA_DIR = Path(os.environ["HEDGEFUND_DATA_DIR"]) if os.environ.get("HEDGEFUND_DATA_DIR") else BACKEND_DIR / "data"
DB_PATH = DATA_DIR / "hedgefund.sqlite"
LOG_PATH = DATA_DIR / "app.log"
VERSION = "0.1.0"

HOST = "127.0.0.1"
PORT = 8101
CORS_ORIGINS = ["http://localhost:5101", "http://127.0.0.1:5101"]
# Host-header allow-list (DNS-rebinding defence), exact "host:port" values, read per request by main.py. A test fixture can
# extend it without disabling it: monkeypatch.setattr(config, "ALLOWED_HOSTS", config.ALLOWED_HOSTS | {"testserver"}),
# or set HEDGEFUND_EXTRA_HOSTS=testserver before app.config is imported.
ALLOWED_HOSTS = frozenset({f"127.0.0.1:{PORT}", f"localhost:{PORT}"} | {
    h.strip().lower() for h in os.environ.get("HEDGEFUND_EXTRA_HOSTS", "").split(",") if h.strip()})

DEFAULT_USER_AGENT = "hedge-fund-sim/0.1 (research client)"
PRICE_START = "2010-01-01"
FRED_START = "2005-01-01"
BENCHMARK = "SPY"

DEFAULT_SETTINGS = {
    "initial_capital": 100000.0,
    "cost_bps": 5.0,
    "slippage_bps": 5.0,
    "rebalance": "monthly",
    "benchmark": BENCHMARK,
}

# ticker -> (name, 10-digit-capable CIK, sector). CIKs verified against the EDGAR
# submissions endpoint (`tickers` field, or company name where `tickers` is empty) on 2026-12-07
# and re-verified on every fundamentals ingest.
UNIVERSE = [
    ("AAPL", "Apple Inc.", 320193, "Technology"),
    ("MSFT", "Microsoft Corp.", 789019, "Technology"),
    ("GOOGL", "Alphabet Inc.", 1652044, "Communication Services"),
    ("AMZN", "Amazon.com Inc.", 1018724, "Consumer Discretionary"),
    ("NVDA", "NVIDIA Corp.", 1045810, "Technology"),
    ("META", "Meta Platforms Inc.", 1326801, "Communication Services"),
    ("JPM", "JPMorgan Chase & Co.", 19617, "Financials"),
    ("JNJ", "Johnson & Johnson", 200406, "Health Care"),
    ("XOM", "Exxon Mobil Corp.", 34088, "Energy"),
    ("PG", "Procter & Gamble Co.", 80424, "Consumer Staples"),
    ("KO", "Coca-Cola Co.", 21344, "Consumer Staples"),
    ("WMT", "Walmart Inc.", 104169, "Consumer Staples"),
    ("HD", "Home Depot Inc.", 354950, "Consumer Discretionary"),
    ("UNH", "UnitedHealth Group Inc.", 731766, "Health Care"),
    ("V", "Visa Inc.", 1403161, "Financials"),
    ("DIS", "Walt Disney Co.", 1744489, "Communication Services"),
    ("INTC", "Intel Corp.", 50863, "Technology"),
    ("CSCO", "Cisco Systems Inc.", 858877, "Technology"),
    ("PFE", "Pfizer Inc.", 78003, "Health Care"),
    ("BA", "Boeing Co.", 12927, "Industrials"),
]
BENCHMARK_ENTRY = ("SPY", "SPDR S&P 500 ETF Trust", None, "ETF (benchmark)")
CIK_MAP = {t: c for t, _, c, _ in UNIVERSE}

FRED_SERIES = {
    "DGS10": ("10-Year Treasury Constant Maturity Rate", "percent"),
    "DGS2": ("2-Year Treasury Constant Maturity Rate", "percent"),
    "DGS3MO": ("3-Month Treasury Constant Maturity Rate", "percent"),
    "T10Y2Y": ("10-Year minus 2-Year Treasury Constant Maturity Spread", "percent"),
    "FEDFUNDS": ("Effective Federal Funds Rate (monthly)", "percent"),
    "CPIAUCSL": ("Consumer Price Index for All Urban Consumers: All Items (monthly)", "index 1982-1984=100"),
    "UNRATE": ("Unemployment Rate (monthly)", "percent"),
    "VIXCLS": ("CBOE Volatility Index: VIX", "index"),
}


def load_env() -> None:
    """Minimal .env reader (no extra dependency). Real environment variables win."""
    for p in (PROJECT_DIR / ".env", BACKEND_DIR / ".env"):
        if not p.exists():
            continue
        for line in p.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip().strip('"').strip("'")
            if v:
                os.environ.setdefault(k.strip(), v)


def env(name: str) -> str | None:
    v = os.environ.get(name)
    return v if v else None


def key_status() -> dict:
    return {
        "alphavantage": bool(env("ALPHAVANTAGE_API_KEY")),
        "anthropic": bool(env("ANTHROPIC_API_KEY")),
        "fred": bool(env("FRED_API_KEY")),
    }


def setup_logging() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if getattr(root, "_hf_configured", False):
        return
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root.setLevel(logging.INFO)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    fh = logging.handlers.RotatingFileHandler(LOG_PATH, maxBytes=2_000_000, backupCount=2)
    fh.setFormatter(fmt)
    root.addHandler(sh)
    root.addHandler(fh)
    root._hf_configured = True  # type: ignore[attr-defined]
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
