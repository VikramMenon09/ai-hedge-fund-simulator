"""Pure backtest simulator: run_backtest(config, prices, fundamentals, macro) -> result. No I/O.

Inputs
  config        dict: strategy, params, tickers, start, end, initial_capital, cost_bps, slippage_bps, rebalance, benchmark
  prices        {ticker: {dates: datetime64[D] sorted, open, high, low, close, adj_close, volume: float arrays}}
  fundamentals  {ticker: {cik, eps: [EDGAR EPS fact dicts], splits: [(iso_date, ratio)]}}
  macro         {series: {dates: datetime64[D], values: float array}}

Timing (ARCHITECTURE.md rules 1-11): decisions are made at the close of day t from copies of data <= t and executed at the
adjusted open of t+1; costs come out of cash; long-only; benchmark = buy and hold through the same executor.
"""
from __future__ import annotations

import hashlib
import json

import numpy as np

from . import metrics as M
from .fundamentals import QuarterlyEPS
from .strategies import STRATEGIES, Ctx, resolve_params

DISCLAIMER = ("Backtested results use historical data and simulated execution. They are not predictions and not "
              "investment advice. Past performance does not indicate future results.")


class BacktestError(ValueError):
    pass


# F5: bound on tickers x decision dates (each cell becomes a decision-log entry and possibly trades). 100,000 keeps the
# default universe (20 tickers + SPY = 21) with daily rebalancing over the full 2010-2026 history (~4,250 days, ~89k) working.
MAX_DECISION_CELLS = 100_000


def _ffill(a: np.ndarray, has: np.ndarray) -> np.ndarray:
    idx = np.maximum.accumulate(np.where(has, np.arange(len(a)), -1))
    return np.where(idx >= 0, a[np.maximum(idx, 0)], np.nan)


def _align(cal: np.ndarray, p: dict) -> dict:
    d = p["dates"]
    idx = np.searchsorted(d, cal)
    idc = np.minimum(idx, len(d) - 1)
    has = (idx < len(d)) & (d[idc] == cal)
    raw = {k: np.where(has, np.asarray(p[k], dtype=float)[idc], np.nan) for k in ("open", "close", "adj_close")}
    with np.errstate(all="ignore"):
        good = has & np.all([np.isfinite(v) & (v > 0) for v in raw.values()], axis=0)
        adj_open = np.where(good, raw["open"] * raw["adj_close"] / raw["close"], np.nan)
    return {"has": good, "adj_open": adj_open, "adj_close": _ffill(np.where(good, raw["adj_close"], np.nan), good),
            "close": _ffill(np.where(good, raw["close"], np.nan), good)}


def _flags(cal: np.ndarray) -> dict:
    d = cal.astype("datetime64[D]")
    n = len(d)
    week = (d.astype("int64") + 3) // 7
    month = d.astype("datetime64[M]")
    wk, mo = np.zeros(n, bool), np.zeros(n, bool)
    wk[:-1] = week[1:] != week[:-1]
    mo[:-1] = month[1:] != month[:-1]
    return {"daily": np.ones(n, bool), "weekly": wk, "monthly": mo}


def _execute(i, target, shares, cash, adj_open, adj_close, has_bar, c, date, trades, mask=None):
    """Trade towards `target` at day i's adjusted open, only for tickers in `mask` (default: all) that have a bar today.
    Returns (cash, unfilled): `unfilled` marks masked tickers that needed a trade but had no bar (carried forward, F2)."""
    tradable = has_bar[i] & np.isfinite(adj_open[i])
    px = np.where(tradable, adj_open[i], adj_close[i])
    pxz = np.where(np.isfinite(px), px, 0.0)
    val = shares * pxz
    E = cash + val.sum()
    delta = target * E - val
    thr = 1e-7 * E
    want = np.ones(len(target), bool) if mask is None else mask
    unfilled = want & ~tradable & (np.abs(delta) > thr)
    delta[~(tradable & want)] = 0.0
    sell = np.where(delta < -thr, np.minimum(-delta, val), 0.0)
    for k in np.nonzero(sell)[0]:
        full = sell[k] >= val[k] * (1 - 1e-12)
        sh = shares[k] if full else sell[k] / px[k]
        notional = sh * px[k]
        cost = notional * c
        shares[k] = 0.0 if full else shares[k] - sh
        cash += notional - cost
        trades.append({"date": date, "k": int(k), "side": "sell", "shares": float(sh), "price": float(px[k]),
                       "notional": float(notional), "cost": float(cost)})
    buy = np.where(delta > thr, delta, 0.0)
    B = buy.sum()
    if B > 0:
        f = min(1.0, cash / (B * (1 + c)) * (1 - 1e-12))
        for k in np.nonzero(buy)[0]:
            notional = buy[k] * f
            if notional <= 0:
                continue
            cost = notional * c
            sh = notional / px[k]
            shares[k] += sh
            cash -= notional + cost
            trades.append({"date": date, "k": int(k), "side": "buy", "shares": float(sh), "price": float(px[k]),
                           "notional": float(notional), "cost": float(cost)})
    return (max(cash, 0.0) if cash > -1e-6 else cash), unfilled


