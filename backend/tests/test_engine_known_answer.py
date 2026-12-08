"""Hand-computed backtests (engine rules 2, 3, 6, 9). Every expected number is derived in the comments."""
import numpy as np
import pytest

from app.engine.backtest import run_backtest
from helpers import bars, cfg, weekdays


def _exact(actual, expected, tol=1e-6):
    assert len(actual) == len(expected)
    for k, (a, e) in enumerate(zip(actual, expected)):
        assert abs(a - e) <= tol, f"index {k}: got {a}, expected {e}"


def test_buy_hold_single_ticker_matches_hand_computation():
    # 32 weekdays; capital 100100; cost 6 bps + slippage 4 bps -> c = 10/1e4 = 0.001.
    dates = weekdays("2020-01-06", 32)
    n = 32
    close_a = 50.0 + 2.0 * np.arange(n)          # 50, 52, 54, ...
    open_a = close_a - 2.0                       # open on day 1 = 50
    close_s = 100.0 + np.arange(n)
    open_s = close_s - 1.0                       # open on day 1 = 100
    prices = {"A": bars(dates, close_a, open_a), "SPY": bars(dates, close_s, open_s)}
    res = run_backtest(cfg(strategy="buy_hold", tickers=["A"], start=str(dates[0]), end=str(dates[-1]), initial_capital=100100,
                           cost_bps=6, slippage_bps=4, rebalance="monthly"), prices, {}, {})
    # Decision at close of day 0 (weight 1.0), executed at the open of day 1 = 50.
    # Buy notional N satisfies N * (1 + 0.001) = 100100  ->  N = 100000.  shares = 100000 / 50 = 2000.  cost = 100000 * 0.001 = 100.
    # cash after = 100100 - 100000 - 100 = 0.
    # equity day 0 = 100100 (all cash); equity day i>=1 = 2000 * close_i = 2000 * (50 + 2 i).
    expected_eq = [100100.0] + [2000.0 * (50 + 2 * i) for i in range(1, n)]
    _exact(res["equity"], expected_eq)
    _exact(res["cash"], [100100.0] + [0.0] * (n - 1))
    assert res["dates"] == [str(d) for d in dates]
    assert len(res["trades"]) == 1
    t = res["trades"][0]
    assert (t["date"], t["ticker"], t["side"]) == (str(dates[1]), "A", "buy")
    assert t["price"] == pytest.approx(50.0, abs=1e-9)
    assert t["shares"] == pytest.approx(2000.0, rel=1e-9)
    assert t["notional"] == pytest.approx(100000.0, abs=0.01)
    assert t["cost"] == pytest.approx(100.0, abs=1e-3)
    m = res["metrics"]
    assert m["total_costs"] == pytest.approx(100.0, abs=1e-5)
    assert m["trades"] == 1
    assert m["final_equity"] == pytest.approx(2000.0 * (50 + 2 * 31), abs=1e-5)       # 224000
    assert m["total_return"] == pytest.approx(224000.0 / 100100.0 - 1.0, abs=1e-9)
    # Benchmark: SPY bought at the open of day 1 = 100 with the same costs: shares = 100000/100 = 1000; equity_i = 1000 * (100 + i).
    _exact(res["benchmark_equity"], [100100.0] + [1000.0 * (100 + i) for i in range(1, n)])
    assert res["positions"][0]["ticker"] == "A"
    assert res["positions"][0]["shares"] == pytest.approx(2000.0, rel=1e-9)
    assert res["positions"][0]["value"] == pytest.approx(224000.0, abs=0.01)


