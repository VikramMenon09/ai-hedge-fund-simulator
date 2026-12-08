"""Engine rule 11: same inputs -> identical result and data_hash; changed data -> different hash."""
import copy

import numpy as np
import pytest

from app.engine.backtest import run_backtest
from helpers import cfg, macro_series, quarterly_facts, random_prices, weekdays

DATES = weekdays("2018-01-01", 520)
TICKERS = ["A", "B", "C", "SPY"]


def _inputs():
    prices = random_prices(DATES, TICKERS, seed=21)
    macro = {"DGS3MO": macro_series(DATES, np.full(len(DATES), 2.0)), "T10Y2Y": macro_series(DATES, np.sin(np.arange(len(DATES)) / 30.0))}
    funds = {t: {"cik": 1, "eps": quarterly_facts(2017, 12, 1.0 + 0.1 * j), "splits": []} for j, t in enumerate(["A", "B", "C"])}
    return prices, macro, funds


def _config(strategy="sma_cross", **kw):
    params = {"sma_cross": {"fast": 10, "slow": 50}}.get(strategy, {})
    return cfg(strategy=strategy, params=params, tickers=["A", "B", "C"], start=str(DATES[300]), end=str(DATES[-1]), **kw)


@pytest.mark.parametrize("strategy", ["sma_cross", "momentum", "value_ey", "macro_regime", "ridge_ml"])
def test_same_inputs_give_identical_results_and_hash(strategy):
    prices, macro, funds = _inputs()
    a = run_backtest(_config(strategy), copy.deepcopy(prices), copy.deepcopy(funds), copy.deepcopy(macro))
    b = run_backtest(_config(strategy), copy.deepcopy(prices), copy.deepcopy(funds), copy.deepcopy(macro))
    assert a == b
    assert a["data_hash"] == b["data_hash"] and len(a["data_hash"]) == 64


def test_run_does_not_mutate_its_inputs():
    prices, macro, funds = _inputs()
    before = copy.deepcopy((prices, macro, funds))
    run_backtest(_config("value_ey"), prices, funds, macro)
    for t in prices:
        for k, v in prices[t].items():
            np.testing.assert_array_equal(v, before[0][t][k])
    assert funds == before[2]


def test_changed_price_changes_hash_but_price_after_end_does_not():
    prices, macro, funds = _inputs()
    base = run_backtest(_config(), prices, funds, macro)["data_hash"]
    p2 = copy.deepcopy(prices)
    p2["B"]["adj_close"][100] *= 1.0001            # inside the data window used
    assert run_backtest(_config(), p2, funds, macro)["data_hash"] != base
    p3 = copy.deepcopy(prices)
    p3["A"]["open"][50] += 0.01                    # even an old open price changes the hash
    assert run_backtest(_config(), p3, funds, macro)["data_hash"] != base
    cut = _config(); cut["end"] = str(DATES[400])
    p4 = copy.deepcopy(prices)
    p4["A"]["adj_close"][450] *= 2.0               # after the end date: not part of the data used
    assert run_backtest(cut, p4, funds, macro)["data_hash"] == run_backtest(cut, prices, funds, macro)["data_hash"]


def test_changed_macro_or_fundamentals_change_hash_only_where_used():
    prices, macro, funds = _inputs()
    base_v = run_backtest(_config("value_ey"), prices, funds, macro)["data_hash"]
    f2 = copy.deepcopy(funds)
    f2["A"]["eps"][3]["val"] += 0.5
    assert run_backtest(_config("value_ey"), prices, f2, macro)["data_hash"] != base_v
    # a price-only strategy does not hash fundamentals
    base_s = run_backtest(_config("sma_cross"), prices, funds, macro)["data_hash"]
    assert run_backtest(_config("sma_cross"), prices, f2, macro)["data_hash"] == base_s
    m2 = copy.deepcopy(macro)
    m2["T10Y2Y"]["values"][10] += 1.0
    assert run_backtest(_config("sma_cross"), prices, funds, m2)["data_hash"] != base_s


def test_config_change_changes_results_not_necessarily_data_hash():
    prices, macro, funds = _inputs()
    a = run_backtest(_config(cost_bps=5), prices, funds, macro)
    b = run_backtest(_config(cost_bps=50), prices, funds, macro)
    assert a["data_hash"] == b["data_hash"]          # the hash is about DATA
    assert a["equity"] != b["equity"]
