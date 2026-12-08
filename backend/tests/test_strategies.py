"""All nine strategies: unit behaviour on hand-built contexts, plus robustness on messy synthetic universes."""
import numpy as np
import pytest

from app.engine import strategies as S
from app.engine.backtest import run_backtest
from app.engine.fundamentals import QuarterlyEPS
from helpers import bars, cfg, macro_series, make_ctx, quarterly_facts, random_prices, weekdays

ALL = list(S.STRATEGIES)


def test_registry_has_the_nine_documented_strategies():
    assert sorted(ALL) == sorted(["buy_hold", "equal_weight", "sma_cross", "momentum", "mean_reversion", "low_vol",
                                  "value_ey", "macro_regime", "ridge_ml"])
    listed = S.list_strategies()
    assert [s["id"] for s in listed] == ALL
    for s in listed:
        assert s["kind"] in ("rule", "model") and s["description"] and set(s["uses"]) <= {"prices", "fundamentals", "macro"}
        for p in s["params"]:
            assert p["min"] <= p["default"] <= p["max"] and p["type"] in ("int", "float")
    assert {s["id"] for s in listed if s["kind"] == "model"} == {"ridge_ml"}


# ------------------------------------------------------------------ unit: each rule on a hand-built context

def test_buy_hold_and_equal_weight_split_equally_among_tickers_with_a_recent_bar():
    adj = np.full((10, 3), 100.0)
    has = np.ones((10, 3), bool)
    has[-5:, 2] = False                     # no bar in the last five days -> not eligible
    for fn in (S.buy_hold, S.equal_weight):
        out = fn(make_ctx(adj, ["A", "B", "C"], has_bar=has))
        np.testing.assert_allclose(out["weights"], [0.5, 0.5, 0.0])


def test_sma_cross_holds_only_rising_tickers_equal_weight():
    t = np.arange(30)
    adj = np.column_stack([100.0 + t, 200.0 - t, np.full(30, 50.0), 10.0 + 2 * t])      # up, down, flat, up
    out = S.sma_cross(make_ctx(adj, ["U", "D", "F", "V"], {"fast": 5, "slow": 20}))
    np.testing.assert_allclose(out["weights"], [0.5, 0.0, 0.0, 0.5])
    assert out["signals"][0]["sma_fast"] > out["signals"][0]["sma_slow"]


def test_sma_cross_with_too_little_history_is_cash_not_an_error():
    adj = np.full((19, 2), 100.0) + np.arange(19)[:, None]
    out = S.sma_cross(make_ctx(adj, ["A", "B"], {"fast": 5, "slow": 20}))
    assert out["weights"].sum() == 0 and "needs 20 bars" in out["reasons"][0]


def test_momentum_ranks_by_return_from_t_minus_252_to_t_minus_21_and_holds_top_n():
    T = 300
    r = np.array([0.10, 0.50, -0.20, 0.30])
    adj = np.full((T, 4), 100.0)
    adj[48:] = 100.0 * (1 + r)                       # adj[T-253 = 47] = 100 ; adj[T-22 = 278] = 100 (1 + r)
    adj[-21:] = np.array([1.0, 1000.0, 500.0, 2.0])   # the last month must be skipped (12-1)
    out = S.momentum(make_ctx(adj, list("ABCD"), {"n": 2}))
    np.testing.assert_allclose(out["weights"], [0, 0.5, 0, 0.5])
    assert [s["momentum_12_1"] for s in out["signals"]] == pytest.approx(list(r))
    assert [s["rank"] for s in out["signals"]] == [3.0, 1.0, 4.0, 2.0]


@pytest.mark.parametrize("T,expect_invested", [(252, False), (253, True)])
def test_momentum_history_boundary(T, expect_invested):
    adj = 100.0 * np.cumprod(np.full((T, 3), 1.001) + np.array([0.0, 0.001, 0.002]), axis=0)
    out = S.momentum(make_ctx(adj, list("ABC"), {"n": 1}))
    assert (out["weights"].sum() > 0) == expect_invested


def test_mean_reversion_enters_below_minus_entry_and_exits_above_zero():
    win = np.array([[10, 10, 10, 10, 6.0],       # A: z = -1.79 -> enter
                    [10, 10, 10, 10, 10.5],      # B: z = +1.79, not held -> no entry
                    [8, 12, 8, 12, 9.9],         # C: z = -0.04, held -> keep holding (z <= 0)
                    [8, 12, 8, 12, 10.1],        # D: z = +0.04, held -> exit
                    [10, 10, 10, 10, 10.0]]).T   # E: zero variance -> no signal
    out = S.mean_reversion(make_ctx(win, list("ABCDE"), {"window": 5, "entry": 1.0}, current_w=[0, 0, 0.5, 0.5, 0]))
    np.testing.assert_allclose(out["weights"], [0.5, 0, 0.5, 0, 0])
    assert out["signals"][0]["zscore"] == pytest.approx((6 - 9.2) / np.sqrt(3.2))
    assert "exit" in out["reasons"][3] and "enter" in out["reasons"][0]
    assert out["signals"][4] == {}                       # zero variance: no z-score


