"""Offline tests for the input/transport hardening: Host + Content-Type guard, ticker/series/CIK validation, the bounded
and redirect-restricted fetch, the ingest ticker cap and Alpha Vantage fallback rule, non-finite numbers, LIKE escaping
and API-key redaction. No network: httpx is routed through httpx.MockTransport and the sources are monkeypatched."""
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from app import config, db, ingest, main, service
from app.engine.strategies import list_strategies, resolve_params
from app.sources import alphavantage, yahoo
from app.sources import http as srchttp
from app.sources.http import InvalidInput, SourceError, check_cik, check_fred_id, fetch, normalize_ticker
from conftest import MARKET_DATES

BACKEND = Path(__file__).resolve().parents[1]
LAST = str(MARKET_DATES[-1])
BODY = {"strategy": "equal_weight", "tickers": ["AAPL", "MSFT"], "start": "2020-02-20", "end": LAST, "initial_capital": 100000,
        "cost_bps": 5, "slippage_bps": 5, "rebalance": "monthly", "benchmark": "SPY"}
JSON_CT = {"Content-Type": "application/json"}


# ------------------------------------------------------------------ helpers

def route_httpx(monkeypatch, handler):
    """Send every httpx.get / httpx.stream (what sources.http uses) through a MockTransport; no socket is opened."""
    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "get", client.get)
    monkeypatch.setattr(httpx, "stream", client.stream)
    monkeypatch.setattr(srchttp.time, "sleep", lambda s: None)  # no retry backoff
    return client


# ------------------------------------------------------------------ 1. Host + Content-Type guard

@pytest.mark.parametrize("host", ["evil.com", "127.0.0.1", "localhost", "127.0.0.1:9999", "localhost:8101.evil.com",
                                  "evil.com:8101", "0.0.0.0:8101", ""])
def test_unlisted_host_is_rejected_with_400(api, host):
    r = api.get("/api/health", headers={"Host": host})
    assert r.status_code == 400
    assert r.json() == {"detail": "host not allowed"}


@pytest.mark.parametrize("host", ["127.0.0.1:8101", "localhost:8101", "LOCALHOST:8101"])
def test_allowed_hosts_pass_and_matching_is_case_insensitive(api, host):
    assert api.get("/api/health", headers={"Host": host}).status_code == 200


def test_bad_host_wins_over_bad_content_type(api):
    r = api.post("/api/ingest", content=b"{}", headers={"Host": "evil.com", "Content-Type": "text/plain"})
    assert r.status_code == 400


@pytest.mark.parametrize("ct", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x",
                                "application/jsonx", "text/json"])
def test_post_with_non_json_content_type_is_415(api, ct):
    r = api.post("/api/backtests", content=b"{}", headers={"Content-Type": ct})
    assert r.status_code == 415
    assert r.json() == {"detail": "Content-Type must be application/json"}


def test_post_without_content_type_is_415(api):
    r = api.post("/api/backtests", content=b"{}", headers={"Content-Type": ""})
    assert r.status_code == 415


def test_form_post_is_415_and_does_not_reach_the_handler(api):
    before = len(main._hits)
    r = api.post("/api/backtests", data={"strategy": "equal_weight"})
    assert r.status_code == 415
    assert len(main._hits) == before, "the guard must stop the request before the rate limiter / handler"


@pytest.mark.parametrize("ct", ["application/json", "application/json; charset=utf-8", "APPLICATION/JSON"])
def test_json_post_passes_the_guard(api, ct):
    r = api.post("/api/backtests", content=json.dumps(BODY).encode(), headers={"Content-Type": ct})
    assert r.status_code == 200


def test_get_is_not_subject_to_the_content_type_rule(api):
    assert api.get("/api/strategies", headers={"Content-Type": "text/plain"}).status_code == 200


def test_allowed_hosts_is_read_per_request(api, monkeypatch):
    assert api.get("/api/health", headers={"Host": "testserver"}).status_code == 400
    monkeypatch.setattr(config, "ALLOWED_HOSTS", config.ALLOWED_HOSTS | {"testserver"})
    assert api.get("/api/health", headers={"Host": "testserver"}).status_code == 200
    assert api.get("/api/health", headers={"Host": "evil.com"}).status_code == 400, "extending the list must not disable it"


