"""ridge_ml: closed-form solution, rank statistics, and walk-forward discipline (no use of returns after t)."""
import numpy as np
import pytest

from app.engine import model
from app.engine.backtest import run_backtest
from helpers import cfg, macro_series, quarterly_facts, random_prices, weekdays

# ------------------------------------------------------------------ numerics


def test_fit_ridge_known_answer_identity_design():
    # X = I (4 samples, 4 features), y = [1,2,3,4], alpha = 1: ym = 2.5; coef = (I + I)^-1 (y - ym) = 0.5 * [-1.5,-0.5,0.5,1.5]
    coef, ym = model.fit_ridge(np.eye(4), np.array([1.0, 2.0, 3.0, 4.0]), 1.0)
    assert ym == pytest.approx(2.5)
    np.testing.assert_allclose(coef, [-0.75, -0.25, 0.25, 0.75], atol=1e-12)


@pytest.mark.parametrize("alpha", [0.01, 1.0, 10.0, 500.0])
def test_fit_ridge_matches_direct_normal_equations(alpha):
    rng = np.random.default_rng(0)
    X = rng.normal(size=(60, 4))
    y = X @ np.array([0.5, -1.0, 0.0, 2.0]) + rng.normal(0, 0.3, 60)
    coef, ym = model.fit_ridge(X, y, alpha)
    # direct normal-equation solution with an explicit inverse
    direct = np.linalg.inv(X.T @ X + alpha * np.eye(4)) @ X.T @ (y - y.mean())
    np.testing.assert_allclose(coef, direct, rtol=1e-9, atol=1e-12)
    assert ym == pytest.approx(y.mean())


def test_fit_ridge_shrinks_with_alpha_and_recovers_ols_at_tiny_alpha():
    rng = np.random.default_rng(1)
    X = rng.normal(size=(200, 3))
    X -= X.mean(axis=0)
    beta = np.array([1.0, -2.0, 0.5])
    y = X @ beta
    c_small, _ = model.fit_ridge(X, y, 1e-9)
    np.testing.assert_allclose(c_small, beta, atol=1e-6)
    norms = [np.linalg.norm(model.fit_ridge(X, y, a)[0]) for a in (1, 10, 100, 1e4)]
    assert norms == sorted(norms, reverse=True) and norms[-1] < 0.05 * np.linalg.norm(beta)


def test_rank_avg_handles_ties_with_average_ranks():
    np.testing.assert_allclose(model.rank_avg(np.array([3.0, 1.0, 2.0, 2.0, 5.0])), [3.0, 0.0, 1.5, 1.5, 4.0])


def test_spearman_known_values_and_degenerate_cases():
    a = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    assert model.spearman(a, a ** 3) == pytest.approx(1.0)
    assert model.spearman(a, -a) == pytest.approx(-1.0)
    assert model.spearman(a, np.array([2.0, 1.0, 4.0, 3.0, 6.0, 5.0])) == pytest.approx(1 - 6 * 6 / (6 * 35))   # 1 - 6*sum(d^2)/(n(n^2-1))
    assert model.spearman(a[:4], a[:4]) is None                    # fewer than MIN_NAMES
    assert model.spearman(a, np.ones(6)) is None                   # constant -> undefined, not NaN


def test_spearman_is_always_within_minus_one_and_one():
    rng = np.random.default_rng(2)
    for _ in range(200):
        n = int(rng.integers(5, 30))
        v = model.spearman(rng.normal(size=n), rng.normal(size=n) if rng.random() < 0.5 else rng.integers(0, 3, n).astype(float))
        assert v is None or -1.0 <= v <= 1.0


def test_zscore_cross_section_standardises_and_zeroes_non_finite():
    F = np.array([[1.0, 5.0], [2.0, np.nan], [3.0, 5.0], [4.0, 7.0], [5.0, 1.0], [6.0, 2.0]])
    Z = model.zscore_cross_section(F)
    assert Z[:, 0].mean() == pytest.approx(0.0) and Z[:, 0].std() == pytest.approx(1.0)
    assert Z[1, 1] == 0.0                                           # NaN -> cross-sectional mean (0)
    ok = np.isfinite(F[:, 1])
    assert Z[ok, 1].mean() == pytest.approx(0.0, abs=1e-12)
    assert np.all(model.zscore_cross_section(np.full((6, 1), 3.0)) == 0.0)      # zero variance column
    assert np.all(model.zscore_cross_section(F[:3]) == 0.0)                      # fewer than MIN_NAMES


# ------------------------------------------------------------------ walk-forward discipline

N = 1500
DATES = weekdays("2015-01-05", N)
TICKERS = ["A", "B", "C", "D", "E", "F", "G", "H"]


def _inputs():
    prices = random_prices(DATES, TICKERS + ["SPY"], seed=33, vol=0.014,
                           drifts={t: 0.0002 * (k - 3) for k, t in enumerate(TICKERS)})
    funds = {t: {"cik": 100 + k, "eps": quarterly_facts(2014, 26, 0.5 + 0.2 * k), "splits": []} for k, t in enumerate(TICKERS[:4])}
    macro = {"DGS3MO": macro_series(DATES, np.full(N, 1.5))}
    return prices, funds, macro


