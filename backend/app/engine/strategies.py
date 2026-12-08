"""Strategy registry. Every strategy sees only a Ctx holding sliced COPIES of data up to and including t."""
from __future__ import annotations

import math
from datetime import date as _date

import numpy as np

from . import model
from .fundamentals import QuarterlyEPS

EDGAR_ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/"


class Ctx:
    """Read-only view for decision date t (slice index i). All arrays are copies of rows 0..i."""

    def __init__(self, i, dates, tickers, adj, close, has_bar, params, current_w, state, month_ends, is_month_end,
                 eps: dict, ciks: dict, macro: dict):
        self.i = i
        self.dates = dates  # list[str] copy, length i+1
        self.date = dates[i]
        self.tickers = tickers
        self.adj = adj
        self.close = close
        self.has_bar = has_bar
        self.params = params
        self.current_w = current_w
        self.state = state
        self.month_ends = month_ends
        self.is_month_end = is_month_end
        self._eps = eps
        self._ciks = ciks
        self._macro = macro

    def active(self) -> np.ndarray:
        return self.has_bar[-5:].any(axis=0) & np.isfinite(self.adj[-1])

    def ey(self, k: int, idx: int):
        """Earnings yield at slice index idx (<= i): split-consistent TTM EPS / close. -> (value|None, info)."""
        if idx > self.i:
            raise IndexError("look-ahead: requested index beyond decision date")
        q = self._eps.get(self.tickers[k])
        if q is None:
            return None, {"reason": "no fundamentals for this ticker"}
        t_ord = _date.fromisoformat(self.dates[idx]).toordinal()
        ttm, info = q.ttm(t_ord)
        px = self.close[idx, k]
        if ttm is None or not np.isfinite(px) or px <= 0:
            return None, info
        # facts are re-based to the latest split basis; so is Yahoo's `close`
        return float(ttm / px), info

    def macro_latest(self, sid: str):
        m = self._macro.get(sid)
        if m is None or len(m["dates"]) == 0:
            return None
        p = int(np.searchsorted(m["dates"], np.datetime64(self.date), side="left")) - 1  # observation dated < t
        if p < 0:
            return None
        return str(m["dates"][p]), float(m["values"][p])

    def edgar_source(self, ticker: str, info: dict) -> dict | None:
        cik = self._ciks.get(ticker)
        if not cik or not info.get("accn"):
            return None
        return {"name": f"SEC EDGAR filing {info['accn']} (filed {info['filed']})",
                "url": EDGAR_ARCHIVE.format(cik=int(cik), acc=info["accn"].replace("-", "")),
                "detail": f"TTM diluted EPS through period ending {info['period_end']}"}


def _out(K):
    return {"weights": np.zeros(K), "signals": [dict() for _ in range(K)], "reasons": [""] * K, "extra": {}, "src": [None] * K}


def _equal(mask: np.ndarray) -> np.ndarray:
    w = np.zeros(len(mask))
    if mask.any():
        w[mask] = 1.0 / mask.sum()
    return w


def _no_data(ctx, out, ok: np.ndarray, why: str):
    for k in range(len(ok)):
        if not ok[k]:
            out["reasons"][k] = why


# ------------------------------------------------------------------ strategies

def buy_hold(ctx):
    K = len(ctx.tickers)
    o, act = _out(K), ctx.active()
    o["weights"] = _equal(act)
    for k in range(K):
        o["reasons"][k] = "equal weight at start, never rebalanced" if act[k] else "no price on the start date; never bought"
    return o


def equal_weight(ctx):
    K = len(ctx.tickers)
    o, act = _out(K), ctx.active()
    o["weights"] = _equal(act)
    for k in range(K):
        o["reasons"][k] = "equal-weight target" if act[k] else "no recent price bar; not eligible"
    return o


