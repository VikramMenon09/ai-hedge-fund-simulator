"""Tiny smoke test on synthetic data (no DB, no network). Run: .venv/bin/python smoke.py"""
import numpy as np

from app.engine.backtest import run_backtest
from app.engine.strategies import STRATEGIES

rng = np.random.default_rng(0)
dates = np.arange(np.datetime64("2010-01-01"), np.datetime64("2016-01-01"))
dates = dates[(dates.astype("datetime64[D]").astype(int) + 4) % 7 < 5]  # weekdays
n = len(dates)


def series(drift):
    px = 50 * np.exp(np.cumsum(rng.normal(drift, 0.01, n)))
    return {"dates": dates, "open": px * 0.999, "high": px * 1.01, "low": px * 0.99, "close": px, "adj_close": px, "volume": np.ones(n)}


prices = {t: series(d) for t, d in {"SPY": 0.0004, "A": 0.0005, "B": 0.0002, "C": 0.0}.items()}
macro = {"DGS3MO": {"dates": dates, "values": np.full(n, 2.0)}, "T10Y2Y": {"dates": dates, "values": np.sin(np.arange(n) / 200)}}
base = dict(tickers=["A", "B", "C"], start="2012-01-03", end="2015-06-30", initial_capital=100000, cost_bps=5,
            slippage_bps=5, rebalance="monthly", benchmark="SPY", params={})
for sid in STRATEGIES:
    if sid in ("value_ey", "ridge_ml"):
        continue  # need fundamentals
    r = run_backtest({**base, "strategy": sid}, prices, {}, macro)
    print(f"{sid:15s} ret={r['metrics']['total_return']:+.3f} sharpe={r['metrics']['sharpe']:+.2f} trades={r['metrics']['trades']}")
# no-look-ahead: truncating the end date must not change the equity curve over the common period
a = run_backtest({**base, "strategy": "momentum", "params": {"n": 2}}, prices, {}, macro)
b = run_backtest({**base, "strategy": "momentum", "params": {"n": 2}, "end": "2014-06-30"}, prices, {}, macro)
m = len(b["equity"])
assert a["equity"][:m] == b["equity"], "equity differs when future data is removed: look-ahead!"
bh = run_backtest({**base, "strategy": "buy_hold", "tickers": ["SPY"]}, prices, {}, macro)
assert np.allclose(bh["equity"], bh["benchmark_equity"], rtol=1e-9), "buy_hold(SPY) != benchmark"
print("smoke OK")
