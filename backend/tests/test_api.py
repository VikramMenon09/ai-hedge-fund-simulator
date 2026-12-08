"""HTTP API through FastAPI's TestClient against a temp database with synthetic data. No network, no live server."""
import csv
import io
import json

import pytest

from app import main
from conftest import MARKET_DATES

LAST = str(MARKET_DATES[-1])
BODY = {"strategy": "equal_weight", "tickers": ["AAPL", "MSFT"], "start": "2020-02-20", "end": LAST, "initial_capital": 100000,
        "cost_bps": 5, "slippage_bps": 5, "rebalance": "monthly", "benchmark": "SPY"}

RESULT_FIELDS = {"id", "name", "created_at", "config", "data_hash", "label", "sources", "dates", "equity", "benchmark_equity", "cash",
                 "drawdown", "metrics", "benchmark_metrics", "weights", "trades", "positions", "model", "warnings", "disclaimer"}
METRIC_FIELDS = {"total_return", "cagr", "volatility", "sharpe", "sortino", "max_drawdown", "max_drawdown_date", "turnover", "trades",
                 "total_costs", "alpha", "beta", "final_equity", "risk_free_note"}


def post(api, **over):
    return api.post("/api/backtests", json={**BODY, **over})


# ------------------------------------------------------------------ health / reference data

def test_health(api):
    r = api.get("/api/health")
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "ok" and j["db"] == "ok" and j["version"]
    assert j["data"]["tickers_with_prices"] == 3 and j["data"]["last_price_date"] == LAST
    assert j["data"]["fundamentals_tickers"] == 2 and j["data"]["macro_series"] == 2
    assert j["keys"] == {"alphavantage": False, "anthropic": False, "fred": False}


def test_startup_does_not_ingest_when_data_exists(api):
    assert api.ingest_calls == []


def test_startup_kicks_off_ingest_when_database_is_empty(empty_api):
    assert len(empty_api.ingest_calls) == 1                     # the stub stood in for the real background ingest
    assert empty_api.get("/api/health").json()["data"]["tickers_with_prices"] == 0


def test_strategies_lists_the_nine_with_contract_fields(api):
    r = api.get("/api/strategies")
    assert r.status_code == 200
    s = r.json()
    assert len(s) == 9
    assert {x["id"] for x in s} == {"buy_hold", "equal_weight", "sma_cross", "momentum", "mean_reversion", "low_vol", "value_ey",
                                    "macro_regime", "ridge_ml"}
    for x in s:
        assert set(x) == {"id", "name", "kind", "description", "uses", "params"}
        for p in x["params"]:
            assert set(p) == {"name", "type", "default", "min", "max", "help"}


def test_universe_prices_macro_and_fundamentals_endpoints(api):
    u = {x["ticker"]: x for x in api.get("/api/universe").json()}
    assert u["SPY"]["is_benchmark"] and u["SPY"]["bars"] == len(MARKET_DATES) and u["SPY"]["label"] == "historical"
    assert u["JNJ"]["bars"] == 0 and u["JNJ"]["label"] == "unavailable"
    p = api.get("/api/prices/aapl", params={"start": "2020-01-02", "end": "2020-01-10"}).json()
    assert [r["date"] for r in p["rows"]] == ["2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07", "2020-01-08", "2020-01-09", "2020-01-10"]
    assert api.get("/api/prices/NOPE").status_code == 404
    assert api.get("/api/prices/AAPL", params={"start": "not-a-date"}).status_code == 422
    m = {x["id"]: x for x in api.get("/api/macro").json()}
    assert m["DGS3MO"]["last_value"] == 1.5 and m["VIXCLS"]["label"] == "unavailable"
    assert api.get("/api/macro/T10Y2Y").json()["rows"][0]["value"] == 0.5
    assert api.get("/api/macro/XXXX").status_code == 404
    f = api.get("/api/fundamentals/AAPL").json()
    assert f["cik"] == 320193 and f["facts"] and f["facts"][0]["metric"] == "eps_diluted" and f["facts"][0]["url"].startswith("https://www.sec.gov/")