def _hosts_in_fresh_process(extra: str | None) -> set:
    env = {k: v for k, v in os.environ.items() if k != "HEDGEFUND_EXTRA_HOSTS"}
    if extra is not None:
        env["HEDGEFUND_EXTRA_HOSTS"] = extra
    out = subprocess.run([sys.executable, "-I", "-c",
                          "import sys; sys.path.insert(0, %r); from app import config; print(sorted(config.ALLOWED_HOSTS))" % str(BACKEND)],
                         env=env, capture_output=True, text=True, timeout=60, check=True).stdout
    return set(eval(out.strip()))  # a printed list of str


def test_extra_hosts_env_adds_to_the_default_allow_list_in_a_fresh_process():
    base = {"127.0.0.1:8101", "localhost:8101"}
    assert _hosts_in_fresh_process(None) == base
    assert _hosts_in_fresh_process(" Testserver , other:1,, ") == base | {"testserver", "other:1"}


# ------------------------------------------------------------------ 2. ticker validation on API routes

@pytest.mark.parametrize("bad", ["", "   ", "..", ".", "-X", "A" * 13, "AA PL", "AAPL/../x", "A?b=1", "A#", "ß", "ＡＡＰＬ", "AA\nPL",
                                 "<script>", "^", "^^A", "A;DROP"])
def test_universe_add_rejects_invalid_tickers_with_422_and_never_ingests(api, monkeypatch, bad):
    called = []
    monkeypatch.setattr(ingest, "add_ticker", lambda conn, t: called.append(t))
    r = api.post("/api/universe", json={"ticker": bad})
    assert r.status_code == 422
    assert "invalid ticker" in r.json()["detail"]
    assert called == []


def test_universe_add_rejects_non_string_ticker(api):
    assert api.post("/api/universe", json={"ticker": 123}).status_code == 422


def test_universe_add_normalizes_a_valid_ticker_before_ingesting(api, monkeypatch):
    seen = []

    def fake_add(conn, t):
        seen.append(t)
        conn.execute("INSERT INTO tickers (ticker,name,cik,sector,is_benchmark,added_at) VALUES (?,?,?,?,0,?)",
                     (t, None, None, None, db.utcnow()))
        conn.commit()
        return {"rows": 0, "message": "stub"}

    monkeypatch.setattr(ingest, "add_ticker", fake_add)
    r = api.post("/api/universe", json={"ticker": "  brk-b "})
    assert r.status_code == 200
    assert seen == ["BRK-B"] and r.json()["ticker"] == "BRK-B"


def test_ingest_rejects_an_invalid_ticker_in_the_list(api):
    r = api.post("/api/ingest", json={"tickers": ["AAPL", "../etc"]})
    assert r.status_code == 422 and "invalid ticker" in r.json()["detail"]
    assert api.ingest_calls == [], "nothing may be started when any ticker is invalid"


def test_ingest_accepts_known_tickers_normalized_and_deduplicated(api):
    r = api.post("/api/ingest", json={"tickers": ["aapl", "AAPL", " msft"]})
    assert r.status_code == 200 and r.json() == {"job_id": "stub"}
    (args, _), = api.ingest_calls
    assert args[0] == ["AAPL", "MSFT"]


def test_ingest_rejects_a_valid_but_unknown_ticker(api):
    r = api.post("/api/ingest", json={"tickers": ["ZZZZ"]})
    assert r.status_code == 422 and "not in the universe" in r.json()["detail"]


def test_ingest_request_with_more_than_the_cap_is_422(api):
    assert ingest.MAX_INGEST_TICKERS == 50
    r = api.post("/api/ingest", json={"tickers": [f"T{i}" for i in range(51)]})
    assert r.status_code == 422
    assert api.ingest_calls == []


def test_ingest_request_with_exactly_the_cap_passes_validation_for_unknown_tickers(api):
    """50 is allowed by the length rule; the failure is the (separate) universe check, proving the cap is inclusive."""
    r = api.post("/api/ingest", json={"tickers": [f"T{i}" for i in range(50)]})
    assert r.status_code == 422 and "not in the universe" in r.json()["detail"]


def test_backtest_request_with_more_than_50_tickers_is_422(api):
    r = api.post("/api/backtests", json={**BODY, "tickers": [f"T{i}" for i in range(51)]})
    assert r.status_code == 422


# ------------------------------------------------------------------ 3. sources.http validators

@pytest.mark.parametrize("raw,expected", [("aapl", "AAPL"), ("  msft\n", "MSFT"), ("brk-b", "BRK-B"), ("BRK.B", "BRK.B"),
                                          ("^gspc", "^GSPC"), ("eurusd=x", "EURUSD=X"), ("A" * 12, "A" * 12), ("7", "7")])
