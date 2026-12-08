"""Engine rule 10: metric definitions, known answers on constructed series, and degenerate inputs."""
import json
import math

import numpy as np
import pytest

from app.engine import metrics as M
from app.engine.backtest import run_backtest
from helpers import bars, cfg, weekdays

R = np.array([0.1, -0.1, 0.1])
EQ = 100.0 * np.concatenate([[1.0], np.cumprod(1 + R)])        # 100, 110, 99, 108.9
SQ252 = math.sqrt(252)


def test_daily_returns():
    np.testing.assert_allclose(M.daily_returns(np.array([100.0, 110.0, 99.0])), [0.1, -0.1], atol=1e-12)


def test_cagr_known_answer():
    # 20.0 years exactly (7305 / 365.25), 100 -> 100 * 1.05**20  =>  5 % a year
    assert M.cagr(np.array([100.0, 100.0 * 1.05 ** 20]), 7305) == pytest.approx(0.05, abs=1e-12)
    assert M.cagr(np.array([100.0, 121.0]), 0) == 0.0               # guard
    assert M.cagr(np.array([100.0, 0.0]), 365) == 0.0


def test_max_drawdown_value_and_index():
    eq = np.array([100.0, 120.0, 90.0, 110.0, 80.0, 130.0])
    mdd, k = M.max_drawdown(eq)
    assert mdd == pytest.approx(80.0 / 120.0 - 1.0)                 # -1/3 from the 120 peak
    assert k == 4


def test_volatility_known_answer():
    # returns +10%, -10%, +10%: mean 1/30, deviations 1/15, -2/15, 1/15 -> var = (1+4+1)/225/2 = 1/75; std = 1/sqrt(75)
    m = M.core_metrics(EQ, 3, np.zeros(3))
    assert m["volatility"] == pytest.approx(SQ252 / math.sqrt(75.0), abs=1e-9)
    assert m["total_return"] == pytest.approx(0.089)
    assert m["max_drawdown"] == pytest.approx(99.0 / 110.0 - 1.0)


def test_sharpe_with_nonzero_risk_free_rate():
    rf = np.array([0.0, 0.01, 0.02])                                 # mean 0.01 per day
    # mean(r - rf) = 1/30 - 0.01 = 0.0233333 ; std(r) = 1/sqrt(75)
    expected = (1.0 / 30.0 - 0.01) / (1.0 / math.sqrt(75.0)) * SQ252
    assert M.sharpe(R, rf) == pytest.approx(expected, rel=1e-9)
    assert M.sharpe(R, np.zeros(3)) == pytest.approx((1.0 / 30.0) / (1.0 / math.sqrt(75.0)) * SQ252, rel=1e-9)
    assert M.sharpe(R, rf) < M.sharpe(R, np.zeros(3))


def _full(equity, bench, days=7305, rf=None, trades=(), dates=None):
    n = len(equity) - 1
    return M.full_metrics(np.asarray(equity, float), np.asarray(bench, float), days, np.zeros(n) if rf is None else rf, list(trades),
                          dates or [f"d{i}" for i in range(len(equity))], "note")


def test_sortino_known_answer_with_risk_free():
    rf = np.full(3, 0.01)
    m, _ = _full(EQ, EQ, rf=rf)
    # excess = [0.09, -0.11, 0.09]; mean = 0.07/3; downside rms = sqrt(0.11**2 / 3) = 0.11 / sqrt(3)
    # sortino = (0.07/3) / (0.11/sqrt(3)) * sqrt(252) = (0.07/0.11) * sqrt(84)
    assert m["sortino"] == pytest.approx((0.07 / 0.11) * math.sqrt(84.0), rel=1e-9)


def test_max_drawdown_date_is_the_trough_date():
    eq = [100, 120, 90, 110, 80, 130]
    dates = ["2020-01-01", "2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07", "2020-01-08"]
    m, _ = _full(eq, eq, dates=dates)
    assert m["max_drawdown_date"] == "2020-01-07"
    assert m["max_drawdown"] == pytest.approx(-1 / 3)


