"""Engine rule 4: fundamentals are point-in-time (usable only when filed < t) + the TTM EPS builder."""
from datetime import date

import numpy as np
import pytest

from app.engine import model
from app.engine.backtest import run_backtest
from app.engine.fundamentals import QuarterlyEPS
from helpers import bars, cfg, make_ctx, quarterly_facts, weekdays, weights_by_date


def o(s):
    return date.fromisoformat(s).toordinal()


def fact(start, end, filed, val, form="10-Q", accn="a"):
    return {"form": form, "start": start, "end": end, "filed": filed, "val": val, "accn": accn}


# 2019: Q1 = 1.0 (3-month fact), H1 YTD = 2.2, 9M YTD = 3.6, FY = 5.0   ->  Q2 = 1.2, Q3 = 1.4, Q4 = 5.0 - 3.6 = 1.4
YTD = [
    fact("2019-01-01", "2019-03-31", "2019-05-01", 1.0, accn="q1"),
    fact("2019-01-01", "2019-06-30", "2019-08-01", 2.2, accn="h1"),
    fact("2019-01-01", "2019-09-30", "2019-11-01", 3.6, accn="9m"),
    fact("2019-01-01", "2019-12-31", "2020-02-15", 5.0, form="10-K", accn="fy"),
]


def test_ttm_from_ytd_facts_derives_q2_q3_and_q4_as_annual_minus_three_quarters():
    q = QuarterlyEPS(YTD)
    ends = {x["e"]: x["val"] for x in q.quarters}
    assert ends[o("2019-03-31")] == pytest.approx(1.0)
    assert ends[o("2019-06-30")] == pytest.approx(1.2)          # 2.2 - 1.0
    assert ends[o("2019-09-30")] == pytest.approx(1.4)          # 3.6 - 2.2
    assert ends[o("2019-12-31")] == pytest.approx(1.4)          # 5.0 - (1.0 + 1.2 + 1.4)
    v, info = q.ttm(o("2020-02-16"))
    assert v == pytest.approx(5.0)                              # 1.0 + 1.2 + 1.4 + 1.4
    assert info["accn"] == "fy" and info["filed"] == "2020-02-15" and info["period_end"] == "2019-12-31"


def test_ttm_requires_filed_strictly_before_t():
    q = QuarterlyEPS(YTD)
    assert q.ttm(o("2020-02-15"))[0] is None, "a fact filed ON t must not be usable at t"
    assert q.ttm(o("2020-02-14"))[0] is None, "period end (2019-12-31) is long past but the 10-K was not filed yet"
    assert q.ttm(o("2020-02-16"))[0] == pytest.approx(5.0)
    # before Q4 is filed only three quarters exist
    assert q.ttm(o("2019-12-01"))[0] is None


def test_ttm_rolls_forward_with_direct_quarterly_fact():
    facts = YTD + [fact("2020-01-01", "2020-03-31", "2020-05-01", 1.5)]
    q = QuarterlyEPS(facts)
    assert q.ttm(o("2020-05-01"))[0] == pytest.approx(5.0)            # new quarter filed ON the day: not usable yet
    assert q.ttm(o("2020-05-02"))[0] == pytest.approx(1.2 + 1.4 + 1.4 + 1.5)


def test_ttm_missing_quarter_gives_no_value_never_a_guess():
    no_9m = [f for f in YTD if f["accn"] != "9m"]
    q = QuarterlyEPS(no_9m)
    # Q3 cannot be derived and Q4 (annual minus THREE quarters) cannot be derived either
    assert q.ttm(o("2020-03-01"))[0] is None
    assert q.ttm(o("2021-01-01"))[0] is None


def test_ttm_gap_between_quarters_gives_none():
    # Q1, Q2 and Q4 direct facts but Q3 missing: last four filed quarters are not consecutive
    facts = [fact("2019-01-01", "2019-03-31", "2019-05-01", 1.0), fact("2019-04-01", "2019-06-30", "2019-08-01", 1.0),
             fact("2019-10-01", "2019-12-31", "2020-02-10", 1.0), fact("2020-01-01", "2020-03-31", "2020-05-01", 1.0)]
    assert QuarterlyEPS(facts).ttm(o("2020-06-01"))[0] is None


def test_ttm_stale_latest_quarter_gives_none():
    q = QuarterlyEPS(quarterly_facts(2018, 4, 1.0))           # last period end 2018-12-31
    assert q.ttm(o("2019-03-01"))[0] == pytest.approx(4.0)
    assert q.ttm(o("2019-08-01"))[0] is None                  # > 210 days since the last period end


def test_ttm_ignores_other_forms_and_incomplete_rows():
    facts = quarterly_facts(2018, 4, 1.0)
    junk = [dict(facts[0], form="8-K", val=999.0), dict(facts[1], filed=None), dict(facts[2], start=None)]
    assert QuarterlyEPS(facts + junk).ttm(o("2019-03-01"))[0] == pytest.approx(4.0)


