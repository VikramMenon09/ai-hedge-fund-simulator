"""Engine rules 6 (costs) and 7 (long-only, fully collateralised, weights in [0,1], sum <= 1)."""
import numpy as np
import pytest

from app.engine.backtest import _sanitize, run_backtest
from app.engine.strategies import STRATEGIES
from helpers import bars, cfg, random_prices, weekdays
from test_no_lookahead import _register


def _universe(n=150, seed=4, tickers=("A", "B", "C", "SPY")):
    dates = weekdays("2020-01-06", n)
    return dates, random_prices(dates, list(tickers), seed=seed, vol=0.02)


def _run(dates, prices, **over):
    base = dict(strategy="equal_weight", tickers=["A", "B", "C"], start=str(dates[0]), end=str(dates[-1]), rebalance="daily")
    base.update(over)
    return run_backtest(cfg(**base), prices, {}, {})


# ------------------------------------------------------------------ rule 6

def test_each_trade_cost_is_cost_plus_slippage_bps_of_notional():
    dates, prices = _universe()
    res = _run(dates, prices, cost_bps=7, slippage_bps=3)          # 10 bps = 0.001
    assert len(res["trades"]) > 20
    for t in res["trades"]:
        assert t["cost"] == pytest.approx(t["notional"] * 0.001, abs=1e-4), t
        assert t["notional"] == pytest.approx(t["shares"] * t["price"], rel=1e-6, abs=0.02), t


def test_commission_and_slippage_are_interchangeable_and_costs_scale_with_bps():
    dates, prices = _universe()
    a = _run(dates, prices, cost_bps=10, slippage_bps=0)
    b = _run(dates, prices, cost_bps=0, slippage_bps=10)
    c = _run(dates, prices, cost_bps=20, slippage_bps=20)
    assert a["equity"] == b["equity"] and a["trades"] == b["trades"]
    assert c["metrics"]["total_costs"] > a["metrics"]["total_costs"] * 2.0 > 0


def test_total_costs_equals_sum_of_trade_costs():
    dates, prices = _universe()
    res = _run(dates, prices, cost_bps=25, slippage_bps=10)
    assert res["metrics"]["total_costs"] == pytest.approx(sum(t["cost"] for t in res["trades"]), abs=5e-5 * len(res["trades"]) + 1e-6)
    assert res["metrics"]["trades"] == len(res["trades"])


def test_zero_cost_run_is_at_least_as_good_as_costed_run():
    dates, prices = _universe()
    free = _run(dates, prices, cost_bps=0, slippage_bps=0)
    paid = _run(dates, prices, cost_bps=20, slippage_bps=20)
    assert free["metrics"]["total_costs"] == 0 and all(t["cost"] == 0 for t in free["trades"])
    assert free["metrics"]["final_equity"] >= paid["metrics"]["final_equity"]
    assert free["metrics"]["final_equity"] > paid["metrics"]["final_equity"], "costs on dozens of trades must cost something"


def test_costs_are_deducted_from_cash_money_is_conserved_on_flat_prices():
    # Flat prices: nothing is gained or lost except costs, so final equity + total costs == initial capital.
    dates = weekdays("2020-01-06", 40)
    prices = {t: bars(dates, np.full(40, 100.0)) for t in ("A", "SPY")}
    res = run_backtest(cfg(strategy="buy_hold", tickers=["A"], start=str(dates[0]), end=str(dates[-1]), cost_bps=5, slippage_bps=5),
                       prices, {}, {})
    assert res["metrics"]["total_costs"] == pytest.approx(100000 / 1.001 * 0.001, abs=1e-6)       # 99.9001
    assert res["metrics"]["final_equity"] + res["metrics"]["total_costs"] == pytest.approx(100000.0, abs=1e-5)
    assert res["cash"][-1] == pytest.approx(0.0, abs=1e-6)


def test_cash_ledger_replays_from_trades():
    dates, prices = _universe()
    res = _run(dates, prices, cost_bps=5, slippage_bps=5, initial_capital=250000)
    cash = 250000.0
    for t in res["trades"]:
        cash += (t["notional"] - t["cost"]) if t["side"] == "sell" else -(t["notional"] + t["cost"])
    assert cash == pytest.approx(res["cash"][-1], abs=0.01 * len(res["trades"]))


# ------------------------------------------------------------------ rule 7

def test_sanitize_clips_nan_negative_and_scales_to_at_most_one():
    np.testing.assert_allclose(_sanitize(np.array([2.0, -1.0, np.nan, 0.5])), np.array([1.0, 0, 0, 0.5]) / 1.5)
    np.testing.assert_allclose(_sanitize(np.array([0.3, 0.2])), [0.3, 0.2])               # under 1: remainder stays cash
    np.testing.assert_allclose(_sanitize(np.array([0.8, 0.8, 0.8])), [1 / 3] * 3)
    assert _sanitize(np.array([np.nan, -3.0])).sum() == 0.0


def test_engine_enforces_constraints_on_wild_strategy_output(monkeypatch):
    dates, prices = _universe(60)

    def wild(ctx):
        K = len(ctx.tickers)
        w = np.array([5.0, -3.0, np.nan])[:K]
        return {"weights": w, "signals": [{} for _ in range(K)], "reasons": [""] * K, "extra": {}, "src": [None] * K}
    _register(monkeypatch, "wild", wild)
    res = _run(dates, prices, strategy="wild", rebalance="monthly")
    for w in res["weights"]:
        assert w["weights"] == {"A": 1.0}                    # 5 -> clipped to 1, negative and NaN -> 0
    assert min(res["cash"]) >= -1e-6
    pos = {p["ticker"]: p for p in res["positions"]}
    assert set(pos) == {"A"} and pos["A"]["weight"] == pytest.approx(1.0, abs=1e-6)


def _replay_shares(trades):
    sh, lowest = {}, 0.0
    for t in trades:
        sh[t["ticker"]] = sh.get(t["ticker"], 0.0) + (t["shares"] if t["side"] == "buy" else -t["shares"])
        lowest = min(lowest, min(sh.values()))
    return sh, lowest


@pytest.mark.parametrize("sid", [s for s in STRATEGIES if s not in ("value_ey", "ridge_ml")])
def test_weights_cash_and_shares_stay_within_constraints(sid):
    dates, prices = _universe(420, tickers=("A", "B", "C", "D", "SPY"))
    macro = {"T10Y2Y": {"dates": dates, "values": np.sin(np.arange(len(dates)) / 25.0)}}
    params = {"sma_cross": {"fast": 10, "slow": 40}, "momentum": {"n": 2}}.get(sid, {})
    res = run_backtest(cfg(strategy=sid, params=params, tickers=["A", "B", "C", "D"], start=str(dates[0]), end=str(dates[-1]),
                           rebalance="weekly"), prices, {}, macro)
    assert res["weights"], "no decisions logged"
    for w in res["weights"]:
        vals = list(w["weights"].values())
        assert all(0.0 <= v <= 1.0 for v in vals), w
        assert sum(vals) <= 1.0 + 1e-5, w                  # logged weights are rounded to 6 significant digits
    assert min(res["cash"]) >= -1e-6
    assert all(p["shares"] > 0 for p in res["positions"])
    sh, lowest = _replay_shares(res["trades"])
    assert lowest >= -1e-6 * max(1.0, max(t["shares"] for t in res["trades"] or [{"shares": 1}]))
    assert sum(p["weight"] for p in res["positions"]) <= 1.0 + 1e-5
    assert all(np.isfinite(res["equity"])) and min(res["equity"]) > 0
