"""Performance metrics (engine rule 10)."""
from __future__ import annotations

import numpy as np

TRADING_DAYS = 252


def daily_returns(equity: np.ndarray) -> np.ndarray:
    return equity[1:] / equity[:-1] - 1.0


def max_drawdown(equity: np.ndarray) -> tuple[float, int]:
    dd = equity / np.maximum.accumulate(equity) - 1.0
    k = int(np.argmin(dd))
    return float(dd[k]), k


def cagr(equity: np.ndarray, days: int) -> float:
    if days <= 0 or equity[0] <= 0 or equity[-1] <= 0:
        return 0.0
    return float((equity[-1] / equity[0]) ** (365.25 / days) - 1.0)


def _std(x: np.ndarray) -> float:
    return float(np.std(x, ddof=1)) if len(x) > 1 else 0.0


def sharpe(r: np.ndarray, rf: np.ndarray) -> float:
    s = _std(r)
    return float(np.mean(r - rf) / s * np.sqrt(TRADING_DAYS)) if s > 0 else 0.0


def core_metrics(equity: np.ndarray, days: int, rf: np.ndarray) -> dict:
    r = daily_returns(equity)
    mdd, k = max_drawdown(equity)
    return {
        "total_return": float(equity[-1] / equity[0] - 1.0),
        "cagr": cagr(equity, days),
        "volatility": float(_std(r) * np.sqrt(TRADING_DAYS)),
        "sharpe": sharpe(r, rf),
        "max_drawdown": mdd,
        "_mdd_idx": k,
    }


def full_metrics(equity, bench, days, rf, trades, dates_str, risk_free_note) -> tuple[dict, dict]:
    m = core_metrics(equity, days, rf)
    r, rb = daily_returns(equity), daily_returns(bench)
    ex = r - rf
    down = np.minimum(ex, 0.0)
    dd_std = float(np.sqrt(np.mean(down ** 2))) if len(down) else 0.0
    sortino = float(np.mean(ex) / dd_std * np.sqrt(TRADING_DAYS)) if dd_std > 0 else 0.0
    exb = rb - rf
    var_b = float(np.var(exb, ddof=1)) if len(exb) > 1 else 0.0
    beta = float(np.cov(ex, exb, ddof=1)[0, 1] / var_b) if var_b > 0 else 0.0
    alpha = float((np.mean(ex) - beta * np.mean(exb)) * TRADING_DAYS)
    years = max(days / 365.25, 1e-9)
    traded = float(sum(abs(t["notional"]) for t in trades))
    turnover = traded / float(np.mean(equity)) / years
    mdd_idx = m.pop("_mdd_idx")
    m.update({
        "sortino": sortino, "max_drawdown_date": dates_str[mdd_idx], "turnover": float(turnover),
        "trades": len(trades), "total_costs": float(sum(t["cost"] for t in trades)),
        "alpha": alpha, "beta": beta, "final_equity": float(equity[-1]), "risk_free_note": risk_free_note,
    })
    bm = core_metrics(bench, days, rf)
    bm.pop("_mdd_idx")
    return m, bm