def test_normalize_ticker_accepts_and_canonicalises(raw, expected):
    assert normalize_ticker(raw) == expected


@pytest.mark.parametrize("bad", ["", "   ", ".", "..", "-X", "A" * 13, "AA PL", "AA\nPL", "A/B", "A\\B", "A?x=1", "A&b", "A%2F",
                                 "ß", "é", "ＡＡＰＬ", "^", "^^A", "AAPL\x00", "a b"])
def test_normalize_ticker_rejects_unsafe_or_malformed_symbols(bad):
    with pytest.raises(InvalidInput):
        normalize_ticker(bad)


@pytest.mark.parametrize("bad", [None, 123, b"AAPL", ["AAPL"], 1.5])
def test_normalize_ticker_rejects_non_strings(bad):
    with pytest.raises(InvalidInput, match="must be a string"):
        normalize_ticker(bad)


def test_invalid_input_is_a_value_error_not_a_source_error():
    assert issubclass(InvalidInput, ValueError) and not issubclass(InvalidInput, SourceError)


@pytest.mark.parametrize("ok", ["DGS10", "T10Y2Y", "A", "A_B", "0X", "A" * 40])
def test_check_fred_id_accepts_valid_ids(ok):
    assert check_fred_id(ok) == ok


@pytest.mark.parametrize("bad", ["", "dgs10", "A" * 41, "_A", "A-B", "A B", "A\n", "DGS10&x=1", "Ä", None, 5])
def test_check_fred_id_rejects_invalid_ids(bad):
    with pytest.raises(InvalidInput):
        check_fred_id(bad)


@pytest.mark.parametrize("raw,expected", [(320193, 320193), ("320193", 320193), ("0000320193", 320193), (1, 1),
                                          (10 ** 10 - 1, 10 ** 10 - 1)])
def test_check_cik_accepts_positive_integers_up_to_10_digits(raw, expected):
    assert check_cik(raw) == expected


@pytest.mark.parametrize("bad", [0, -5, 10 ** 10, "0", "-5", "12 3", "abc", "", "１２３", "123/../x", True, False, 1.5, None, [1]])
def test_check_cik_rejects_invalid_values(bad):
    with pytest.raises(InvalidInput):
        check_cik(bad)