def sma_cross(ctx):
    f, s = int(ctx.params["fast"]), int(ctx.params["slow"])
    K = len(ctx.tickers)
    o, act = _out(K), ctx.active()
    with np.errstate(all="ignore"):
        if len(ctx.adj) >= s:
            sf, ss = ctx.adj[-f:].mean(axis=0), ctx.adj[-s:].mean(axis=0)
        else:
            sf = ss = np.full(K, np.nan)
    ok = act & np.isfinite(sf) & np.isfinite(ss)
    hold = ok & (sf > ss)
    o["weights"] = _equal(hold)
    for k in range(K):
        if not ok[k]:
            o["reasons"][k] = f"needs {s} bars of history"
            continue
        o["signals"][k] = {"sma_fast": float(sf[k]), "sma_slow": float(ss[k]), "price": float(ctx.adj[-1, k])}
        o["reasons"][k] = (f"{f}-day SMA {sf[k]:.2f} {'above' if hold[k] else 'not above'} {s}-day SMA {ss[k]:.2f}"
                           + ("; hold" if hold[k] else "; stay out"))
    return o


def momentum(ctx):
    n = int(ctx.params["n"])
    K = len(ctx.tickers)
    o, act = _out(K), ctx.active()
    mom = np.full(K, np.nan)
    if len(ctx.adj) >= 253:
        with np.errstate(all="ignore"):
            mom = ctx.adj[-22] / ctx.adj[-253] - 1.0
    ok = act & np.isfinite(mom)
    order = [k for k in np.argsort(-np.where(ok, mom, -np.inf), kind="mergesort") if ok[k]]
    chosen = set(order[:n])
    w = np.zeros(K)
    for k in chosen:
        w[k] = 1.0 / len(chosen)
    o["weights"] = w
    rank = {k: r + 1 for r, k in enumerate(order)}
    for k in range(K):
        if not ok[k]:
            o["reasons"][k] = "needs 253 bars of history for 12-1 momentum"
            continue
        o["signals"][k] = {"momentum_12_1": float(mom[k]), "rank": float(rank[k])}
        o["reasons"][k] = (f"12-1 momentum {mom[k]:+.1%}, rank {rank[k]} of {len(order)}; "
                           + (f"in top {n}: hold" if k in chosen else f"outside top {n}"))
    return o


def mean_reversion(ctx):
    w_, entry = int(ctx.params["window"]), float(ctx.params["entry"])
    K = len(ctx.tickers)
    o, act = _out(K), ctx.active()
    z = np.full(K, np.nan)
    if len(ctx.adj) >= w_:
        win = ctx.adj[-w_:]
        with np.errstate(all="ignore"):
            sd = win.std(axis=0, ddof=1)
            z = np.where(sd > 0, (win[-1] - win.mean(axis=0)) / sd, np.nan)
    ok = act & np.isfinite(z)
    held = ctx.current_w > 1e-9
    hold = ok & ((z < -entry) | (held & (z <= 0)))
    o["weights"] = _equal(hold)
    enough = len(ctx.adj) >= w_
    for k in range(K):
        if not ok[k]:
            if not act[k]:
                o["reasons"][k] = "no recent price bar; not eligible"
            elif not enough:
                o["reasons"][k] = f"needs {w_} bars of history"
            else:
                o["reasons"][k] = f"signal undefined: zero price variance over the {w_}-day window (or missing prices)"
            continue
        o["signals"][k] = {"zscore": float(z[k])}
        if z[k] < -entry:
            o["reasons"][k] = f"{w_}-day z-score {z[k]:+.2f} below -{entry:g}: enter"
        elif held[k] and z[k] <= 0:
            o["reasons"][k] = f"z-score {z[k]:+.2f} not yet above 0: keep holding"
        elif held[k]:
            o["reasons"][k] = f"z-score {z[k]:+.2f} above 0: exit"
        else:
            o["reasons"][k] = f"z-score {z[k]:+.2f} not below -{entry:g}: no entry"
    return o


def low_vol(ctx):
    w_ = int(ctx.params["window"])
    K = len(ctx.tickers)
    o, act = _out(K), ctx.active()
    vol = np.full(K, np.nan)
    if len(ctx.adj) >= w_ + 1:
        win = ctx.adj[-(w_ + 1):]
        with np.errstate(all="ignore"):
            vol = (win[1:] / win[:-1] - 1.0).std(axis=0, ddof=1)
    ok = act & np.isfinite(vol) & (vol > 0)
    inv = np.where(ok, 1.0 / np.where(ok, vol, 1.0), 0.0)
    o["weights"] = inv / inv.sum() if inv.sum() > 0 else inv
    enough = len(ctx.adj) >= w_ + 1
    for k in range(K):
        if not ok[k]:
            if not act[k]:
                o["reasons"][k] = "no recent price bar; not eligible"
            elif not enough:
                o["reasons"][k] = f"needs {w_ + 1} bars of history"
            else:
                o["reasons"][k] = f"signal undefined: zero price variance over the {w_}-day window (or missing prices)"
            continue
        o["signals"][k] = {"daily_vol": float(vol[k]), "annualised_vol": float(vol[k] * np.sqrt(252))}
        o["reasons"][k] = f"{w_}-day volatility {vol[k] * np.sqrt(252):.1%} annualised; inverse-vol weight {o['weights'][k]:.1%}"
    return o