def _simulate(P, start_i, end_i, capital, c, decide, dates_str):
    """Engine rules 1 and 3 plus the F2 carry-forward: a target decided at the close of t is executed at the open of t+1;
    the part for a ticker with no bar that day stays pending and is retried (only for that ticker, with the SAME earlier
    target weight, at the adjusted open of the retry day) on its next bar, until filled or superseded by a newer decision."""
    adj_open, adj_close, has_bar = P["adj_open"], P["adj_close"], P["has"]
    K = adj_close.shape[1]
    shares, cash = np.zeros(K), float(capital)
    equity, cash_hist, trades = [], [], []
    pending = None          # (target, mask of tickers still to trade, decision index)
    delayed: list[dict] = []
    for i in range(start_i, end_i + 1):
        if pending is not None:
            tgt, mask, di = pending
            first = mask is None
            cash, unfilled = _execute(i, tgt, shares, cash, adj_open, adj_close, has_bar, c, dates_str[i], trades, mask)
            if not first:  # a retry day: the delayed tickers that had a bar today are now filled
                for k in np.nonzero(mask & ~unfilled)[0]:
                    delayed.append({"k": int(k), "decided": dates_str[di], "filled": dates_str[i], "superseded": False})
            pending = (tgt, unfilled, di) if unfilled.any() else None
        eq = cash + float(np.nansum(shares * adj_close[i]))
        equity.append(eq)
        cash_hist.append(cash)
        if i < end_i:
            new = decide(i, shares, cash, eq)
            if new is not None:
                if pending is not None:  # superseded before it could be filled
                    for k in np.nonzero(pending[1])[0]:
                        delayed.append({"k": int(k), "decided": dates_str[pending[2]], "filled": None, "superseded": True})
                pending = (new, None, i)
    if pending is not None and pending[1] is not None:
        for k in np.nonzero(pending[1])[0]:
            delayed.append({"k": int(k), "decided": dates_str[pending[2]], "filled": None, "superseded": False})
    return {"equity": np.array(equity), "cash": np.array(cash_hist), "shares": shares, "trades": trades, "delayed": delayed}


def _delay_warning(delayed: list[dict], tickers: list[str], limit: int = 20) -> str | None:
    if not delayed:
        return None
    parts = []
    for d in delayed[:limit]:
        t = tickers[d["k"]]
        if d["filled"]:
            parts.append(f"{t} decided {d['decided']} filled {d['filled']}")
        elif d["superseded"]:
            parts.append(f"{t} decided {d['decided']} superseded by a newer decision before a bar appeared")
        else:
            parts.append(f"{t} decided {d['decided']} never filled (no later bar in range)")
    more = f"; and {len(delayed) - limit} more" if len(delayed) > limit else ""
    return (f"{len(delayed)} order(s) could not execute on the day after the decision because the ticker had no bar; "
            f"they were carried forward to the ticker's next bar at the same target weight: " + "; ".join(parts) + more + ".")


def _sanitize(w: np.ndarray) -> np.ndarray:
    w = np.clip(np.nan_to_num(np.asarray(w, dtype=float), nan=0.0), 0.0, 1.0)
    s = w.sum()
    return w / s if s > 1.0 else w


def _r(v, nd=6):
    if v is None:
        return None
    v = float(v)
    return float(f"{v:.{nd}g}") if np.isfinite(v) else None