def test_ttm_rebases_eps_filed_before_a_split():
    # 2-for-1 split on 2019-01-15: EPS filed before it is halved so it is comparable with post-split filings.
    facts = quarterly_facts(2018, 4, 2.0, filed_override={0: "2018-05-01", 1: "2018-08-01", 2: "2018-11-01", 3: "2019-02-20"})
    q = QuarterlyEPS(facts, splits=[("2019-01-15", 2.0)])
    # first three filed before the split -> 2.0 / 2 = 1.0 each; the 10-K filed after it stays 2.0
    assert q.ttm(o("2019-03-01"))[0] == pytest.approx(1.0 + 1.0 + 1.0 + 2.0)


# ------------------------------------------------------------------ through the engine / strategy layer

def _value_universe():
    """A: prompt filings, TTM 4.0.  B: low TTM (2.0) until its 2019Q4 10-K (EPS 10.0) is filed on 2020-02-12."""
    dates = weekdays("2020-01-02", 45)
    px = np.full(len(dates), 100.0)
    prices = {t: bars(dates, px) for t in ("A", "B", "SPY")}
    a = quarterly_facts(2018, 8, 1.0, lag_days=40)                     # 2018Q1 .. 2019Q4, last filed 2020-02-09
    b = quarterly_facts(2018, 8, lambda q: 10.0 if q == 7 else 0.5, filed_override={7: "2020-02-12"})
    funds = {"A": {"cik": 1, "eps": a, "splits": []}, "B": {"cik": 2, "eps": b, "splits": []}}
    return dates, prices, funds


def test_value_ey_does_not_see_a_fact_before_its_filed_date_even_though_period_ended_long_ago():
    dates, prices, funds = _value_universe()
    res = run_backtest(cfg(strategy="value_ey", params={"n": 1}, tickers=["A", "B"], start="2020-01-02", end=str(dates[-1]),
                           rebalance="daily"), prices, funds, {})
    w = weights_by_date(res)
    # TTM A = 4.0 -> EY 0.04.  TTM B before the late filing = 2.0 (EY 0.02): A wins.  After: 0.5*3 + 10 = 11.5 -> B wins.
    assert w["2020-02-11"] == {"A": 1.0}
    assert w["2020-02-12"] == {"A": 1.0}, "fact filed on 2020-02-12 must not be usable on 2020-02-12"
    assert w["2020-02-13"] == {"B": 1.0}, "fact filed on 2020-02-12 must be usable on 2020-02-13"


def test_value_ey_signal_and_source_trace_to_filing():
    dates, prices, funds = _value_universe()
    res = run_backtest(cfg(strategy="value_ey", params={"n": 1}, tickers=["A", "B"], start="2020-01-02", end=str(dates[-1]),
                           rebalance="daily"), prices, funds, {})
    day = next(e for e in res["decision_log"] if e["date"] == "2020-02-20")
    b = next(d for d in day["decisions"] if d["ticker"] == "B")
    assert b["signals"]["earnings_yield"] == pytest.approx(0.115)       # 11.5 / 100
    assert b["src"][0]["url"] == "https://www.sec.gov/Archives/edgar/data/2/acc7/"      # accession dashes stripped, CIK as int
    assert "TTM diluted EPS through period ending 2019-12-31" in b["src"][0]["detail"]


def _feature_ctx(facts, idx_date):
    dates = weekdays("2019-12-20", 40)
    T = len(dates)
    adj = np.full((T, 2), 100.0)
    eps = {"A": QuarterlyEPS(facts)}
    i = [str(d) for d in dates].index(idx_date)
    ctx = make_ctx(adj[: i + 1], ["A", "Z"], dates=dates[: i + 1], eps=eps)
    return ctx


def test_ridge_earnings_yield_feature_changes_only_after_filing():
    facts = quarterly_facts(2018, 8, lambda q: 10.0 if q == 7 else 1.0, filed_override={7: "2020-02-03"})
    c_on = _feature_ctx(facts, "2020-02-03")
    c_next = _feature_ctx(facts, "2020-02-04")
    F_on, _ = model.features_at(c_on, c_on.i)
    F_next, _ = model.features_at(c_next, c_next.i)
    assert F_on[0, 3] == pytest.approx((1.0 + 1.0 + 1.0 + 1.0) / 100.0)      # 2018Q4-2019Q3, 2019Q4 (EPS 10) not yet filed
    assert F_next[0, 3] == pytest.approx((1.0 + 1.0 + 1.0 + 10.0) / 100.0)   # filed 2020-02-03 < 2020-02-04


def test_ctx_ey_refuses_to_look_beyond_the_decision_date():
    facts = quarterly_facts(2018, 8, 1.0)
    ctx = _feature_ctx(facts, "2020-02-04")
    with pytest.raises(IndexError, match="look-ahead"):
        ctx.ey(0, ctx.i + 1)
    assert ctx.ey(0, ctx.i)[0] == pytest.approx(0.04)