def test_sources_validate_before_any_request_is_made(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network must not be touched for invalid input")

    monkeypatch.setattr(httpx, "get", boom)
    monkeypatch.setattr(httpx, "stream", boom)
    with pytest.raises(InvalidInput):
        yahoo.fetch_daily("../x", __import__("datetime").date(2020, 1, 1))
    with pytest.raises(InvalidInput):
        alphavantage.fetch_daily("A B", "KEY")
    from app.sources import edgar, fred
    with pytest.raises(InvalidInput):
        fred.fetch_series("bad id")
    with pytest.raises(InvalidInput):
        edgar.fetch_submissions("12x", "ua string here")


# ------------------------------------------------------------------ 3b. fetch: max_bytes cap

def test_max_bytes_rejects_a_declared_content_length_over_the_limit(monkeypatch):
    route_httpx(monkeypatch, lambda req: httpx.Response(200, content=b"x" * 1000))
    with pytest.raises(SourceError, match="too large"):
        fetch("https://example.com/a", max_bytes=100, tries=1)


def test_max_bytes_aborts_a_stream_without_content_length(monkeypatch):
    def handler(req):
        return httpx.Response(200, content=iter([b"x" * 60, b"x" * 60, b"x" * 60]))  # chunked: no Content-Length

    route_httpx(monkeypatch, handler)
    with pytest.raises(SourceError, match="exceeded 100 bytes"):
        fetch("https://example.com/a", max_bytes=100, tries=1)


def test_max_bytes_oversize_is_not_retried(monkeypatch):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(200, content=b"x" * 1000)

    route_httpx(monkeypatch, handler)
    with pytest.raises(SourceError):
        fetch("https://example.com/a", max_bytes=100, tries=3)
    assert len(calls) == 1


def test_response_at_or_below_the_limit_is_returned_intact(monkeypatch):
    route_httpx(monkeypatch, lambda req: httpx.Response(200, content=b"y" * 100))
    f = fetch("https://example.com/a", max_bytes=100, tries=1)
    assert f.content == b"y" * 100 and len(f.sha256) == 64


def test_without_max_bytes_there_is_no_cap(monkeypatch):
    route_httpx(monkeypatch, lambda req: httpx.Response(200, content=b"z" * 5000))
    assert len(fetch("https://example.com/a", tries=1).content) == 5000


# ------------------------------------------------------------------ 3c. fetch: redirect policy

@pytest.mark.parametrize("max_bytes", [None, 10_000])
def test_same_host_https_redirect_is_followed(monkeypatch, max_bytes):
    def handler(req):
        if req.url.path == "/a":
            return httpx.Response(302, headers={"location": "/b"})
        return httpx.Response(200, content=b"final")

    route_httpx(monkeypatch, handler)
    f = fetch("https://example.com/a", max_bytes=max_bytes, tries=1)
    assert f.content == b"final" and f.url == "https://example.com/b"


def test_absolute_same_host_https_redirect_is_followed(monkeypatch):
    def handler(req):
        if req.url.path == "/a":
            return httpx.Response(301, headers={"location": "https://example.com/c"})
        return httpx.Response(200, content=b"ok")

    route_httpx(monkeypatch, handler)
    assert fetch("https://example.com/a", tries=1).content == b"ok"


@pytest.mark.parametrize("max_bytes", [None, 10_000])
def test_cross_host_redirect_is_refused_and_target_never_requested(monkeypatch, max_bytes):
    seen = []

    def handler(req):
        seen.append(req.url.host)
        return httpx.Response(302, headers={"location": "https://evil.example/steal"})

    route_httpx(monkeypatch, handler)
    with pytest.raises(SourceError, match="refused redirect"):
        fetch("https://example.com/a", max_bytes=max_bytes, tries=1)
    assert seen == ["example.com"]


def test_https_to_http_downgrade_on_same_host_is_refused(monkeypatch):
    seen = []

    def handler(req):
        seen.append(str(req.url))
        return httpx.Response(302, headers={"location": "http://example.com/a"})

    route_httpx(monkeypatch, handler)
    with pytest.raises(SourceError, match="refused redirect"):
        fetch("https://example.com/a", tries=1)
    assert seen == ["https://example.com/a"]


def test_redirect_to_a_lookalike_subdomain_is_refused(monkeypatch):
    route_httpx(monkeypatch, lambda req: httpx.Response(302, headers={"location": "https://example.com.evil.example/"}))
    with pytest.raises(SourceError, match="refused redirect"):
        fetch("https://example.com/a", tries=1)


def test_redirect_loop_stops_after_max_redirects(monkeypatch):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(302, headers={"location": "/again"})

    route_httpx(monkeypatch, handler)
    with pytest.raises(SourceError, match="too many redirects"):
        fetch("https://example.com/a", tries=1)
    assert len(calls) == srchttp.MAX_REDIRECTS + 1


def test_httpx_is_never_asked_to_follow_redirects_itself(monkeypatch):
    seen = []
    client = route_httpx(monkeypatch, lambda req: httpx.Response(200, content=b"ok"))
    real_stream, real_get = client.stream, client.get
    monkeypatch.setattr(httpx, "stream", lambda *a, **k: seen.append(k.get("follow_redirects")) or real_stream(*a, **k))
    monkeypatch.setattr(httpx, "get", lambda *a, **k: seen.append(k.get("follow_redirects")) or real_get(*a, **k))
    fetch("https://example.com/a", tries=1)
    fetch("https://example.com/a", tries=1, max_bytes=100)
    assert seen == [False, False]


def test_error_messages_use_the_base_url_not_the_query_string(monkeypatch):
    route_httpx(monkeypatch, lambda req: httpx.Response(500))
    with pytest.raises(SourceError) as ei:
        fetch("https://example.com/q", params={"apikey": "SECRETKEY123"}, tries=2)
    assert "SECRETKEY123" not in str(ei.value) and "https://example.com/q" in str(ei.value)


# ------------------------------------------------------------------ 4. ingest: ticker cap and Alpha Vantage fallback

def test_start_job_rejects_more_than_the_cap_before_starting_anything():
    with pytest.raises(ValueError, match="at most 50 tickers"):
        ingest.start_job([f"T{i}" for i in range(51)], ["prices"])
    assert ingest._job["running"] is False


def _av_data():
    return {"rows": [("2024-01-02", 1.0, 2.0, 0.5, 1.5, 1.5, 100.0)], "splits": [], "name": None, "url": "https://av.test/q?apikey=REDACTED",
            "sha256": "0" * 64, "retrieved_at": "2024-01-03T00:00:00Z", "adjusted": False, "extra": {"note": "unadjusted close"}}


@pytest.fixture
def ing_conn(temp_db):
    conn = db.connect()
    db.migrate(conn)
    db.seed_universe(conn)
    yield conn
    conn.close()


def _yahoo_down(monkeypatch):
    def fail(*a, **k):
        raise SourceError("yahoo is down")

    monkeypatch.setattr(yahoo, "fetch_daily", fail)


def test_alphavantage_fallback_is_used_when_yahoo_fails_and_no_bars_are_stored(ing_conn, monkeypatch):
    monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "k-test")
    _yahoo_down(monkeypatch)
    calls = []
    monkeypatch.setattr(alphavantage, "fetch_daily", lambda t, key, full=False: calls.append((t, key, full)) or _av_data())
    res = ingest.ingest_prices(ing_conn, "AAPL")
    assert calls == [("AAPL", "k-test", True)]
    assert res["rows"] == 1 and "NOT dividend-adjusted" in res["message"]
    assert ing_conn.execute("SELECT price_source FROM tickers WHERE ticker='AAPL'").fetchone()[0] == "alphavantage"