def value_ey(ctx):
    n = int(ctx.params["n"])
    K = len(ctx.tickers)
    o, act = _out(K), ctx.active()
    ey = np.full(K, np.nan)
    infos = [dict() for _ in range(K)]
    for k in range(K):
        if act[k]:
            v, infos[k] = ctx.ey(k, ctx.i)
            if v is not None:
                ey[k] = v
    ok = np.isfinite(ey)
    pos = ok & (ey > 0)
    order = [k for k in np.argsort(-np.where(pos, ey, -np.inf), kind="mergesort") if pos[k]]
    chosen = set(order[:n])
    w = np.zeros(K)
    for k in chosen:
        w[k] = 1.0 / len(chosen)
    o["weights"] = w
    rank = {k: r + 1 for r, k in enumerate(order)}
    for k in range(K):
        if not ok[k]:
            o["reasons"][k] = "skipped for value signal: " + infos[k].get("reason", "no TTM EPS available")
            continue
        o["signals"][k] = {"earnings_yield": float(ey[k]), "close": float(ctx.close[-1, k])}
        if ey[k] <= 0:
            o["reasons"][k] = f"earnings yield {ey[k]:+.2%} is not positive: excluded"
        else:
            o["signals"][k]["rank"] = float(rank[k])
            o["reasons"][k] = (f"TTM EPS / price = {ey[k]:.2%}, rank {rank[k]} of {len(order)}; "
                               + (f"in top {n}: hold" if k in chosen else f"outside top {n}"))
        s = ctx.edgar_source(ctx.tickers[k], infos[k])
        if s:
            o["src"][k] = [s]
    return o


def macro_regime(ctx):
    K = len(ctx.tickers)
    o, act = _out(K), ctx.active()
    obs = ctx.macro_latest("T10Y2Y")
    if obs is None:
        for k in range(K):
            o["reasons"][k] = "FRED T10Y2Y not available: staying in cash"
        o["extra"] = {"regime": "unknown"}
        return o
    d, v = obs
    on = v > 0
    o["weights"] = _equal(act) if on else np.zeros(K)
    src = {"name": "FRED T10Y2Y (10Y minus 2Y Treasury spread)", "url": "https://fred.stlouisfed.org/series/T10Y2Y",
           "detail": f"observation {d} = {v:+.2f}, usable from the next trading day"}
    for k in range(K):
        o["signals"][k] = {"T10Y2Y": v}
        o["reasons"][k] = (f"T10Y2Y {v:+.2f} (obs {d}) {'> 0: risk-on, equal weight' if on else '<= 0: risk-off, cash'}"
                           if act[k] else "no recent price bar; not eligible")
        o["src"][k] = [src]
    o["extra"] = {"regime": "risk_on" if on else "risk_off", "T10Y2Y": v, "observation_date": d}
    return o


def ridge_ml(ctx):
    o = model.ridge_decide(ctx)
    K = len(ctx.tickers)
    o["src"] = [None] * K
    for k in range(K):
        if o["signals"][k].get("earnings_yield") is not None:
            _, info = ctx.ey(k, ctx.i)
            s = ctx.edgar_source(ctx.tickers[k], info)
            if s:
                o["src"][k] = [s]
    return o


# ------------------------------------------------------------------ registry

def _p(name, typ, default, lo, hi, help_):
    return {"name": name, "type": typ, "default": default, "min": lo, "max": hi, "help": help_}


