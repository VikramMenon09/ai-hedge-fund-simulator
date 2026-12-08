"""Engine rule 3: no look-ahead. Decisions at close of t use data <= t; trades execute at the adjusted open of t+1."""
import numpy as np
import pytest

from app.engine.backtest import run_backtest
from app.engine.strategies import STRATEGIES
from helpers import cfg, random_prices, weekdays

TICKERS = ["A", "B", "C", "D", "E"]


def _spy_strategy(seen, mutate=True):
    def spy(ctx):
        K = len(ctx.tickers)
        seen.append({"i": ctx.i, "n_adj": ctx.adj.shape[0], "n_close": ctx.close.shape[0], "n_has": ctx.has_bar.shape[0],
                     "n_dates": len(ctx.dates), "date": ctx.date, "history_intact": bool(ctx.has_bar.all() and (ctx.adj > 0).all() and (ctx.close > 0).all()), "last_date": ctx.dates[-1], "last_adj": ctx.adj[-1].copy(),
                     "month_end_max": int(ctx.month_ends.max()) if len(ctx.month_ends) else -1,
                     "macro_max": {k: str(v["dates"].max()) for k, v in ctx._macro.items() if len(v["dates"])}})
        if mutate:
            ctx.adj[:] = -1.0       # the engine must hand out copies; scribbling here must not corrupt the simulation
            ctx.close[:] = -1.0
            ctx.has_bar[:] = False
        return {"weights": np.full(K, 1.0 / K), "signals": [{} for _ in range(K)], "reasons": [""] * K, "extra": {}, "src": [None] * K}
    return spy


def _register(monkeypatch, name, fn, uses=("prices",)):
    monkeypatch.setitem(STRATEGIES, name, dict(name=name, kind="rule", fn=fn, uses=list(uses), params=[], description="spy"))


def test_strategy_only_receives_data_up_to_decision_date(monkeypatch):
    dates = weekdays("2020-01-06", 70)
    prices = random_prices(dates, ["A", "B", "SPY"], seed=1)
    macro = {"T10Y2Y": {"dates": dates, "values": np.linspace(-1, 1, len(dates))}}
    seen = []
    _register(monkeypatch, "spy", _spy_strategy(seen), uses=("prices", "macro"))
    start_i, end_i = 10, 60
    res = run_backtest(cfg(strategy="spy", tickers=["A", "B"], start=str(dates[start_i]), end=str(dates[end_i]),
                           rebalance="daily"), prices, {}, macro)
    # one decision per day from start to end-1 (the decision on the last day could never be executed)
    assert [s["i"] for s in seen] == list(range(start_i, end_i))
    for s in seen:
        i = s["i"]
        assert s["n_adj"] == s["n_close"] == s["n_has"] == s["n_dates"] == i + 1, "array longer than index <= t"
        assert s["date"] == s["last_date"] == str(dates[i])
        assert s["month_end_max"] <= i
        assert s["history_intact"], "earlier rows were corrupted by a previous strategy call: arrays are shared, not copies"
        # the last row handed over is the adjusted close of t itself
        assert s["last_adj"][0] == pytest.approx(prices["A"]["adj_close"][i])
        assert s["last_adj"][1] == pytest.approx(prices["B"]["adj_close"][i])
        # macro observations dated t or later are never visible
        assert np.datetime64(s["macro_max"]["T10Y2Y"]) < np.datetime64(s["date"])
    # mutating the handed-over arrays must not change the simulation (copies, not views of the full array)
    seen2 = []
    _register(monkeypatch, "spy2", _spy_strategy(seen2, mutate=False))
    clean = run_backtest(cfg(strategy="spy2", tickers=["A", "B"], start=str(dates[start_i]), end=str(dates[end_i]),
                             rebalance="daily"), prices, {}, macro)
    assert res["equity"] == clean["equity"]
    assert res["trades"] == clean["trades"]


def _universe(n=1000):
    dates = weekdays("2016-01-04", n)
    prices = random_prices(dates, TICKERS + ["SPY"], seed=11,
                           drifts={"A": 0.0008, "B": 0.0004, "C": 0.0, "D": -0.0003, "E": 0.0006}, vol=0.015)
    return dates, prices