def test_mean_reversion_reason_for_flat_ticker_does_not_claim_missing_history():
    # 5 bars are available and the window is 5, so history is sufficient; the z-score is merely undefined (std = 0).
    out = S.mean_reversion(make_ctx(np.full((5, 1), 10.0), ["E"], {"window": 5, "entry": 1.0}))
    assert "bars of history" not in out["reasons"][0], out["reasons"][0]


def test_low_vol_reason_for_flat_ticker_does_not_claim_missing_history():
    out = S.low_vol(make_ctx(np.full((20, 1), 10.0), ["E"], {"window": 10}))
    assert "bars of history" not in out["reasons"][0], out["reasons"][0]


def test_low_vol_weights_are_inverse_volatility():
    # returns alternate +a / -a exactly (10 returns) -> std (ddof=1) = a * sqrt(10/9); weights  1/a : 1/(3a) = 0.75 : 0.25
    def path(a):
        return 100.0 * np.cumprod(np.array([1.0] + [1 + a if k % 2 == 0 else 1 - a for k in range(10)]))
    adj = np.column_stack([path(0.01), path(0.03)])
    out = S.low_vol(make_ctx(adj, ["A", "B"], {"window": 10}))
    np.testing.assert_allclose(out["weights"], [0.75, 0.25], atol=1e-3)
    assert out["weights"].sum() == pytest.approx(1.0)


def test_low_vol_flat_or_short_history_gives_cash():
    out = S.low_vol(make_ctx(np.full((20, 2), 5.0), ["A", "B"], {"window": 10}))      # zero vol -> excluded
    assert out["weights"].sum() == 0
    out = S.low_vol(make_ctx(np.full((5, 2), 5.0) + np.arange(5)[:, None], ["A", "B"], {"window": 10}))
    assert out["weights"].sum() == 0


def _eps_ctx(ttm_by_ticker, n=1, closes=None, ciks=True):
    tickers = list(ttm_by_ticker)
    dates = weekdays("2020-02-20", 10)
    adj = np.full((10, len(tickers)), 100.0)
    eps = {}
    for t, v in ttm_by_ticker.items():
        if v is not None:
            eps[t] = QuarterlyEPS(quarterly_facts(2019, 4, v / 4.0, lag_days=40))
    return make_ctx(adj, tickers, {"n": n}, dates=dates, eps=eps, ciks={t: 1000 + k for k, t in enumerate(tickers)} if ciks else {})


def test_value_ey_picks_highest_positive_earnings_yield_and_skips_missing_or_negative():
    ctx = _eps_ctx({"A": 4.0, "B": 8.0, "C": None, "D": -2.0}, n=1)
    out = S.value_ey(ctx)
    np.testing.assert_allclose(out["weights"], [0, 1.0, 0, 0])
    assert out["signals"][1]["earnings_yield"] == pytest.approx(0.08)
    assert out["reasons"][2].startswith("skipped for value signal")
    assert "not positive" in out["reasons"][3]
    assert out["src"][1][0]["url"] == "https://www.sec.gov/Archives/edgar/data/1001/acc3/"
    two = S.value_ey(_eps_ctx({"A": 4.0, "B": 8.0, "C": None, "D": -2.0}, n=2))
    np.testing.assert_allclose(two["weights"], [0.5, 0.5, 0, 0])


def test_value_ey_with_no_fundamentals_at_all_is_cash():
    out = S.value_ey(_eps_ctx({"A": None, "B": None}, n=2))
    assert out["weights"].sum() == 0


@pytest.mark.parametrize("v,regime,invested", [(0.5, "risk_on", True), (-0.1, "risk_off", False), (0.0, "risk_off", False)])
def test_macro_regime_on_off(v, regime, invested):
    mac = {"T10Y2Y": macro_series(["2015-01-05", "2015-01-06"], [9.0, v])}        # obs dated 01-06 is the latest before t=01-07
    adj = np.full((3, 2), 100.0)
    ctx = make_ctx(adj, ["A", "B"], dates=["2015-01-05", "2015-01-06", "2015-01-07"], macro=mac)
    out = S.macro_regime(ctx)
    assert out["extra"]["regime"] == regime
    np.testing.assert_allclose(out["weights"], [0.5, 0.5] if invested else [0, 0])
    assert out["src"][0][0]["url"].endswith("T10Y2Y")


def test_macro_regime_without_data_is_cash():
    out = S.macro_regime(make_ctx(np.full((3, 2), 100.0), ["A", "B"]))
    assert out["weights"].sum() == 0 and out["extra"]["regime"] == "unknown"


