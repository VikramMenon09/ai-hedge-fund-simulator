"""Engine fixes: order carry-forward (F2), result-size cap, DGS3MO staleness warnings, honest strategy reasons,
and non-finite parameter rejection. Pure engine, no I/O."""
import numpy as np
import pytest

from app.engine import backtest as BT
from app.engine import strategies as S
from app.engine.backtest import BacktestError, _execute, run_backtest
from helpers import bars, cfg, macro_series, make_ctx, weekdays

DATES = weekdays("2020-01-06", 80)


def _flat_prices(drop_b=(), tickers=("A", "B", "SPY"), drop_b_from=None):
    """Flat 100 prices. Ticker B lacks the bars at the indices in `drop_b` (and everything from `drop_b_from` on)."""
    out = {}
    for t in tickers:
        keep = np.ones(len(DATES), bool)
        if t == "B":
            for i in drop_b:
                keep[i] = False
            if drop_b_from is not None:
                keep[drop_b_from:] = False
        out[t] = bars(DATES[keep], np.full(int(keep.sum()), 100.0))
    return out


def _run(prices, start_i=5, end_i=60, **over):
    return run_backtest(cfg(strategy="equal_weight", tickers=["A", "B"], start=str(DATES[start_i]), end=str(DATES[end_i]),
                            rebalance="monthly", **over), prices, {}, {})


def _trade_dates(res, ticker):
    return [t["date"] for t in res["trades"] if t["ticker"] == ticker]


# ------------------------------------------------------------------ _execute contract

def test_execute_returns_cash_and_flags_masked_tickers_without_a_bar_today():
    adj = np.full((3, 2), 100.0)
    has = np.array([[True, True], [True, False], [True, True]])
    trades = []
    cash, unfilled = _execute(1, np.array([0.5, 0.5]), np.zeros(2), 1000.0, adj, adj, has, 0.0, "d", trades)
    assert unfilled.tolist() == [False, True]
    assert [t["k"] for t in trades] == [0] and cash == pytest.approx(1000.0 - 500.0)


def test_execute_does_not_flag_a_missing_bar_when_nothing_needs_to_trade():
    adj = np.full((3, 2), 100.0)
    has = np.array([[True, True], [True, False], [True, True]])
    shares = np.array([5.0, 5.0])            # already at the 50/50 target worth 1000 -> delta ~ 0
    _, unfilled = _execute(1, np.array([0.5, 0.5]), shares, 0.0, adj, adj, has, 0.0, "d", [])
    assert not unfilled.any()


def test_execute_with_mask_only_trades_masked_tickers():
    adj = np.full((3, 2), 100.0)
    has = np.ones((3, 2), bool)
    trades = []
    _, unfilled = _execute(1, np.array([0.5, 0.5]), np.zeros(2), 1000.0, adj, adj, has, 0.0, "d", trades,
                           mask=np.array([False, True]))
    assert [t["k"] for t in trades] == [1] and not unfilled.any()


# ------------------------------------------------------------------ carry-forward in the full simulation

def test_order_for_ticker_without_a_bar_on_execution_day_is_filled_on_its_next_bar():
    res = _run(_flat_prices(drop_b=[6]))          # decision on dates[5]; B has no bar on dates[6]
    assert _trade_dates(res, "A")[0] == str(DATES[6])
    assert _trade_dates(res, "B")[0] == str(DATES[7]), "unfilled order must be retried on the ticker's next bar"


def test_carried_forward_order_is_recorded_as_delayed_with_a_warning():
    res = _run(_flat_prices(drop_b=[6]))
    msgs = [w for w in res["warnings"] if "carried forward" in w]
    assert len(msgs) == 1
    assert f"B decided {DATES[5]} filled {DATES[7]}" in msgs[0]


def test_no_delay_warning_when_every_ticker_has_a_bar_on_execution_day():
    res = _run(_flat_prices())
    assert not [w for w in res["warnings"] if "carried forward" in w or "could not execute" in w]