STRATEGIES = {
    "buy_hold": dict(name="Buy and hold", kind="rule", fn=buy_hold, uses=["prices"], once=True, params=[],
                     description="Equal weight at the start date across the chosen tickers, never rebalanced."),
    "equal_weight": dict(name="Equal weight", kind="rule", fn=equal_weight, uses=["prices"], params=[],
                         description="Equal weight across the chosen tickers, rebalanced on the schedule."),
    "sma_cross": dict(name="SMA crossover", kind="rule", fn=sma_cross, uses=["prices"], params=[
        _p("fast", "int", 50, 2, 200, "Fast simple moving average length (days)"),
        _p("slow", "int", 200, 5, 400, "Slow simple moving average length (days); must exceed fast")],
        description="Hold a ticker when its fast SMA is above its slow SMA; equal weight among held tickers."),
    "momentum": dict(name="12-1 momentum", kind="rule", fn=momentum, uses=["prices"], params=[
        _p("n", "int", 5, 1, 20, "Number of top-ranked tickers to hold")],
        description="Rank by return from t-252 to t-21 trading days and hold the top n, equal weight."),
    "mean_reversion": dict(name="Mean reversion", kind="rule", fn=mean_reversion, uses=["prices"], params=[
        _p("window", "int", 20, 5, 120, "Z-score lookback (days)"),
        _p("entry", "float", 1.0, 0.1, 4.0, "Enter when the z-score is below minus this value")],
        description="Hold tickers whose window-day price z-score is below -entry; exit once it is above 0."),
    "low_vol": dict(name="Low volatility", kind="rule", fn=low_vol, uses=["prices"], params=[
        _p("window", "int", 60, 10, 252, "Volatility lookback (days)")],
        description="Inverse-volatility weights over the window."),
    "value_ey": dict(name="Value (earnings yield)", kind="rule", fn=value_ey, uses=["prices", "fundamentals"], params=[
        _p("n", "int", 5, 1, 20, "Number of highest earnings-yield tickers to hold")],
        description="Rank by trailing-twelve-month diluted EPS (SEC EDGAR, point-in-time) divided by price; hold the top n with positive yield."),
    "macro_regime": dict(name="Macro regime", kind="rule", fn=macro_regime, uses=["prices", "macro"], params=[],
                         description="Risk-on (equal weight) when FRED T10Y2Y is above 0, otherwise cash."),
    "ridge_ml": dict(name="Ridge ML (walk-forward)", kind="model", fn=ridge_ml, uses=["prices", "fundamentals"],
                     month_end_only=True, params=[
        _p("n", "int", 5, 1, 20, "Number of top predicted tickers to hold"),
        _p("alpha", "float", 10.0, 0.01, 1000.0, "Ridge penalty")],
        description="Monthly walk-forward ridge regression on cross-sectional features (12-1 momentum, 1-month reversal, "
                    "63-day volatility, earnings yield); trained only on months whose forward return ended before the decision date."),
}


def list_strategies() -> list[dict]:
    return [{"id": k, "name": v["name"], "kind": v["kind"], "description": v["description"], "uses": v["uses"],
             "params": v["params"]} for k, v in STRATEGIES.items()]


def resolve_params(strategy: str, params: dict | None) -> dict:
    """Validate and fill defaults. Raises ValueError with a clear message."""
    if strategy not in STRATEGIES:
        raise ValueError(f"unknown strategy '{strategy}'")
    spec = {p["name"]: p for p in STRATEGIES[strategy]["params"]}
    params = dict(params or {})
    unknown = [k for k in params if k not in spec]
    if unknown:
        raise ValueError(f"unknown parameter(s) for {strategy}: {unknown}")
    out = {}
    for name, p in spec.items():
        v = params.get(name, p["default"])
        try:
            fv = float(v)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"parameter {name} must be a number")
        if not math.isfinite(fv):  # Infinity / 1e999 / NaN: a clear 422, never OverflowError -> 500 (F6)
            raise ValueError(f"parameter {name} must be a finite number")
        if p["type"] == "int":
            if fv != int(fv):
                raise ValueError(f"parameter {name} must be an integer")
            v = int(fv)
        else:
            v = fv
        if not (p["min"] <= v <= p["max"]):
            raise ValueError(f"parameter {name}={v} outside [{p['min']}, {p['max']}]")
        out[name] = v
    if strategy == "sma_cross" and out["fast"] >= out["slow"]:
        raise ValueError("sma_cross requires fast < slow")
    return out