# ------------------------------------------------------------------ POST /api/backtests

def test_post_backtest_returns_contract_fields_and_sane_values(api):
    r = post(api)
    assert r.status_code == 200, r.text
    j = r.json()
    assert RESULT_FIELDS <= set(j)
    assert set(j["metrics"]) >= METRIC_FIELDS
    assert set(j["benchmark_metrics"]) >= {"total_return", "cagr", "volatility", "sharpe", "max_drawdown"}
    assert j["label"] == "historical" and j["model"] is None and j["disclaimer"]
    n = len(j["dates"])
    assert n >= 30 and all(len(j[k]) == n for k in ("equity", "benchmark_equity", "cash", "drawdown"))
    assert j["equity"][0] == 100000.0 and j["benchmark_equity"][0] == 100000.0
    assert j["config"]["strategy"] == "equal_weight" and j["config"]["tickers"] == ["AAPL", "MSFT"] and j["config"]["benchmark"] == "SPY"
    assert j["metrics"]["trades"] == len(j["trades"]) > 0
    assert {"date", "ticker", "side", "shares", "price", "notional", "cost"} <= set(j["trades"][0])
    assert {"ticker", "shares", "price", "value", "weight"} <= set(j["positions"][0])
    names = [s["name"] for s in j["sources"]]
    assert any("AAPL" in n for n in names) and any("SPY" in n for n in names) and any("DGS3MO" in n for n in names)
    assert all(set(s) == {"name", "url", "retrieved_at"} for s in j["sources"])
    assert j["id"] and j["name"].startswith("Equal weight")


def test_post_backtest_uses_saved_settings_when_fields_omitted(api):
    assert api.put("/api/settings", json={"cost_bps": 0, "slippage_bps": 0, "rebalance": "weekly", "initial_capital": 50000}).status_code == 200
    j = api.post("/api/backtests", json={"strategy": "equal_weight", "tickers": ["AAPL"], "start": "2020-02-20", "end": LAST}).json()
    assert j["config"]["cost_bps"] == 0 and j["config"]["rebalance"] == "weekly" and j["config"]["initial_capital"] == 50000
    assert j["metrics"]["total_costs"] == 0


def test_post_backtest_runs_every_strategy(api):
    for sid, extra in [("buy_hold", {}), ("sma_cross", {"params": {"fast": 5, "slow": 20}}), ("momentum", {}), ("mean_reversion", {}),
                       ("low_vol", {"params": {"window": 20}}), ("value_ey", {"params": {"n": 1}}), ("macro_regime", {}),
                       ("ridge_ml", {})]:
        r = post(api, strategy=sid, **extra)
        assert r.status_code == 200, (sid, r.text)
        assert r.json()["config"]["strategy"] == sid


@pytest.mark.parametrize("over,needle", [
    ({"start": "2020-06-01", "end": "2020-06-01"}, "start must be before end"),
    ({"start": "2020-06-02", "end": "2020-05-01"}, "start must be before end"),
    ({"tickers": ["ZZZZ"]}, "not in the universe: ZZZZ"),
    ({"benchmark": "QQQ"}, "not in the universe: QQQ"),
    ({"cost_bps": 201}, "cost_bps"),
    ({"cost_bps": -1}, "cost_bps"),
    ({"slippage_bps": 500}, "slippage_bps"),
    ({"initial_capital": 999}, "initial_capital"),
    ({"strategy": "nonsense"}, "unknown strategy"),
    ({"params": {"n": 5}}, "unknown parameter"),
    ({"strategy": "momentum", "params": {"n": 99}}, "outside"),
    ({"strategy": "sma_cross", "params": {"fast": 60, "slow": 20}}, "fast < slow"),
    ({"start": "2020-03-02", "end": "2020-03-13"}, "fewer than 30 trading days"),
    ({"tickers": []}, "tickers"),
    ({"tickers": [f"T{i}" for i in range(51)]}, "tickers"),
    ({"rebalance": "hourly"}, "rebalance"),
    ({"start": "garbage"}, "start"),
])
def test_post_backtest_validation_errors_are_422_with_detail(api, over, needle):
    r = post(api, **over)
    assert r.status_code == 422, r.text
    assert needle in r.json()["detail"]