def test_turnover_is_traded_notional_over_average_equity_over_years():
    # 20.0 years; equity 100,100,100,160 -> mean 115 (not the last value); traded 150 + 250 = 400 -> 400 / 115 / 20
    trades = [{"notional": 150.0, "cost": 0.5}, {"notional": -250.0, "cost": 1.5}]
    m, _ = _full([100.0, 100.0, 100.0, 160.0], [100.0] * 4, trades=trades)
    assert m["turnover"] == pytest.approx(400.0 / 115.0 / 20.0)
    assert m["trades"] == 2 and m["total_costs"] == pytest.approx(2.0)


def test_alpha_and_beta_on_constructed_series():
    rb = np.array([0.01, -0.02, 0.015, 0.005, -0.01, 0.02, 0.0, -0.005])
    rf = np.full(len(rb), 0.0001)
    r = 2.0 * rb - rf + 0.001      # => (r - rf) = 2 * (rb - rf) + 0.001 exactly: beta 2, daily alpha 0.001
    mk = lambda x: 100.0 * np.concatenate([[1.0], np.cumprod(1 + x)])
    m, _ = _full(mk(r), mk(rb), rf=rf)
    assert m["beta"] == pytest.approx(2.0, abs=1e-9)
    assert m["alpha"] == pytest.approx(0.001 * 252, abs=1e-9)
    # zero rf, strategy == benchmark: beta 1, alpha 0
    m2, _ = _full(mk(rb), mk(rb))
    assert m2["beta"] == pytest.approx(1.0, abs=1e-9) and m2["alpha"] == pytest.approx(0.0, abs=1e-9)


def _all_finite(d):
    return all(math.isfinite(v) for v in d.values() if isinstance(v, float))


def test_flat_equity_gives_zero_risk_metrics_without_nan_or_inf():
    flat = [100.0] * 10
    m, b = _full(flat, flat)
    assert m["volatility"] == 0.0 and m["sharpe"] == 0.0 and m["sortino"] == 0.0
    assert m["max_drawdown"] == 0.0 and m["total_return"] == 0.0 and m["cagr"] == 0.0
    assert m["beta"] == 0.0 and m["alpha"] == 0.0
    assert _all_finite(m) and _all_finite(b)
    # flat strategy against a moving benchmark: still finite (beta 0 since covariance 0)
    mv = [100, 101, 99, 102, 100, 103, 101, 104, 102, 105]
    m2, _ = _full(flat, mv)
    assert m2["beta"] == 0.0 and _all_finite(m2)


def test_flat_equity_with_nonzero_risk_free_has_no_nan():
    m, _ = _full([100.0] * 10, [100.0] * 10, rf=np.full(9, 0.0001))
    assert _all_finite(m)
    assert m["sharpe"] == 0.0       # zero volatility: reported as 0, not inf


def test_very_short_series_is_finite():
    m, b = _full([100.0, 101.0], [100.0, 100.5], days=1, dates=["a", "b"])
    assert _all_finite(m) and _all_finite(b)
    assert m["volatility"] == 0.0 and m["sharpe"] == 0.0 and m["beta"] == 0.0
    assert m["total_return"] == pytest.approx(0.01)
    three, _ = _full([100.0, 101.0, 100.0], [100.0, 100.5, 100.0], days=2, dates=["a", "b", "c"])
    assert _all_finite(three)


def test_flat_prices_through_the_whole_engine_serialise_as_strict_json():
    dates = weekdays("2020-01-06", 40)
    prices = {t: bars(dates, np.full(40, 100.0)) for t in ("A", "SPY")}
    res = run_backtest(cfg(strategy="equal_weight", tickers=["A"], start=str(dates[0]), end=str(dates[-1]), cost_bps=0, slippage_bps=0),
                       prices, {}, {})
    json.dumps(res, allow_nan=False)                         # raises on NaN / inf anywhere in the result
    assert res["metrics"]["volatility"] == 0.0 and res["metrics"]["sharpe"] == 0.0
    assert res["metrics"]["max_drawdown"] == 0.0 and res["metrics"]["max_drawdown_date"] == str(dates[0])


def test_minimum_30_day_range_through_the_engine_is_finite_json():
    dates = weekdays("2020-01-06", 30)
    rng = np.random.default_rng(1)
    px = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 30)))
    prices = {t: bars(dates, px) for t in ("A", "SPY")}
    res = run_backtest(cfg(strategy="buy_hold", tickers=["A"], start=str(dates[0]), end=str(dates[-1])), prices, {}, {})
    json.dumps(res, allow_nan=False)
    assert len(res["equity"]) == 30
