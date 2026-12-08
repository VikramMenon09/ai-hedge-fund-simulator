"""Synthetic data builders shared by the engine tests. No I/O, no network."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np

from app.engine.strategies import Ctx, resolve_params


def weekdays(start: str, n: int, skip=()) -> np.ndarray:
    """n consecutive Mon-Fri dates from `start`, skipping any ISO dates in `skip` (holidays)."""
    d = date.fromisoformat(start)
    skipset = {date.fromisoformat(s) for s in skip}
    out = []
    while len(out) < n:
        if d.weekday() < 5 and d not in skipset:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return np.array(out, dtype="datetime64[D]")


def bars(dates, close, open_=None, adj_factor=1.0) -> dict:
    """One ticker's price dict. adj_close = close * adj_factor (scalar or array); open defaults to close."""
    close = np.asarray(close, dtype=float)
    open_ = close.copy() if open_ is None else np.asarray(open_, dtype=float)
    return {"dates": np.asarray(dates, dtype="datetime64[D]"), "open": open_, "high": np.maximum(open_, close) * 1.01,
            "low": np.minimum(open_, close) * 0.99, "close": close, "adj_close": close * adj_factor,
            "volume": np.full(len(close), 1e6)}


def random_prices(dates, tickers, seed=0, drifts=None, vol=0.012, start_px=100.0) -> dict:
    """Geometric random walks; adj_close differs from close by a slow ramp (like dividend adjustment); open is noisy."""
    rng = np.random.default_rng(seed)
    n = len(dates)
    out = {}
    for j, t in enumerate(tickers):
        drift = (drifts or {}).get(t, 0.0003 * (j % 4))
        close = start_px * (1 + j * 0.1) * np.exp(np.cumsum(rng.normal(drift, vol, n)))
        open_ = close * (1 + rng.uniform(-0.006, 0.006, n))
        factor = np.linspace(0.85 + 0.01 * j, 1.0, n)
        out[t] = bars(dates, close, open_, factor)
    return out


def cfg(**over) -> dict:
    base = dict(strategy="equal_weight", params={}, tickers=["A", "B"], start="2020-01-06", end="2020-03-31",
                initial_capital=100000, cost_bps=5, slippage_bps=5, rebalance="monthly", benchmark="SPY")
    base.update(over)
    return base


def macro_series(dates, values) -> dict:
    return {"dates": np.asarray(dates, dtype="datetime64[D]"), "values": np.asarray(values, dtype=float)}


_Q = [("01-01", "03-31"), ("04-01", "06-30"), ("07-01", "09-30"), ("10-01", "12-31")]


def quarterly_facts(first_year: int, n_quarters: int, val=1.0, lag_days: int = 40, filed_override=None) -> list[dict]:
    """Direct 3-month diluted-EPS facts (form 10-Q), one per quarter. `val` is a number or f(index)->number.
    filed = period_end + lag_days unless filed_override maps index -> ISO date."""
    out = []
    for q in range(n_quarters):
        y = first_year + q // 4
        s, e = _Q[q % 4]
        end = f"{y}-{e}"
        filed = (filed_override or {}).get(q) or (date.fromisoformat(end) + timedelta(days=lag_days)).isoformat()
        out.append({"form": "10-Q", "start": f"{y}-{s}", "end": end, "filed": filed,
                    "val": float(val(q) if callable(val) else val), "accn": f"acc-{q}"})
    return out


def make_ctx(adj, tickers, params=None, strategy=None, close=None, has_bar=None, current_w=None, dates=None,
             eps=None, ciks=None, macro=None, state=None, month_ends=None, is_month_end=False) -> Ctx:
    adj = np.asarray(adj, dtype=float)
    T, K = adj.shape
    if strategy is not None:
        params = resolve_params(strategy, params)
    dates = [str(d) for d in (dates if dates is not None else weekdays("2015-01-05", T))]
    assert len(dates) == T
    close = adj if close is None else np.asarray(close, dtype=float)
    has = np.isfinite(adj) if has_bar is None else np.asarray(has_bar, dtype=bool)
    cw = np.zeros(K) if current_w is None else np.asarray(current_w, dtype=float)
    return Ctx(T - 1, dates, list(tickers), adj.copy(), close.copy(), has.copy(), dict(params or {}), cw, state if state is not None else {},
               np.asarray(month_ends if month_ends is not None else [], dtype=int), is_month_end, eps or {}, ciks or {}, macro or {})


def weights_by_date(res) -> dict:
    return {w["date"]: w["weights"] for w in res["weights"]}