def test_cost_bps_boundary_200_is_accepted(api):
    assert post(api, cost_bps=200, slippage_bps=200).status_code == 200


def test_409_when_no_price_data_has_been_ingested(empty_api):
    r = empty_api.post("/api/backtests", json={**BODY, "tickers": ["AAPL"]})
    assert r.status_code == 409
    assert "No price data" in r.json()["detail"]


def test_422_when_only_some_tickers_have_prices(api):
    r = post(api, tickers=["AAPL", "JNJ"])              # JNJ is in the universe but has no bars
    assert r.status_code == 422 and "no price data for: JNJ" in r.json()["detail"]


# ------------------------------------------------------------------ saved runs

def test_saved_run_is_retrievable_listable_searchable_and_deletable(api):
    a = post(api, name="Alpha run").json()
    b = post(api, strategy="low_vol", params={"window": 20}, name="Bravo").json()
    got = api.get(f"/api/backtests/{a['id']}")
    assert got.status_code == 200 and got.json() == a
    lst = api.get("/api/backtests").json()
    assert [x["id"] for x in lst] == [b["id"], a["id"]]                       # newest first
    assert set(lst[0]) == {"id", "name", "strategy", "created_at", "start", "end", "metrics", "benchmark_metrics"}
    assert set(lst[0]["metrics"]) == {"cagr", "sharpe", "max_drawdown", "total_return"}
    assert lst[1]["metrics"]["total_return"] == a["metrics"]["total_return"]
    assert [x["id"] for x in api.get("/api/backtests", params={"q": "alph"}).json()] == [a["id"]]        # by name
    assert [x["id"] for x in api.get("/api/backtests", params={"q": "low_vol"}).json()] == [b["id"]]     # by strategy id
    assert api.get("/api/backtests", params={"q": "zzz"}).json() == []
    d = api.delete(f"/api/backtests/{a['id']}")
    assert d.status_code == 200 and d.json() == {"deleted": True}
    assert api.get(f"/api/backtests/{a['id']}").status_code == 404
    assert api.delete(f"/api/backtests/{a['id']}").status_code == 404
    assert [x["id"] for x in api.get("/api/backtests").json()] == [b["id"]]
    assert api.get("/api/backtests/doesnotexist").status_code == 404


def test_q_search_is_literal_not_a_like_pattern(api):
    post(api, name="plain")
    assert api.get("/api/backtests", params={"q": "%"}).json() == [], "'%' must not match everything"
    assert api.get("/api/backtests", params={"q": "_____"}).json() == [], "'_' must not act as a wildcard"


def test_same_request_twice_gives_identical_numbers_and_data_hash(api):
    a, b = post(api).json(), post(api).json()
    assert a["id"] != b["id"] and a["data_hash"] == b["data_hash"]
    for k in ("equity", "trades", "metrics", "weights", "benchmark_equity"):
        assert a[k] == b[k]


# ------------------------------------------------------------------ export

def test_export_equity_trades_and_json(api):
    j = post(api).json()
    e = api.get(f"/api/backtests/{j['id']}/export", params={"kind": "equity"})
    assert e.status_code == 200 and e.headers["content-type"].startswith("text/csv")
    assert f"backtest_{j['id']}_equity.csv" in e.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(e.text)))
    assert rows[0] == ["date", "equity", "benchmark_equity", "cash", "drawdown"]
    assert len(rows) == len(j["dates"]) + 1 and rows[1][0] == j["dates"][0] and float(rows[-1][1]) == j["equity"][-1]
    t = api.get(f"/api/backtests/{j['id']}/export", params={"kind": "trades"})
    trows = list(csv.reader(io.StringIO(t.text)))
    assert trows[0] == ["date", "ticker", "side", "shares", "price", "notional", "cost"] and len(trows) == len(j["trades"]) + 1
    assert trows[1][1] == j["trades"][0]["ticker"]
    js = api.get(f"/api/backtests/{j['id']}/export", params={"kind": "json"})
    assert js.headers["content-type"].startswith("application/json") and js.json() == j
    assert api.get(f"/api/backtests/{j['id']}/export").json() == j               # default kind is json


