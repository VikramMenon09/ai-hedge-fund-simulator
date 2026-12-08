"""Engine rule 5: a FRED observation dated d is usable from the next trading day (macro_regime and the risk-free series)."""
import numpy as np
import pytest

from app.engine.backtest import run_backtest
from helpers import bars, cfg, macro_series, make_ctx, random_prices, weekdays, weights_by_date


def test_macro_regime_sees_observation_only_from_the_next_trading_day():
    dates = weekdays("2020-01-06", 40)
    prices = {t: bars(dates, np.full(40, 100.0)) for t in ("A", "B", "SPY")}
    vals = np.where(np.arange(40) < 10, 1.0, -1.0)         # obs dated dates[10] is the first negative one
    macro = {"T10Y2Y": macro_series(dates, vals)}
    res = run_backtest(cfg(strategy="macro_regime", tickers=["A", "B"], start=str(dates[2]), end=str(dates[-1]), rebalance="daily"),
                       prices, {}, macro)
    w = weights_by_date(res)
    log = {e["date"]: e["extra"] for e in res["decision_log"]}
    # decision at the close of dates[10]: the observation dated dates[10] is NOT usable yet -> still risk-on from dates[9]
    assert w[str(dates[10])] == {"A": 0.5, "B": 0.5}
    assert log[str(dates[10])]["observation_date"] == str(dates[9])
    assert log[str(dates[10])]["regime"] == "risk_on"
    # next day it is usable -> risk-off, all cash
    assert w.get(str(dates[11]), {}) == {}
    assert log[str(dates[11])]["observation_date"] == str(dates[10])
    assert log[str(dates[11])]["regime"] == "risk_off"


def test_macro_regime_latest_is_strictly_before_t_and_handles_gaps():
    mdates = np.array(["2020-01-03", "2020-01-10"], dtype="datetime64[D]")     # sparse (weekly) series
    mac = {"T10Y2Y": macro_series(mdates, [0.4, -0.2])}
    adj = np.full((5, 1), 100.0)
    for d, expect in [("2020-01-03", None), ("2020-01-04", ("2020-01-03", 0.4)), ("2020-01-10", ("2020-01-03", 0.4)),
                      ("2020-01-13", ("2020-01-10", -0.2))]:
        ctx = make_ctx(adj, ["A"], dates=["2020-01-01", "2020-01-02", "2020-01-02", "2020-01-02", d], macro=mac)
        assert ctx.macro_latest("T10Y2Y") == expect
    assert make_ctx(adj, ["A"]).macro_latest("T10Y2Y") is None


def test_macro_regime_zero_spread_is_risk_off_and_missing_series_is_cash():
    dates = weekdays("2020-01-06", 40)
    prices = {t: bars(dates, np.full(40, 100.0)) for t in ("A", "SPY")}
    zero = run_backtest(cfg(strategy="macro_regime", tickers=["A"], start=str(dates[2]), end=str(dates[-1]), rebalance="daily"),
                        prices, {}, {"T10Y2Y": macro_series(dates, np.zeros(40))})
    assert zero["trades"] == []                          # spread must be > 0 to go risk-on
    none = run_backtest(cfg(strategy="macro_regime", tickers=["A"], start=str(dates[2]), end=str(dates[-1]), rebalance="daily"),
                        prices, {}, {})
    assert none["trades"] == []
    assert none["decision_log"][0]["extra"]["regime"] == "unknown"


def _rf_expected(cal, start_i, end_i, obs_dates, obs_vals):
    """Independent re-statement of rule 5: the rate used for the return of day j is the last observation dated < cal[j]."""
    out = []
    for j in range(start_i + 1, end_i + 1):
        prior = [v for d, v in zip(obs_dates, obs_vals) if d < cal[j]]
        out.append((prior[-1] if prior else 0.0) / 100.0 / 252.0)
    return np.array(out)


def test_risk_free_rate_is_lagged_one_trading_day():
    dates = weekdays("2020-01-06", 60)
    prices = random_prices(dates, ["A", "SPY"], seed=3, vol=0.01)
    jump = 30
    vals = np.where(np.arange(60) < jump, 0.0, 252.0)          # 252 % annual -> 0.01 per day; obs dated dates[30] is the first
    macro = {"DGS3MO": macro_series(dates, vals)}
    s, e = 5, 55
    res = run_backtest(cfg(strategy="buy_hold", tickers=["A"], start=str(dates[s]), end=str(dates[e])), prices, {}, macro)
    eq = np.array(res["equity"])
    r = eq[1:] / eq[:-1] - 1.0

    def sharpe(rf):
        return float(np.mean(r - rf) / np.std(r, ddof=1) * np.sqrt(252))
    correct = _rf_expected(dates, s, e, dates, vals)
    assert correct[jump - s - 1] == 0.0 and correct[jump - s] == pytest.approx(0.01)   # first usable on the day AFTER dates[30]
    assert res["metrics"]["sharpe"] == pytest.approx(sharpe(correct), abs=1e-5)
    # the two plausible mistakes (same-day use, two-day lag) give clearly different answers, so this test can fail
    same_day = np.where(np.arange(s + 1, e + 1) >= jump, 0.01, 0.0)
    two_day = np.where(np.arange(s + 1, e + 1) >= jump + 2, 0.01, 0.0)
    assert abs(sharpe(same_day) - sharpe(correct)) > 1e-2 and abs(sharpe(two_day) - sharpe(correct)) > 1e-2
    assert "DGS3MO" in res["metrics"]["risk_free_note"]


def test_missing_risk_free_series_uses_zero_and_says_so():
    dates = weekdays("2020-01-06", 60)
    prices = random_prices(dates, ["A", "SPY"], seed=3, vol=0.01)
    res = run_backtest(cfg(strategy="buy_hold", tickers=["A"], start=str(dates[5]), end=str(dates[55])), prices, {}, {})
    eq = np.array(res["equity"])
    r = eq[1:] / eq[:-1] - 1.0
    assert res["metrics"]["sharpe"] == pytest.approx(float(np.mean(r) / np.std(r, ddof=1) * np.sqrt(252)), abs=1e-5)
    assert "unavailable" in res["metrics"]["risk_free_note"] and "0" in res["metrics"]["risk_free_note"]
    assert any("DGS3MO" in w for w in res["warnings"])