def _hash(cfg, tickers, prices, fundamentals, macro, uses, end_i64):
    h = hashlib.sha256()
    for t in sorted(set(tickers) | {cfg["benchmark"]}):
        p = prices[t]
        n = int(np.searchsorted(p["dates"].astype("datetime64[D]").astype("int64"), end_i64, side="right"))
        h.update(t.encode())
        h.update(p["dates"][:n].astype("datetime64[D]").astype("<i8").tobytes())
        for k in ("open", "close", "adj_close"):
            h.update(np.asarray(p[k][:n], dtype="<f8").tobytes())
    if "fundamentals" in uses:
        end_s = str(np.datetime64(int(end_i64), "D"))
        for t in sorted(tickers):
            f = fundamentals.get(t)
            if f:
                facts = sorted((x for x in f["eps"] if x["filed"] <= end_s), key=lambda x: (x["start"], x["end"], x["filed"]))
                h.update(json.dumps([facts, sorted(f.get("splits", []))], sort_keys=True).encode())
    for sid in sorted(macro):
        m = macro[sid]
        n = int(np.searchsorted(m["dates"].astype("datetime64[D]").astype("int64"), end_i64, side="right"))
        h.update(sid.encode())
        h.update(m["dates"][:n].astype("datetime64[D]").astype("<i8").tobytes())
        h.update(np.asarray(m["values"][:n], dtype="<f8").tobytes())
    return h.hexdigest()