def test_order_for_ticker_that_never_trades_again_is_reported_never_filled():
    # B's last bar is on the final monthly decision day in range (index 39), so that order has no later bar to fill on
    res = _run(_flat_prices(drop_b=range(6, 39), drop_b_from=40))
    assert _trade_dates(res, "B") == []
    assert any(f"B decided {DATES[39]} never filled" in w for w in res["warnings"])


def test_unfilled_order_replaced_by_a_newer_decision_is_reported_superseded():
    res = _run(_flat_prices(drop_b_from=6))       # the next monthly decision arrives before B has a bar
    assert _trade_dates(res, "B") == []
    assert any("B decided" in w and "superseded" in w for w in res["warnings"])
    assert not any("never filled" in w for w in res["warnings"])


def test_carry_forward_does_not_trade_other_tickers_twice():
    res = _run(_flat_prices(drop_b=[6]))
    a_first_day = [t for t in res["trades"] if t["ticker"] == "A" and t["date"] == str(DATES[6])]
    a_retry_day = [t for t in res["trades"] if t["ticker"] == "A" and t["date"] == str(DATES[7])]
    assert len(a_first_day) == 1 and a_retry_day == []


# ------------------------------------------------------------------ size cap

def _cells(res, tickers=2):
    return len(res["weights"]) * tickers


def test_decision_cell_count_matches_tickers_times_weight_rows(monkeypatch):
    """The cap must count exactly what is stored: set it to the real size (passes) and one below (fails)."""
    res = _run(_flat_prices(), rebalance="daily") if False else run_backtest(
        cfg(strategy="equal_weight", tickers=["A", "B"], start=str(DATES[5]), end=str(DATES[60]), rebalance="daily"),
        _flat_prices(), {}, {})
    cells = _cells(res)
    monkeypatch.setattr(BT, "MAX_DECISION_CELLS", cells)
    run_backtest(cfg(strategy="equal_weight", tickers=["A", "B"], start=str(DATES[5]), end=str(DATES[60]), rebalance="daily"),
                 _flat_prices(), {}, {})
    monkeypatch.setattr(BT, "MAX_DECISION_CELLS", cells - 1)
    with pytest.raises(BacktestError, match="result too large"):
        run_backtest(cfg(strategy="equal_weight", tickers=["A", "B"], start=str(DATES[5]), end=str(DATES[60]), rebalance="daily"),
                     _flat_prices(), {}, {})


def test_default_cap_is_100k_cells():
    assert BT.MAX_DECISION_CELLS == 100_000


def test_oversized_request_is_rejected_before_any_simulation(monkeypatch):
    monkeypatch.setattr(BT, "MAX_DECISION_CELLS", 10)
    monkeypatch.setattr(BT, "_simulate", lambda *a, **k: pytest.fail("simulation must not start for an oversized request"))
    with pytest.raises(BacktestError, match="result too large"):
        run_backtest(cfg(strategy="equal_weight", tickers=["A", "B"], start=str(DATES[5]), end=str(DATES[60]), rebalance="daily"),
                     _flat_prices(), {}, {})


# ------------------------------------------------------------------ DGS3MO warnings

def _rf_warnings(res):
    return [w for w in res["warnings"] if "DGS3MO" in w]


def test_stale_dgs3mo_gives_a_warning_naming_the_last_observation():
    macro = {"DGS3MO": macro_series(DATES[:20], np.full(20, 1.5))}
    res = run_backtest(cfg(strategy="equal_weight", tickers=["A", "B"], start=str(DATES[5]), end=str(DATES[60])),
                       _flat_prices(), {}, macro)
    w = [x for x in _rf_warnings(res) if "ends" in x]
    assert len(w) == 1 and str(DATES[19]) in w[0] and "carried forward" in w[0]