def test_export_rejects_unknown_kind_and_unknown_id(api):
    j = post(api).json()
    assert api.get(f"/api/backtests/{j['id']}/export", params={"kind": "xml"}).status_code == 422
    assert api.get("/api/backtests/nope/export", params={"kind": "equity"}).status_code == 404


# ------------------------------------------------------------------ explain

def test_explain_returns_decisions_with_sources_and_no_narration_without_key(api):
    j = post(api).json()
    r = api.get(f"/api/backtests/{j['id']}/explain")
    assert r.status_code == 200, r.text
    x = r.json()
    assert set(x) == {"date", "executed_on", "strategy", "summary", "decisions", "narration", "disclaimer"}
    assert x["narration"] is None
    assert x["date"] == j["weights"][-1]["date"] and x["executed_on"] > x["date"] and x["strategy"] == "equal_weight"
    assert {d["ticker"] for d in x["decisions"]} == {"AAPL", "MSFT"}
    for d in x["decisions"]:
        assert set(d) == {"ticker", "action", "weight_before", "weight_after", "reason", "signals", "sources"}
        assert d["action"] in ("buy", "sell", "hold", "skip") and d["reason"]
        assert d["sources"] and all({"name", "url", "detail"} <= set(s) for s in d["sources"])
        assert d["sources"][0]["url"].startswith("https://")
    assert "AAPL" in x["summary"] and x["date"] in x["summary"]


def test_explain_a_specific_rebalance_date_and_error_cases(api):
    j = post(api).json()
    first = j["weights"][0]["date"]
    assert api.get(f"/api/backtests/{j['id']}/explain", params={"date": first}).json()["date"] == first
    bad = api.get(f"/api/backtests/{j['id']}/explain", params={"date": "2020-03-04"})
    assert bad.status_code == 422 and "not a rebalance date" in bad.json()["detail"]
    assert api.get(f"/api/backtests/{j['id']}/explain", params={"date": "xx"}).status_code == 422
    assert api.get("/api/backtests/nope/explain").status_code == 404


def test_explain_value_strategy_cites_the_edgar_filing(api):
    j = post(api, strategy="value_ey", params={"n": 1}, start="2020-02-20").json()
    x = api.get(f"/api/backtests/{j['id']}/explain").json()
    held = [d for d in x["decisions"] if d["weight_after"] and d["weight_after"] > 0]
    assert held
    edgar = [s for d in held for s in d["sources"] if "EDGAR" in s["name"]]
    assert edgar and edgar[0]["url"].startswith("https://www.sec.gov/Archives/edgar/data/")
    assert "TTM diluted EPS" in edgar[0]["detail"]
    assert "earnings_yield" in held[0]["signals"]


def test_explain_macro_strategy_cites_fred_and_regime(api):
    j = post(api, strategy="macro_regime").json()
    x = api.get(f"/api/backtests/{j['id']}/explain").json()
    assert "Regime is" in x["summary"]
    assert any("FRED T10Y2Y" in s["name"] for d in x["decisions"] for s in d["sources"])


# ------------------------------------------------------------------ settings

