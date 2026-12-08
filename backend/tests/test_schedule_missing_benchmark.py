"""Engine rules 8 (rebalance schedule), 1 (missing bars) and 9 (benchmark)."""
from datetime import date

import numpy as np
import pytest

from app.engine.backtest import BacktestError, run_backtest
from helpers import bars, cfg, random_prices, weekdays

HOLIDAYS = ["2020-04-10", "2020-04-30"]        # Good Friday (a Friday) and a month-end Thursday are non-trading days here


def _cal():
    return weekdays("2020-03-02", 80, skip=HOLIDAYS)


def _decision_dates(schedule, start, end):
    dates = _cal()
    prices = {t: bars(dates, np.full(len(dates), 100.0)) for t in ("A", "B", "SPY")}
    res = run_backtest(cfg(strategy="equal_weight", tickers=["A", "B"], start=start, end=end, rebalance=schedule), prices, {}, {})
    return [w["date"] for w in res["weights"]], [str(d) for d in dates], res


def _expected(schedule, cal, start, end):
    out = [start]
    for k in range(len(cal) - 1):
        d, nxt = date.fromisoformat(cal[k]), date.fromisoformat(cal[k + 1])
        flag = {"daily": True, "weekly": d.isocalendar()[:2] != nxt.isocalendar()[:2], "monthly": (d.year, d.month) != (nxt.year, nxt.month)}[schedule]
        if flag and start < cal[k] < end:                 # no decision on the final day: it could never execute
            out.append(cal[k])
    return out


@pytest.mark.parametrize("schedule", ["daily", "weekly", "monthly"])
@pytest.mark.parametrize("start,end", [("2020-03-04", "2020-06-17"), ("2020-03-04", "2020-05-29"), ("2020-03-06", "2020-06-19")])
def test_decision_dates_follow_the_schedule(schedule, start, end):
    got, cal, _ = _decision_dates(schedule, start, end)
    assert got == _expected(schedule, cal, start, end)
    assert got[0] == start, "first decision is always on the start date"


def test_monthly_uses_last_trading_day_of_month_even_with_holiday_or_weekend():
    got, cal, _ = _decision_dates("monthly", "2020-03-04", "2020-06-17")
    assert got == ["2020-03-04", "2020-03-31", "2020-04-29", "2020-05-29"]
    assert "2020-04-30" not in cal                       # the calendar really skips it


def test_weekly_uses_last_trading_day_of_week_even_with_holiday():
    got, _, _ = _decision_dates("weekly", "2020-03-04", "2020-04-24")
    assert "2020-04-09" in got and "2020-04-10" not in got       # Good Friday week ends on Thursday
    assert "2020-04-03" in got and "2020-04-17" in got
    assert "2020-04-08" not in got and "2020-04-16" not in got
    assert got[:3] == ["2020-03-04", "2020-03-06", "2020-03-13"]  # start mid-week, then Fridays


def test_daily_decides_every_day_and_positions_drift_between_monthly_rebalances():
    got, cal, _ = _decision_dates("daily", "2020-03-04", "2020-04-20")
    assert got == cal[cal.index("2020-03-04"): cal.index("2020-04-20")]
    # between rebalances nothing trades (monthly)
    dates = _cal()
    prices = random_prices(dates, ["A", "B", "SPY"], seed=2, vol=0.02)
    res = run_backtest(cfg(strategy="equal_weight", tickers=["A", "B"], start="2020-03-04", end="2020-06-17", rebalance="monthly"),
                       prices, {}, {})
    trade_days = sorted({t["date"] for t in res["trades"]})
    cal = [str(d) for d in dates]
    exec_days = {cal[cal.index(w["date"]) + 1] for w in res["weights"]}
    assert set(trade_days) <= exec_days
    assert len(trade_days) <= len(exec_days) == 4


# ------------------------------------------------------------------ rule 1

def test_ticker_without_bar_keeps_last_price_for_valuation_and_is_not_traded_that_day():
    dates = weekdays("2020-01-06", 60)
    full = random_prices(dates, ["A", "B", "SPY"], seed=9, vol=0.02)
    m = 20
    a = full["A"]
    keep = np.arange(60) != m
    full["A"] = {k: (v[keep] if k != "dates" else v[keep]) for k, v in a.items()}
    res = run_backtest(cfg(strategy="equal_weight", tickers=["A", "B"], start=str(dates[5]), end=str(dates[-1]), rebalance="daily"),
                       full, {}, {})
    d_missing = str(dates[m])
    assert not [t for t in res["trades"] if t["ticker"] == "A" and t["date"] == d_missing], "traded a ticker with no bar"
    assert [t for t in res["trades"] if t["ticker"] == "B" and t["date"] == d_missing], "scenario: B should still trade that day"
    assert [t for t in res["trades"] if t["ticker"] == "A" and t["date"] == str(dates[m + 1])], "A trades again once it has a bar"
    # valuation on the missing day uses A's last price (the adjusted close of the previous day)
    idx = res["dates"].index(d_missing)
    shares = {"A": 0.0, "B": 0.0}
    for t in res["trades"]:
        if t["date"] <= d_missing:
            shares[t["ticker"]] += t["shares"] if t["side"] == "buy" else -t["shares"]
    expected = res["cash"][idx] + shares["A"] * a["adj_close"][m - 1] + shares["B"] * full["B"]["adj_close"][m]
    assert res["equity"][idx] == pytest.approx(expected, abs=0.05)