def _config(start_i=300, end_i=N - 1, **kw):
    return cfg(strategy="ridge_ml", params={"n": 3, "alpha": 10.0}, tickers=TICKERS, start=str(DATES[start_i]), end=str(DATES[end_i]),
               rebalance="monthly", **kw)


def _perturb_returns_after(prices, k, seed):
    rng = np.random.default_rng(seed)
    out = {}
    for t, p in prices.items():
        q = {key: np.array(v, copy=True) for key, v in p.items()}
        g = np.exp(np.cumsum(rng.normal(0.0, 0.05, len(p["dates"]) - k - 1)))
        for key in ("open", "high", "low", "close", "adj_close"):
            q[key][k + 1:] = q[key][k + 1:] * g
        out[t] = q
    return out


@pytest.fixture(scope="module")
def base_run():
    prices, funds, macro = _inputs()
    return prices, funds, macro, run_backtest(_config(), prices, funds, macro)


def test_ridge_trains_and_reports_information_coefficients_within_bounds(base_run):
    _, _, _, res = base_run
    m = res["model"]
    assert m["n_train_months"] >= 24
    assert len(m["ic_by_month"]) >= 12
    assert all(-1.0 <= x["ic"] <= 1.0 for x in m["ic_by_month"])
    assert -1.0 <= m["mean_ic"] <= 1.0
    assert m["mean_ic"] == pytest.approx(np.mean([x["ic"] for x in m["ic_by_month"]]), abs=1e-5)
    held = [w for w in res["weights"] if w["weights"]]
    assert held, "the model never held anything"
    assert all(len(w["weights"]) == 3 and sum(w["weights"].values()) == pytest.approx(1.0, abs=1e-5) for w in held)


def test_ridge_ic_dates_are_decision_dates_and_each_scores_a_realised_month(base_run):
    _, _, _, res = base_run
    decision_dates = {w["date"] for w in res["weights"]}
    ic_dates = [x["date"] for x in res["model"]["ic_by_month"]]
    assert set(ic_dates) <= decision_dates
    assert ic_dates == sorted(ic_dates) and len(set(ic_dates)) == len(ic_dates)


def test_ridge_predictions_at_t_unchanged_when_returns_after_t_are_perturbed(base_run):
    prices, funds, macro, base = base_run
    di = 1000
    D = str(DATES[di])
    pert = run_backtest(_config(), _perturb_returns_after(prices, di, seed=8), funds, macro)
    before = lambda r: [e for e in r["decision_log"] if e["date"] <= D]
    trained = [e for e in before(base) if e["decisions"][0]["signals"].get("predicted_return") is not None]
    assert len(trained) >= 10, "scenario must have trained model decisions before D (otherwise the test is vacuous)"
    # every logged prediction, rank, coefficient and chosen weight through D is identical (exact equality)
    assert before(base) == before(pert)
    assert [w for w in base["weights"] if w["date"] <= D] == [w for w in pert["weights"] if w["date"] <= D]
    assert [x for x in base["model"]["ic_by_month"] if x["date"] < D][:-1] == [x for x in pert["model"]["ic_by_month"] if x["date"] < D][:-1]
    # non-vacuous: after D the model really does see different data
    assert [e for e in base["decision_log"] if e["date"] > D] != [e for e in pert["decision_log"] if e["date"] > D]


def test_ridge_ic_of_a_prediction_only_uses_prices_through_the_next_month_end(base_run):
    prices, funds, macro, base = base_run
    ics = base["model"]["ic_by_month"]
    k = 20
    ic_date = ics[k]["date"]
    nxt = next(w["date"] for w in base["weights"] if w["date"] > ic_date)
    cut = list(base["dates"]).index(nxt) + (len(DATES) - len(base["dates"]))        # index of `nxt` in the full calendar
    pert = run_backtest(_config(), _perturb_returns_after(prices, cut, seed=9), funds, macro)
    assert pert["model"]["ic_by_month"][k] == ics[k], "IC of month k changed when data after its realisation date changed"


def test_ridge_with_short_history_holds_cash_and_says_why():
    prices, funds, macro = _inputs()
    res = run_backtest(_config(start_i=300, end_i=700), prices, funds, macro)
    assert res["trades"] == []
    assert res["model"]["n_train_months"] < 24 and res["model"]["mean_ic"] is None
    assert any("training months" in w for w in res["warnings"])
    assert "only" in res["decision_log"][-1]["extra"]["status"]


def test_ridge_fewer_than_five_valid_names_holds_cash():
    prices, funds, macro = _inputs()
    few = ["A", "B", "C", "D"]
    res = run_backtest(cfg(strategy="ridge_ml", params={"n": 2}, tickers=few, start=str(DATES[300]), end=str(DATES[-1])),
                       prices, funds, macro)
    assert res["trades"] == []
    assert all("too few tickers" in d["reason"] or "only" in d["reason"] for d in res["decision_log"][-1]["decisions"])