def _perturb_after(prices, k, seed):
    """Multiply every price field of every ticker at index > k by an independent random path. Adj factor ratios are kept."""
    rng = np.random.default_rng(seed)
    out = {}
    for t, p in prices.items():
        q = {key: np.array(v, copy=True) for key, v in p.items()}
        m = len(p["dates"]) - (k + 1)
        g = np.exp(np.cumsum(rng.normal(0.0, 0.06, m)) + rng.normal(0, 0.3))
        for key in ("open", "high", "low", "close", "adj_close"):
            q[key][k + 1:] = q[key][k + 1:] * g
        out[t] = q
    return out


def _pick_decision_with_trade_next_day(res):
    dates = res["dates"]
    trade_days = {t["date"] for t in res["trades"]}
    cand = [w["date"] for w in res["weights"] if w["date"] in dates and dates.index(w["date"]) > 330
            and dates[dates.index(w["date"]) + 1] in trade_days]
    assert len(cand) >= 3, "scenario produced too few decision dates followed by trades"
    return cand[len(cand) // 2]


@pytest.mark.parametrize("strategy,params,schedule", [
    ("momentum", {"n": 2}, "monthly"),
    ("sma_cross", {"fast": 20, "slow": 60}, "monthly"),
    ("sma_cross", {"fast": 10, "slow": 30}, "daily"),
    ("low_vol", {"window": 30}, "weekly"),
    ("mean_reversion", {"window": 20, "entry": 0.5}, "daily"),
])
def test_perturbing_prices_after_D_leaves_earlier_decisions_and_trades_unchanged(strategy, params, schedule):
    dates, prices = _universe()
    base_cfg = dict(strategy=strategy, params=params, tickers=TICKERS, start=str(dates[300]), end=str(dates[-1]), rebalance=schedule)
    base = run_backtest(cfg(**base_cfg), prices, {}, {})
    D = _pick_decision_with_trade_next_day(base)
    di = base["dates"].index(D)
    D1 = base["dates"][di + 1]

    # Variant 1: change everything strictly after D (this includes the open of D+1).
    p1 = run_backtest(cfg(**base_cfg), _perturb_after(prices, 300 + di, seed=5), {}, {})
    # Variant 2: change everything strictly after D+1 (the D+1 bar is intact).
    p2 = run_backtest(cfg(**base_cfg), _perturb_after(prices, 300 + di + 1, seed=6), {}, {})

    def upto(res, last):
        return [w for w in res["weights"] if w["date"] <= last]

    assert upto(base, D) and upto(base, D) == upto(p1, D) == upto(p2, D), "a weight decided on or before D changed"
    assert upto(base, D1) == upto(p2, D1)
    # trades executed through D itself are identical, every field
    assert [t for t in base["trades"] if t["date"] <= D] == [t for t in p1["trades"] if t["date"] <= D]
    # (trade sizes on D+1 legitimately depend on the D+1 open, which variant 1 moved; the target weights are what must not change)
    # With the D+1 bar left intact, every trade through D+1 is identical, price and size included
    assert [t for t in base["trades"] if t["date"] <= D1] == [t for t in p2["trades"] if t["date"] <= D1]
    # equity through D is identical as well (valued on unchanged prices)
    assert base["equity"][: di + 1] == p1["equity"][: di + 1]
    # non-vacuous: the perturbation really changed the future
    assert base["equity"] != p1["equity"]
    assert base["trades"] != p1["trades"]


def test_trades_execute_at_adjusted_open_of_next_day_after_decision():
    dates, prices = _universe(700)
    res = run_backtest(cfg(strategy="equal_weight", tickers=TICKERS, start=str(dates[300]), end=str(dates[-1]), rebalance="weekly"),
                       prices, {}, {})
    cal = [str(d) for d in dates]
    decision_dates = {w["date"] for w in res["weights"]}
    assert res["trades"], "scenario needs trades"
    for t in res["trades"]:
        j = cal.index(t["date"])
        assert cal[j - 1] in decision_dates, f"trade on {t['date']} not preceded by a decision on the prior trading day"
        p = prices[t["ticker"]]
        adj_open = p["open"][j] * p["adj_close"][j] / p["close"][j]
        assert t["price"] == pytest.approx(adj_open, rel=1e-7)
        # and it is NOT the same-day close or the decision-day close
        assert abs(t["price"] - p["adj_close"][j - 1]) > 1e-9
    first = min(t["date"] for t in res["trades"])
    assert first == cal[301], "first trades happen on the day after the start decision"