def test_alphavantage_fallback_never_replaces_stored_bars(ing_conn, monkeypatch):
    monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "k-test")
    ing_conn.execute("INSERT INTO prices VALUES ('AAPL','2024-01-02',1,1,1,1,1,1)")
    ing_conn.commit()
    _yahoo_down(monkeypatch)
    monkeypatch.setattr(alphavantage, "fetch_daily", lambda *a, **k: pytest.fail("fallback must not be called when bars are stored"))
    with pytest.raises(SourceError, match="fallback NOT used"):
        ingest.ingest_prices(ing_conn, "AAPL")
    assert ing_conn.execute("SELECT COUNT(*) FROM prices WHERE ticker='AAPL'").fetchone()[0] == 1


def test_no_fallback_without_an_api_key(ing_conn, monkeypatch):
    _yahoo_down(monkeypatch)
    monkeypatch.setattr(alphavantage, "fetch_daily", lambda *a, **k: pytest.fail("no key: must not be called"))
    with pytest.raises(SourceError, match="yahoo is down"):
        ingest.ingest_prices(ing_conn, "AAPL")


def test_no_fallback_when_yahoo_says_not_found(ing_conn, monkeypatch):
    from app.sources.http import NotFound
    monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "k-test")

    def nf(*a, **k):
        raise NotFound("HTTP 404")

    monkeypatch.setattr(yahoo, "fetch_daily", nf)
    monkeypatch.setattr(alphavantage, "fetch_daily", lambda *a, **k: pytest.fail("a 404 must not trigger the fallback"))
    with pytest.raises(NotFound):
        ingest.ingest_prices(ing_conn, "AAPL")


# ------------------------------------------------------------------ 5. non-finite numbers and LIKE escaping

def _raw_post(api, text):
    return api.post("/api/backtests", content=text.encode(), headers=JSON_CT)


@pytest.mark.parametrize("field", ["initial_capital", "cost_bps", "slippage_bps"])
@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_backtest_rejects_non_finite_numbers_with_422_not_500(api, field, token):
    text = json.dumps({**BODY, field: 0}).replace(f'"{field}": 0', f'"{field}": {token}')
    assert f'"{field}": {token}' in text
    r = _raw_post(api, text)
    assert r.status_code == 422, r.text
    assert field in r.json()["detail"]


def test_backtest_with_the_same_payload_but_a_finite_number_is_accepted(api):
    assert api.post("/api/backtests", json={**BODY, "cost_bps": 5}).status_code == 200


@pytest.mark.parametrize("field", ["initial_capital", "cost_bps", "slippage_bps"])
@pytest.mark.parametrize("token", ["NaN", "Infinity", "1e999"])
def test_settings_reject_non_finite_numbers(api, field, token):
    r = api.put("/api/settings", content=f'{{"{field}": {token}}}'.encode(), headers=JSON_CT)
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_backtest_rejects_non_finite_strategy_params_with_422(api, token):
    params = resolve_params("sma_cross", {})
    name = next(iter(params))
    text = json.dumps({**BODY, "strategy": "sma_cross", "params": {name: 0}}).replace(f'"{name}": 0', f'"{name}": {token}')
    r = _raw_post(api, text)
    assert r.status_code == 422, r.text
    assert "finite" in r.json()["detail"]


@pytest.mark.parametrize("v", [float("nan"), float("inf"), float("-inf"), 1e999, "nan", "inf"])
def test_resolve_params_rejects_non_finite_values(v):
    name = next(iter(resolve_params("sma_cross", {})))
    with pytest.raises(ValueError, match="finite"):
        resolve_params("sma_cross", {name: v})