def test_two_tickers_one_rebalance_matches_hand_computation():
    # 30 consecutive calendar days 2020-01-15 .. 2020-02-13 (calendar is just the benchmark's dates).
    # Month end inside the window: Jan 31 = index 16 (decision), executed at the open of Feb 1 = index 17. Day 0 is the start decision.
    dates = np.arange(np.datetime64("2020-01-15"), np.datetime64("2020-02-14"))
    n = len(dates)
    assert n == 30 and str(dates[16]) == "2020-01-31" and str(dates[17]) == "2020-02-01"
    i = np.arange(n)
    close_a = np.where(i <= 16, 100.0 + 1.25 * i, 120.0)
    open_a = np.where(i <= 16, close_a - 1.25, 120.0)           # day 1 open = 100; day 17 open = 120
    close_b = np.where(i <= 16, 50.0 - 0.5 * i, 40.0)
    open_b = np.where(i <= 16, close_b + 0.5, 40.0)             # day 1 open = 50;  day 17 open = 40
    spy = np.full(n, 100.0)
    prices = {"A": bars(dates, close_a, open_a), "B": bars(dates, close_b, open_b), "SPY": bars(dates, spy, spy)}
    res = run_backtest(cfg(strategy="equal_weight", tickers=["A", "B"], start=str(dates[0]), end=str(dates[-1]),
                           initial_capital=100100, cost_bps=5, slippage_bps=5, rebalance="monthly"), prices, {}, {})
    # c = 0.001.  Day 1: targets 0.5 / 0.5 of E = 100100 -> each delta 50050; buys scaled by 1/(1+c): notional 50000 each.
    #   A: shares = 50000 / 100 = 500, cost 50.   B: shares = 50000 / 50 = 1000, cost 50.   cash 0.
    # Days 1..16 (no trades): equity = 500 * closeA + 1000 * closeB = 500*(100+1.25 i) + 1000*(50-0.5 i) = 100000 + 125 i.
    # Day 17 (Feb 1) open A=120, B=40: E = 500*120 + 1000*40 = 100000; targets 50000 each.
    #   A is overweight: sell 10000 notional = 10000/120 shares = 83.3333 (cost 10) -> cash += 9990.
    #   B needs +10000 but cash is only 9990: buy notional = 9990 / 1.001 = 9980.01998 (cost 9.98002), shares = 9980.01998/40 = 249.5005.
    #   cash after = 9990 - 9980.01998 - 9.98002 = 0.
    # Equity from day 17 on (close = open = 120 / 40): A: (500 - 83.3333)*120 = 50000;  B: (1000 + 249.5005)*40 = 49980.01998
    #   -> 99980.01998  (= 100000 - 10 - 9.98002).
    tail = 50000.0 + 40.0 * (1000.0 + (9990.0 / 1.001) / 40.0)
    assert tail == pytest.approx(99980.01998002, abs=1e-8)
    expected = [100100.0] + [100000.0 + 125.0 * k for k in range(1, 17)] + [tail] * 13
    _exact(res["equity"], [round(x, 4) for x in expected])
    _exact(res["cash"], [100100.0] + [0.0] * 29)
    tr = res["trades"]
    assert [(t["date"], t["ticker"], t["side"]) for t in tr] == [
        ("2020-01-16", "A", "buy"), ("2020-01-16", "B", "buy"), ("2020-02-01", "A", "sell"), ("2020-02-01", "B", "buy")]
    assert [t["price"] for t in tr] == [pytest.approx(100.0), pytest.approx(50.0), pytest.approx(120.0), pytest.approx(40.0)]
    assert [t["shares"] for t in tr] == [pytest.approx(500.0, rel=1e-8), pytest.approx(1000.0, rel=1e-8),
                                         pytest.approx(10000.0 / 120.0, rel=1e-7), pytest.approx(9990.0 / 1.001 / 40.0, rel=1e-7)]
    assert [t["cost"] for t in tr] == [pytest.approx(50.0, abs=1e-3), pytest.approx(50.0, abs=1e-3),
                                       pytest.approx(10.0, abs=1e-3), pytest.approx(9.98002, abs=1e-3)]
    assert res["metrics"]["total_costs"] == pytest.approx(50 + 50 + 10 + 9.98002, abs=1e-5)
    assert res["metrics"]["trades"] == 4
    assert [(w["date"], w["weights"]) for w in res["weights"]] == [
        ("2020-01-15", {"A": 0.5, "B": 0.5}), ("2020-01-31", {"A": 0.5, "B": 0.5})]
    pos = {p["ticker"]: p for p in res["positions"]}
    assert pos["A"]["shares"] == pytest.approx(500 - 10000 / 120, rel=1e-7)
    assert pos["B"]["shares"] == pytest.approx(1000 + 9990 / 1.001 / 40, rel=1e-7)


def test_adjusted_open_is_open_times_adj_factor_over_close():
    # Rule 2: adj_open = open * adj_close / close. Constant factor 0.5, so the trade price is open * 0.5, and the share count
    # is notional / (open * 0.5).
    dates = weekdays("2020-01-06", 40)
    close = np.full(40, 80.0)
    open_ = np.full(40, 80.0)
    open_[1] = 70.0     # raw open on the execution day
    prices = {"A": bars(dates, close, open_, adj_factor=0.5), "SPY": bars(dates, np.full(40, 100.0))}
    res = run_backtest(cfg(strategy="buy_hold", tickers=["A"], start=str(dates[0]), end=str(dates[-1]), initial_capital=100100,
                           cost_bps=5, slippage_bps=5), prices, {}, {})
    t = res["trades"][0]
    assert t["price"] == pytest.approx(35.0)                         # 70 * 0.5
    assert t["shares"] == pytest.approx(100000.0 / 35.0, rel=1e-7)   # 2857.142857
    # equity afterwards is valued at the ADJUSTED close 40: shares * 40 = 114285.71
    assert res["equity"][2] == pytest.approx(100000.0 / 35.0 * 40.0, abs=1e-3)