def test_settings_round_trip_and_never_expose_key_values(api, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-SECRET-VALUE-123")
    monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "AV-SECRET-456")
    g = api.get("/api/settings")
    assert g.status_code == 200
    j = g.json()
    assert set(j) == {"initial_capital", "cost_bps", "slippage_bps", "rebalance", "benchmark", "sec_user_agent", "keys"}
    assert j["keys"] == {"alphavantage": True, "anthropic": True, "fred": False}
    assert (j["initial_capital"], j["cost_bps"], j["slippage_bps"], j["rebalance"], j["benchmark"]) == (100000.0, 5.0, 5.0, "monthly", "SPY")
    new = {"initial_capital": 250000, "cost_bps": 2.5, "slippage_bps": 7, "rebalance": "weekly", "benchmark": "spy",
           "sec_user_agent": "tests-agent/1.0 (nobody@example.invalid)"}
    p = api.put("/api/settings", json=new)
    assert p.status_code == 200
    again = api.get("/api/settings").json()
    assert p.json() == again
    assert again["initial_capital"] == 250000 and again["cost_bps"] == 2.5 and again["slippage_bps"] == 7
    assert again["rebalance"] == "weekly" and again["benchmark"] == "SPY" and again["sec_user_agent"] == new["sec_user_agent"]
    for url in ("/api/settings", "/api/health", "/api/sources"):
        body = api.get(url).text
        assert "SECRET-VALUE" not in body and "AV-SECRET" not in body, url
    assert api.put("/api/settings", json={"keys": {"anthropic": "sk-injected"}, "cost_bps": 1}).json()["keys"]["anthropic"] is True


def test_partial_settings_update_keeps_other_values(api):
    api.put("/api/settings", json={"cost_bps": 9})
    j = api.put("/api/settings", json={"slippage_bps": 1}).json()
    assert j["cost_bps"] == 9 and j["slippage_bps"] == 1


@pytest.mark.parametrize("body", [{"cost_bps": 500}, {"slippage_bps": -1}, {"initial_capital": 5}, {"rebalance": "yearly"},
                                  {"benchmark": "NOTATICKER"}, {"sec_user_agent": "x"}])
def test_invalid_settings_are_422(api, body):
    assert api.put("/api/settings", json=body).status_code == 422


def test_sources_endpoint_lists_sources_without_secrets(api):
    rows = api.get("/api/sources").json()
    names = [r["name"] for r in rows]
    assert any("Yahoo" in n for n in names) and any("FRED" in n for n in names) and any("EDGAR" in n for n in names)
    assert all({"name", "kind", "status", "label", "last_success", "last_error", "url", "note"} <= set(r) for r in rows)
    assert next(r for r in rows if "Anthropic" in r["name"])["status"] == "authentication_required"


# ------------------------------------------------------------------ rate limit

def test_rate_limit_returns_429_after_the_configured_number_of_posts(api):
    assert main.RATE_LIMIT == 30 and main.RATE_WINDOW == 60.0
    bad = {**BODY, "start": "2020-06-01", "end": "2020-06-01"}        # cheap request that still reaches the handler (422)
    codes = [api.post("/api/backtests", json=bad).status_code for _ in range(main.RATE_LIMIT)]
    assert set(codes) == {422}
    r = api.post("/api/backtests", json=BODY)
    assert r.status_code == 429 and "rate limit" in r.json()["detail"]
    # GETs are not limited
    assert api.get("/api/backtests").status_code == 200


def test_rate_limit_window_slides(api, monkeypatch):
    bad = {**BODY, "start": "2020-06-01", "end": "2020-06-01"}
    now = [1000.0]
    monkeypatch.setattr(main, "time", type("T", (), {"monotonic": staticmethod(lambda: now[0])}))
    for _ in range(main.RATE_LIMIT):
        assert api.post("/api/backtests", json=bad).status_code == 422
    assert api.post("/api/backtests", json=bad).status_code == 429
    now[0] += main.RATE_WINDOW + 1
    assert api.post("/api/backtests", json=bad).status_code == 422


def test_valid_backtests_count_toward_the_limit(api):
    ok = [post(api, strategy="buy_hold").status_code for _ in range(main.RATE_LIMIT)]
    assert set(ok) == {200}
    assert post(api, strategy="buy_hold").status_code == 429