def test_resolve_params_rejects_non_numeric_values():
    name = next(iter(resolve_params("sma_cross", {})))
    with pytest.raises(ValueError, match="must be a number"):
        resolve_params("sma_cross", {name: "abc"})


def test_service_models_forbid_nan_at_the_model_level():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        service.SettingsUpdate(cost_bps=float("nan"))
    with pytest.raises(ValidationError):
        service.BacktestRequest(**{**BODY, "start": "2020-02-20", "end": LAST, "slippage_bps": float("inf")})


def test_search_treats_percent_and_underscore_literally(api):
    ids = {n: api.post("/api/backtests", json={**BODY, "name": n, "strategy": "buy_hold"}).json()["id"]
           for n in ["50%_off", "50abc", "back\\slash", "plain"]}

    def names(q):
        return {x["name"] for x in api.get("/api/backtests", params={"q": q}).json()}

    assert names("%_") == {"50%_off"}, "the literal two-character text '%_' matches only the name containing it"
    assert names("0%") == {"50%_off"}
    assert names("%") == {"50%_off"}
    assert names("_o") == {"50%_off"}
    assert names("\\") == {"back\\slash"}, "a backslash is literal, not the escape character"
    assert names("50") == {"50%_off", "50abc"}
    assert len(ids) == 4


# ------------------------------------------------------------------ 6. Alpha Vantage key redaction

KEY = "SECRETKEY123"


def _av_ok_payload():
    return {"Time Series (Daily)": {"2024-01-02": {"1. open": "10", "2. high": "11", "3. low": "9", "4. close": "10.5", "5. volume": "1000"}}}


def test_alphavantage_provenance_url_never_contains_the_key(monkeypatch):
    seen = []

    def handler(req):
        seen.append(str(req.url))
        return httpx.Response(200, json=_av_ok_payload())

    route_httpx(monkeypatch, handler)
    out = alphavantage.fetch_daily("aapl", KEY, full=True)
    assert f"apikey={KEY}" in seen[0], "the key is sent to Alpha Vantage"
    assert KEY not in out["url"] and "apikey=REDACTED" in out["url"]
    assert "symbol=AAPL" in out["url"] and "outputsize=full" in out["url"]
    assert out["adjusted"] is False and out["rows"] == [("2024-01-02", 10.0, 11.0, 9.0, 10.5, 10.5, 1000.0)]


@pytest.mark.parametrize("field", ["Error Message", "Note", "Information"])
def test_alphavantage_api_message_echoing_the_key_is_redacted_in_the_error(monkeypatch, field):
    route_httpx(monkeypatch, lambda req: httpx.Response(200, json={field: f"Invalid API call for key {KEY}; premium needed"}))
    with pytest.raises(SourceError) as ei:
        alphavantage.fetch_daily("AAPL", KEY)
    assert KEY not in str(ei.value) and "REDACTED" in str(ei.value)


def test_alphavantage_error_message_is_truncated_to_300_chars(monkeypatch):
    route_httpx(monkeypatch, lambda req: httpx.Response(200, json={"Note": "n" * 1000}))
    with pytest.raises(SourceError) as ei:
        alphavantage.fetch_daily("AAPL", KEY)
    assert len(str(ei.value)) <= 300


def test_alphavantage_http_failure_neither_raises_nor_logs_the_key(monkeypatch, caplog):
    route_httpx(monkeypatch, lambda req: httpx.Response(503))
    caplog.set_level(logging.DEBUG)
    with pytest.raises(SourceError) as ei:
        alphavantage.fetch_daily("AAPL", KEY)
    assert KEY not in str(ei.value)
    assert caplog.records, "the retries are logged"
    assert all(KEY not in r.getMessage() for r in caplog.records)


def test_alphavantage_transport_error_neither_raises_nor_logs_the_key(monkeypatch, caplog):
    def handler(req):
        raise httpx.ConnectError("connection refused", request=req)

    route_httpx(monkeypatch, handler)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(SourceError) as ei:
        alphavantage.fetch_daily("AAPL", KEY)
    assert KEY not in str(ei.value)
    assert all(KEY not in r.getMessage() for r in caplog.records)


def test_redact_helper_handles_empty_key():
    assert alphavantage._redact("hello", "") == "hello"
    assert alphavantage._redact(f"a {KEY} b {KEY}", KEY) == "a REDACTED b REDACTED"