# ------------------------------------------------------------------ params

def test_resolve_params_fills_defaults_and_validates():
    assert S.resolve_params("sma_cross", None) == {"fast": 50, "slow": 200}
    assert S.resolve_params("momentum", {"n": 3.0}) == {"n": 3}
    assert S.resolve_params("mean_reversion", {"entry": 2}) == {"window": 20, "entry": 2.0}
    for strat, bad in [("momentum", {"n": 21}), ("momentum", {"n": "x"}), ("mean_reversion", {"entry": 0.0}),
                       ("sma_cross", {"fast": 200, "slow": 200}), ("ridge_ml", {"alpha": 5000})]:
        with pytest.raises(ValueError):
            S.resolve_params(strat, bad)
    with pytest.raises(ValueError):
        S.resolve_params("nope", {})


# ------------------------------------------------------------------ whole-engine robustness on messy universes

def _messy(n, seed=3):
    dates = weekdays("2018-01-01", n)
    prices = random_prices(dates, ["A", "B", "C", "D", "SPY"], seed=seed, vol=0.015)
    prices["NAN"] = bars(dates, np.full(n, np.nan))                                       # all-NaN ticker
    short = random_prices(dates[-15:], ["S"], seed=1)["S"]                                # only 15 bars, at the very end
    prices["S"] = short
    funds = {t: {"cik": 10 + j, "eps": quarterly_facts(2017, 14, 0.8 + 0.1 * j), "splits": []}
             for j, t in enumerate(["A", "B", "C", "D"])}
    macro = {"DGS3MO": macro_series(dates, np.full(n, 1.0)), "T10Y2Y": macro_series(dates, np.sin(np.arange(n) / 40.0))}
    return dates, prices, funds, macro


@pytest.mark.parametrize("sid", ALL)
def test_strategy_runs_on_universe_with_nan_and_short_tickers_with_valid_output(sid):
    dates, prices, funds, macro = _messy(1000)
    params = {"momentum": {"n": 2}, "value_ey": {"n": 2}, "ridge_ml": {"n": 2}, "sma_cross": {"fast": 10, "slow": 50}}.get(sid, {})
    res = run_backtest(cfg(strategy=sid, params=params, tickers=["A", "B", "C", "D", "NAN", "S"], start=str(dates[700]),
                           end=str(dates[-1]), rebalance="monthly"), prices, funds, macro)
    assert len(res["equity"]) == len(res["dates"]) == len(res["benchmark_equity"])
    assert np.all(np.isfinite(res["equity"])) and min(res["equity"]) > 0
    assert res["weights"]
    for w in res["weights"]:
        assert "NAN" not in w["weights"], "an all-NaN ticker must never receive weight"
        assert all(0 <= v <= 1 for v in w["weights"].values()) and sum(w["weights"].values()) <= 1 + 1e-5
    assert all(t["ticker"] != "NAN" for t in res["trades"])
    assert any("NAN has no price bars" in x for x in res["warnings"])
    assert res["label"] == "historical" and res["disclaimer"]
    s_trades = [t["date"] for t in res["trades"] if t["ticker"] == "S"]
    assert all(d > str(dates[-16]) for d in s_trades), "'S' has no bars before then and cannot be traded earlier"


@pytest.mark.parametrize("sid", ALL)
def test_insufficient_history_is_handled_without_error(sid):
    # 120 weekdays: not enough for 252-day momentum, the default 200-day SMA, or 24 training months of ridge
    dates, prices, funds, macro = _messy(120)
    res = run_backtest(cfg(strategy=sid, tickers=["A", "B", "C", "D"], start=str(dates[40]), end=str(dates[-1]), rebalance="weekly"),
                       prices, funds, macro)
    assert np.all(np.isfinite(res["equity"]))
    if sid in ("momentum", "sma_cross", "ridge_ml"):
        assert res["trades"] == [] and set(res["equity"]) == {100000.0}, "no signal -> stays in cash"
        assert all(w["weights"] == {} for w in res["weights"])
    if sid == "ridge_ml":
        assert any("training months" in w for w in res["warnings"])
    if sid == "momentum":
        assert "needs 253 bars" in res["decision_log"][0]["decisions"][0]["reason"]


def test_decision_log_reasons_cover_every_ticker():
    dates, prices, funds, macro = _messy(400)
    res = run_backtest(cfg(strategy="mean_reversion", tickers=["A", "B", "NAN"], start=str(dates[100]), end=str(dates[-1])),
                       prices, funds, macro)
    for e in res["decision_log"]:
        assert [d["ticker"] for d in e["decisions"]] == ["A", "B", "NAN"]
        assert all(d["action"] in ("buy", "sell", "hold", "skip") and d["reason"] for d in e["decisions"])