def test_dgs3mo_starting_after_the_backtest_start_gives_a_warning():
    macro = {"DGS3MO": macro_series(DATES[20:], np.full(len(DATES) - 20, 1.5))}
    res = run_backtest(cfg(strategy="equal_weight", tickers=["A", "B"], start=str(DATES[5]), end=str(DATES[60])),
                       _flat_prices(), {}, macro)
    w = [x for x in _rf_warnings(res) if "starts" in x]
    assert len(w) == 1 and str(DATES[20]) in w[0] and "risk-free rate is 0" in w[0]


def test_fully_covering_dgs3mo_gives_no_staleness_or_start_warning():
    macro = {"DGS3MO": macro_series(DATES, np.full(len(DATES), 1.5))}
    res = run_backtest(cfg(strategy="equal_weight", tickers=["A", "B"], start=str(DATES[5]), end=str(DATES[60])),
                       _flat_prices(), {}, macro)
    assert _rf_warnings(res) == []


def test_missing_dgs3mo_warns_that_risk_free_is_zero():
    res = _run(_flat_prices())
    assert any("DGS3MO unavailable" in w for w in res["warnings"])


# ------------------------------------------------------------------ honest strategy reasons

def test_mean_reversion_says_no_recent_bar_for_a_ticker_that_stopped_trading():
    adj = np.column_stack([np.linspace(100, 90, 30), np.full(30, 50.0)])
    has = np.ones((30, 2), bool)
    has[-5:, 1] = False
    out = S.mean_reversion(make_ctx(adj, ["A", "B"], {"window": 20, "entry": 1.0}, has_bar=has))
    assert out["reasons"][1] == "no recent price bar; not eligible"


def test_mean_reversion_says_needs_n_bars_when_history_is_short():
    out = S.mean_reversion(make_ctx(np.linspace(100, 110, 10).reshape(-1, 1), ["A"], {"window": 20, "entry": 1.0}))
    assert out["reasons"][0] == "needs 20 bars of history"


def test_low_vol_says_needs_window_plus_one_bars_when_history_is_short():
    out = S.low_vol(make_ctx(np.linspace(100, 110, 10).reshape(-1, 1), ["A"], {"window": 20}))
    assert out["reasons"][0] == "needs 21 bars of history"


def test_low_vol_says_no_recent_bar_for_a_ticker_that_stopped_trading():
    adj = np.column_stack([np.linspace(100, 120, 40) * (1 + 0.01 * np.sin(np.arange(40))), np.full(40, 50.0)])
    has = np.ones((40, 2), bool)
    has[-5:, 1] = False
    out = S.low_vol(make_ctx(adj, ["A", "B"], {"window": 20}, has_bar=has))
    assert out["reasons"][1] == "no recent price bar; not eligible"


def test_equal_weight_says_no_recent_bar_for_an_ineligible_ticker():
    has = np.ones((10, 2), bool)
    has[-5:, 1] = False
    out = S.equal_weight(make_ctx(np.full((10, 2), 100.0), ["A", "B"], has_bar=has))
    assert out["reasons"][1] == "no recent price bar; not eligible"


# ------------------------------------------------------------------ non-finite parameters

@pytest.mark.parametrize("bad", [float("inf"), float("-inf"), float("nan"), "inf", "NaN", 1e999])
def test_resolve_params_rejects_non_finite_numbers(bad):
    with pytest.raises(ValueError, match="must be a finite number"):
        S.resolve_params("mean_reversion", {"entry": bad})


def test_resolve_params_still_rejects_out_of_range_finite_numbers_with_range_message():
    with pytest.raises(ValueError, match="outside"):
        S.resolve_params("mean_reversion", {"entry": 1e9})


def test_run_backtest_turns_non_finite_params_into_backtest_error():
    with pytest.raises(BacktestError, match="finite"):
        run_backtest(cfg(strategy="mean_reversion", params={"window": float("inf")}, tickers=["A", "B"],
                         start=str(DATES[5]), end=str(DATES[60])), _flat_prices(), {}, {})