def test_ticker_listed_late_is_not_bought_before_its_first_bar_and_warns():
    dates = weekdays("2020-01-06", 60)
    prices = random_prices(dates, ["A", "B", "SPY"], seed=5)
    late = 30
    b = prices["B"]
    prices["B"] = {k: v[late:] for k, v in b.items()}
    res = run_backtest(cfg(strategy="equal_weight", tickers=["A", "B"], start=str(dates[5]), end=str(dates[-1]), rebalance="daily"),
                       prices, {}, {})
    first_b = min(t["date"] for t in res["trades"] if t["ticker"] == "B")
    assert first_b == str(dates[late + 1])           # decision at the close of its first bar, executed the next open
    assert any(f"B has no price data before {dates[late]}" in w for w in res["warnings"])
    assert all(w["weights"] == {"A": 1.0} for w in res["weights"] if w["date"] < str(dates[late]))


def test_all_missing_ticker_never_trades_and_is_flagged():
    dates = weekdays("2020-01-06", 60)
    prices = random_prices(dates, ["A", "SPY"], seed=5)
    prices["Z"] = bars(dates, np.full(60, np.nan))
    res = run_backtest(cfg(strategy="equal_weight", tickers=["A", "Z"], start=str(dates[5]), end=str(dates[-1])), prices, {}, {})
    assert all(t["ticker"] != "Z" for t in res["trades"])
    assert any("Z has no price bars" in w for w in res["warnings"])


# ------------------------------------------------------------------ rule 9

def test_buy_hold_on_benchmark_ticker_equals_benchmark_curve():
    dates = weekdays("2020-01-06", 120)
    prices = random_prices(dates, ["SPY", "A"], seed=1)
    res = run_backtest(cfg(strategy="buy_hold", tickers=["SPY"], start=str(dates[10]), end=str(dates[-1])), prices, {}, {})
    assert res["equity"] == res["benchmark_equity"]
    assert res["cash"][0] == 100000.0
    for k in ("total_return", "cagr", "volatility", "sharpe", "max_drawdown"):
        assert res["metrics"][k] == pytest.approx(res["benchmark_metrics"][k], abs=1e-9)


def test_benchmark_curve_is_independent_of_strategy_and_costs_one_entry_trade():
    dates = weekdays("2020-01-06", 120)
    prices = random_prices(dates, ["SPY", "A", "B"], seed=1)
    s, e = 10, 119
    r1 = run_backtest(cfg(strategy="equal_weight", tickers=["A", "B"], start=str(dates[s]), end=str(dates[e])), prices, {}, {})
    r2 = run_backtest(cfg(strategy="low_vol", params={"window": 20}, tickers=["B"], start=str(dates[s]), end=str(dates[e])), prices, {}, {})
    assert r1["benchmark_equity"] == r2["benchmark_equity"]
    p = prices["SPY"]
    c = 0.001
    adj_open1 = p["open"][s + 1] * p["adj_close"][s + 1] / p["close"][s + 1]
    shares = 100000.0 / ((1 + c) * adj_open1)                      # one entry trade, costs taken from the same cash
    expected = [100000.0] + [shares * p["adj_close"][i] for i in range(s + 1, e + 1)]
    np.testing.assert_allclose(r1["benchmark_equity"], expected, atol=2e-3)


# ------------------------------------------------------------------ input errors

def test_fewer_than_30_trading_days_is_rejected_30_accepted():
    dates = weekdays("2020-01-06", 60)
    prices = {t: bars(dates, np.full(60, 100.0)) for t in ("A", "SPY")}
    ok = run_backtest(cfg(strategy="buy_hold", tickers=["A"], start=str(dates[0]), end=str(dates[29])), prices, {}, {})
    assert len(ok["equity"]) == 30
    with pytest.raises(BacktestError, match="fewer than 30"):
        run_backtest(cfg(strategy="buy_hold", tickers=["A"], start=str(dates[0]), end=str(dates[28])), prices, {}, {})


@pytest.mark.parametrize("over,msg", [
    (dict(strategy="nope"), "unknown strategy"),
    (dict(tickers=["ZZZ"]), "no price data for ZZZ"),
    (dict(benchmark="QQQ"), "no price data for QQQ"),
    (dict(strategy="sma_cross", params={"fast": 50, "slow": 20}), "fast < slow"),
    (dict(strategy="momentum", params={"n": 0}), "outside"),
    (dict(strategy="momentum", params={"n": 2.5}), "integer"),
    (dict(strategy="momentum", params={"bogus": 1}), "unknown parameter"),
])
def test_engine_rejects_bad_config(over, msg):
    dates = weekdays("2020-01-06", 60)
    prices = {t: bars(dates, np.full(60, 100.0)) for t in ("A", "SPY")}
    with pytest.raises(BacktestError, match=msg):
        run_backtest(cfg(**{"tickers": ["A"], "start": str(dates[0]), "end": str(dates[-1]), **over}), prices, {}, {})