def run_backtest(config: dict, prices: dict, fundamentals: dict, macro: dict) -> dict:
    cfg = dict(config)
    strat_id = cfg["strategy"]
    if strat_id not in STRATEGIES:
        raise BacktestError(f"unknown strategy '{strat_id}'")
    spec = STRATEGIES[strat_id]
    try:
        cfg["params"] = resolve_params(strat_id, cfg.get("params"))
    except ValueError as e:
        raise BacktestError(str(e))
    tickers = list(dict.fromkeys(cfg["tickers"]))
    bench = cfg["benchmark"]
    for t in set(tickers) | {bench}:
        if t not in prices or len(prices[t]["dates"]) == 0:
            raise BacktestError(f"no price data for {t}")
    c = (float(cfg["cost_bps"]) + float(cfg["slippage_bps"])) / 1e4
    uses = spec["uses"]

    cal_full = prices[bench]["dates"].astype("datetime64[D]")
    start64, end64 = np.datetime64(cfg["start"], "D"), np.datetime64(cfg["end"], "D")
    start_i = int(np.searchsorted(cal_full, start64, side="left"))
    end_i = int(np.searchsorted(cal_full, end64, side="right")) - 1
    if end_i - start_i + 1 < 30:
        raise BacktestError(f"fewer than 30 trading days in range ({max(0, end_i - start_i + 1)} found)")
    flags = _flags(cal_full)  # calendar structure only (needs the next date to know "last of week/month")
    sched = flags[cfg["rebalance"]][: end_i + 1]
    me_flag = flags["monthly"][: end_i + 1]
    me_all = np.nonzero(me_flag)[0]
    cal = cal_full[: end_i + 1]
    dates_str = [str(d) for d in cal]
    once_, me_only_ = bool(spec.get("once")), bool(spec.get("month_end_only"))
    later = sched[start_i + 1: end_i] & (me_flag[start_i + 1: end_i] if me_only_ else True)
    n_decisions = 1 if once_ else 1 + int(np.count_nonzero(later))
    cells = len(dict.fromkeys(cfg["tickers"])) * n_decisions
    if cells > MAX_DECISION_CELLS:
        raise BacktestError(f"result too large: {len(dict.fromkeys(cfg['tickers']))} tickers x {n_decisions} decision dates = "
                            f"{cells:,} exceeds the limit of {MAX_DECISION_CELLS:,}; use fewer tickers, a shorter range or a "
                            "weekly/monthly rebalance")

    A = {t: _align(cal, prices[t]) for t in set(tickers) | {bench}}
    stack = lambda key, ts: np.column_stack([A[t][key] for t in ts])
    P = {"adj_open": stack("adj_open", tickers), "adj_close": stack("adj_close", tickers), "has": stack("has", tickers),
         "close": stack("close", tickers)}
    PB = {"adj_open": stack("adj_open", [bench]), "adj_close": stack("adj_close", [bench]), "has": stack("has", [bench])}

    eps, ciks = {}, {}
    if "fundamentals" in uses:
        for t in tickers:
            f = fundamentals.get(t)
            if f and f.get("eps"):
                eps[t] = QuarterlyEPS(f["eps"], f.get("splits"))
                ciks[t] = f.get("cik")
    warnings: list[str] = []
    if "fundamentals" in uses:
        miss = [t for t in tickers if t not in eps]
        if miss:
            warnings.append(f"No usable EDGAR diluted-EPS facts for {', '.join(miss)}; these tickers are skipped for value signals.")

    K = len(tickers)
    state: dict = {}
    decision_log: list[dict] = []
    weights_log: list[dict] = []
    once, me_only = bool(spec.get("once")), bool(spec.get("month_end_only"))

    def decide(i, shares, cash, eq):
        first = i == start_i
        if once and not first:
            return None
        if not first and (not sched[i] or (me_only and not me_flag[i])):
            return None
        px = P["adj_close"][i]
        cur = np.where(np.isfinite(px), shares * np.nan_to_num(px), 0.0) / eq if eq > 0 else np.zeros(K)
        mac = {}
        if "macro" in uses:
            for sid, m in macro.items():
                p = int(np.searchsorted(m["dates"], cal[i], side="left"))
                mac[sid] = {"dates": m["dates"][:p].copy(), "values": np.asarray(m["values"][:p], dtype=float).copy()}
        ctx = Ctx(i, dates_str[: i + 1], list(tickers), P["adj_close"][: i + 1].copy(), P["close"][: i + 1].copy(),
                  P["has"][: i + 1].copy(), dict(cfg["params"]), cur.copy(), state, me_all[me_all <= i].copy(),
                  bool(me_flag[i]), eps, ciks, mac)
        out = spec["fn"](ctx)
        w = _sanitize(out["weights"])
        decs = []
        for k, t in enumerate(tickers):
            b, a = float(cur[k]), float(w[k])
            if b > 1e-4 and a > 1e-4 and abs(a - b) <= 0.05:
                action = "hold"  # still held; a small trim/top-up back to target is rebalancing drift, not a decision
            else:
                action = "buy" if a > b + 1e-4 else "sell" if a < b - 1e-4 else "hold" if a > 1e-9 else "skip"
            d = {"ticker": t, "action": action, "weight_before": _r(b), "weight_after": _r(a), "reason": out["reasons"][k],
                 "signals": {n: _r(v) for n, v in out["signals"][k].items()}}
            src = (out.get("src") or [None] * K)[k]
            if src:
                d["src"] = src
            decs.append(d)
        decision_log.append({"date": dates_str[i], "executed_on": dates_str[i + 1], "extra": out.get("extra", {}), "decisions": decs})
        weights_log.append({"date": dates_str[i], "weights": {t: _r(w[k]) for k, t in enumerate(tickers) if w[k] > 1e-9}})
        return w

    sim = _simulate(P, start_i, end_i, cfg["initial_capital"], c, decide, dates_str)
    bsim = _simulate(PB, start_i, end_i, cfg["initial_capital"], c,
                     lambda i, sh, ca, eq: np.array([1.0]) if i == start_i else None, dates_str)

    # --- risk-free: FRED DGS3MO, observation dated d usable from the next trading day (strictly before t)
    sd = dates_str[start_i: end_i + 1]
    n = end_i - start_i
    rf_m = macro.get("DGS3MO")
    if rf_m is not None and len(rf_m["dates"]):
        ps = np.searchsorted(rf_m["dates"], cal[start_i + 1: end_i + 1], side="left") - 1
        rf = np.where(ps >= 0, np.asarray(rf_m["values"], dtype=float)[np.maximum(ps, 0)], 0.0) / 100.0 / 252.0
        rf_note = "Risk-free rate: FRED DGS3MO (annual percent / 252 per day), lagged one trading day."
        rf_last = rf_m["dates"][-1].astype("datetime64[D]")
        stale_days = int(np.count_nonzero(cal[start_i + 1: end_i + 1] > rf_last + np.timedelta64(7, "D")))
        if stale_days:
            warnings.append(f"FRED DGS3MO ends {rf_last}; its last value is carried forward for the last {stale_days} "
                            "trading days of the backtest (re-run macro ingest to refresh).")
        if int(np.count_nonzero(ps < 0)):
            warnings.append(f"FRED DGS3MO starts {rf_m['dates'][0]}; the risk-free rate is 0 for "
                            f"{int(np.count_nonzero(ps < 0))} trading days before that.")
    else:
        rf = np.zeros(n)
        rf_note = "FRED DGS3MO unavailable: risk-free rate assumed 0 for Sharpe, Sortino and alpha."
        warnings.append(rf_note)
    days = int((cal[end_i] - cal[start_i]).astype(int))
    trades_named = [{**t, "ticker": tickers[t["k"]]} for t in sim["trades"]]
    metrics, bmetrics = M.full_metrics(sim["equity"], bsim["equity"], days, rf, trades_named, sd, rf_note)
    eq = sim["equity"]
    dd = eq / np.maximum.accumulate(eq) - 1.0

    dw = _delay_warning(sim["delayed"], tickers)
    if dw:
        warnings.append(dw)
    for k, t in enumerate(tickers):
        first_bar = np.nonzero(A[t]["has"])[0]
        if len(first_bar) == 0:
            warnings.append(f"{t} has no price bars in the backtest window.")
        elif first_bar[0] > start_i:
            warnings.append(f"{t} has no price data before {dates_str[first_bar[0]]}; not tradable earlier.")
    if me_only and cfg["rebalance"] != "monthly":
        warnings.append(f"{strat_id} only updates at month ends (and the start date) regardless of the '{cfg['rebalance']}' schedule.")
    if strat_id == "ridge_ml" and state.get("n_train_months", 0) < 24:
        warnings.append("Fewer than 24 training months were available at the last decision: the model held cash.")

    last_px = P["adj_close"][end_i]
    positions = []
    for k, t in enumerate(tickers):
        if sim["shares"][k] > 1e-12 and np.isfinite(last_px[k]):
            v = float(sim["shares"][k] * last_px[k])
            positions.append({"ticker": t, "shares": _r(sim["shares"][k], 8), "price": _r(last_px[k], 8), "value": round(v, 2),
                              "weight": _r(v / eq[-1])})
    model_out = None
    if strat_id == "ridge_ml":
        ics = state.get("ic", [])
        model_out = {"ic_by_month": [{"date": x["date"], "ic": _r(x["ic"])} for x in ics],
                     "mean_ic": _r(np.mean([x["ic"] for x in ics])) if ics else None,
                     "n_train_months": int(state.get("n_train_months", 0))}
    rnd = lambda a: [round(float(x), 4) for x in a]
    rounded_metrics = {k: (_r(v, 10) if isinstance(v, float) else v) for k, v in metrics.items()}
    rounded_bm = {k: (_r(v, 10) if isinstance(v, float) else v) for k, v in bmetrics.items()}
    return {
        "config": cfg, "data_hash": _hash(cfg, tickers, prices, fundamentals, macro, uses, int(end64.astype("int64"))),
        "label": "historical", "sources": [],
        "dates": sd, "equity": rnd(eq), "benchmark_equity": rnd(bsim["equity"]), "cash": rnd(sim["cash"]), "drawdown": [round(float(x), 6) for x in dd],
        "metrics": rounded_metrics, "benchmark_metrics": rounded_bm, "weights": weights_log,
        "trades": [{"date": t["date"], "ticker": t["ticker"], "side": t["side"], "shares": _r(t["shares"], 8), "price": _r(t["price"], 8),
                    "notional": round(t["notional"], 2), "cost": round(t["cost"], 4)} for t in trades_named],
        "positions": positions, "model": model_out, "warnings": warnings,
        "notes": ["Prices are split- and dividend-adjusted, so share counts are in adjusted-share units and dividends are "
                  "implicitly reinvested. Trades execute at the adjusted open of the day after the decision.",
                  "Survivorship/selection bias: the default universe is today's large companies, chosen with hindsight, so "
                  "results overstate what a real investor could have achieved in advance."],
        "disclaimer": DISCLAIMER, "decision_log": decision_log,
    }
