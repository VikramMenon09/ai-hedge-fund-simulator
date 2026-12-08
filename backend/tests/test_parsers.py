"""Source parsers with inline payloads shaped like the real ones. Only the HTTP layer is replaced; no network."""
import hashlib
import json

import httpx
import pytest

from app.sources import edgar, fred, http, yahoo
from app.sources.http import NotFound, SourceError


def fetched(payload=None, text=None, url="https://example.invalid/x"):
    """A real http.Fetched wrapping a real httpx.Response (what the sources get back from http.fetch)."""
    req = httpx.Request("GET", url)
    if text is not None:
        resp = httpx.Response(200, text=text, request=req)
    else:
        resp = httpx.Response(200, json=payload, request=req)
    return http.Fetched(resp, url, hashlib.sha256(resp.content).hexdigest(), "2026-12-07T00:00:00Z")


# ------------------------------------------------------------------ Yahoo

TS = [1577975400, 1578061800, 1578321000, 1578407400, 1578493800, 1578580200]     # 2020-01-02, 03, 06, 07, 08, 09 at 09:30 local
OFFSET = -18000                                                                       # New York, gmtoffset


def yahoo_payload(**over):
    quote = {"open": [100.0, 101.0, None, 103.0, 104.0, 0.0], "high": [102.0, 103.0, None, 105.0, 106.0, 1.0],
             "low": [99.0, 100.0, None, 102.0, 103.0, 0.0], "close": [101.0, 102.0, None, 104.0, 105.0, 0.0],
             "volume": [1000, 2000, None, None, 5000, 0]}
    res = {"meta": {"gmtoffset": OFFSET, "longName": "Test Corp.", "symbol": "TST"}, "timestamp": TS,
           "indicators": {"quote": [quote], "adjclose": [{"adjclose": [50.5, 51.0, None, 52.0, 52.5, 0.0]}]},
           "events": {"splits": {"1578061800": {"date": 1578061800, "numerator": 4, "denominator": 1, "splitRatio": "4:1"}}}}
    res.update(over)
    return {"chart": {"result": [res], "error": None}}


def run_yahoo(monkeypatch, payload):
    seen = {}

    def fake(url, **kw):
        seen.update(url=url, **kw)
        return fetched(payload, url=url)
    monkeypatch.setattr(yahoo, "fetch", fake)
    from datetime import date
    return yahoo.fetch_daily("TST", date(2020, 1, 1)), seen


def test_yahoo_drops_null_and_non_positive_bars_and_keeps_adjustment_factor(monkeypatch):
    out, seen = run_yahoo(monkeypatch, yahoo_payload())
    assert [r[0] for r in out["rows"]] == ["2020-01-02", "2020-01-03", "2020-01-07", "2020-01-08"]     # null bar and zero bar dropped
    d, o, h, l, c, a, v = out["rows"][0]
    assert (o, h, l, c, a, v) == (100.0, 102.0, 99.0, 101.0, 50.5, 1000.0)
    assert a / c == pytest.approx(0.5)                                                                      # adjustment factor preserved
    assert out["rows"][2][6] == 0.0                                                                         # null volume -> 0
    assert out["extra"]["dropped_null_bars"] == 1 and out["extra"]["non_positive_dropped"] == 1
    assert out["name"] == "Test Corp."
    assert out["splits"] == [("2020-01-03", 4.0, 1.0)]
    assert out["sha256"] and out["retrieved_at"]
    assert seen["params"]["interval"] == "1d" and seen["params"]["events"] == "div,split"
    assert seen["params"]["period1"] == 1577836800                                                          # 2020-01-01 UTC


def test_yahoo_dates_use_the_exchange_offset_not_utc(monkeypatch):
    # 2020-01-02 02:00 UTC is still 2020-01-01 21:00 in New York
    payload = yahoo_payload(timestamp=[1577930400, 1578061800],
                            indicators={"quote": [{"open": [1, 2], "high": [1, 2], "low": [1, 2], "close": [1, 2], "volume": [1, 2]}],
                                        "adjclose": [{"adjclose": [1, 2]}]})
    out, _ = run_yahoo(monkeypatch, payload)
    assert [r[0] for r in out["rows"]] == ["2020-01-01", "2020-01-03"]


def test_yahoo_duplicate_dates_keep_last_and_are_counted(monkeypatch):
    payload = yahoo_payload(timestamp=[1577975400, 1577975500],
                            indicators={"quote": [{"open": [1, 2], "high": [1, 2], "low": [1, 2], "close": [1, 2], "volume": [1, 2]}],
                                        "adjclose": [{"adjclose": [1, 2]}]})
    out, _ = run_yahoo(monkeypatch, payload)
    assert len(out["rows"]) == 1 and out["rows"][0][4] == 2.0 and out["extra"]["duplicate_dates"] == 1


def test_yahoo_missing_adjclose_falls_back_to_close(monkeypatch):
    p = yahoo_payload()
    del p["chart"]["result"][0]["indicators"]["adjclose"]
    out, _ = run_yahoo(monkeypatch, p)
    assert all(r[4] == r[5] for r in out["rows"])


@pytest.mark.parametrize("payload", [
    {"chart": {"result": None, "error": {"code": "Not Found", "description": "No data found, symbol may be delisted"}}},
    {"chart": {"result": [{"meta": {}, "timestamp": None, "indicators": {"quote": [{}]}}], "error": None}},
    {"chart": {"result": [], "error": None}},
])
def test_yahoo_errors_and_empty_results_raise_not_found(monkeypatch, payload):
    with pytest.raises(NotFound):
        run_yahoo(monkeypatch, payload)


def test_yahoo_all_bars_null_raises_not_found(monkeypatch):
    p = yahoo_payload(timestamp=[TS[2]], indicators={"quote": [{"open": [None], "high": [None], "low": [None], "close": [None], "volume": [None]}],
                                                    "adjclose": [{"adjclose": [None]}]})
    with pytest.raises(NotFound):
        run_yahoo(monkeypatch, p)


# ------------------------------------------------------------------ EDGAR


def entry(end, filed, val, start=None, form="10-Q", accn="0000000000-20-000001", fy=2020, fp="Q1"):
    d = {"end": end, "filed": filed, "val": val, "form": form, "accn": accn, "fy": fy, "fp": fp}
    if start:
        d["start"] = start
    return d


def facts_payload():
    return {"cik": 320193, "facts": {
        "us-gaap": {
            "NetIncomeLoss": {"units": {"USD": [
                entry("2020-03-28", "2020-05-01", 11249000000, start="2019-12-29", accn="A1"),
                entry("2020-03-28", "2021-04-30", 11300000000, start="2019-12-29", accn="A2"),     # later comparative: must lose
                entry("2020-03-28", "2020-04-15", 5.0, start="2019-12-29", form="8-K", accn="X"),  # not a 10-K / 10-Q
                entry("2020-06-27", "2020-07-31", None, start="2020-03-29", accn="A3"),            # null value
                entry("2020-09-26", None, 7.0, start="2020-06-28", accn="A4"),                     # no filed date
                entry("2020-12-26", "2021-01-29", 20000000000, start="2020-09-27", form="10-K", accn="A5"),
            ]}},
            "EarningsPerShareDiluted": {"units": {"USD/shares": [entry("2020-03-28", "2020-05-01", 2.55, start="2019-12-29", accn="E1")]}},
            "Revenues": {"units": {"USD": [entry("2020-03-28", "2020-05-01", 111.0, start="2019-12-29", accn="R1"),
                                           entry("2019-12-28", "2020-01-30", 222.0, start="2019-09-29", accn="R2")]}},
            "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [entry("2020-03-28", "2020-05-01", 58310000000, start="2019-12-29", accn="R3")]}},
            "Assets": {"units": {"USD": [entry("2020-03-28", "2020-05-01", 320000000000, accn="S1")]}},       # instant: no start
            "StockholdersEquity": {"units": {"pure": [entry("2020-03-28", "2020-05-01", 1.0)]}},               # unknown unit -> skipped
        },
        "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [entry("2020-04-17", "2020-05-01", 4334335000, accn="D1")]}}},
    }}


def parse():
    rows = edgar.parse_companyfacts(facts_payload())
    return rows, lambda metric: [r for r in rows if r["metric"] == metric]


def test_edgar_earliest_filed_wins_for_each_period():
    _, by = parse()
    ni = {(r["start"], r["end"]): r for r in by("net_income")}
    assert ni[("2019-12-29", "2020-03-28")]["val"] == 11249000000.0 and ni[("2019-12-29", "2020-03-28")]["accn"] == "A1"
    assert ni[("2019-12-29", "2020-03-28")]["filed"] == "2020-05-01"


def test_edgar_filters_other_forms_null_values_and_missing_filed():
    _, by = parse()
    ends = sorted(r["end"] for r in by("net_income"))
    assert ends == ["2020-03-28", "2020-12-26"]
    assert all(r["form"] in ("10-K", "10-Q") for r in parse()[0])
    assert by("net_income")[-1]["form"] == "10-K" and by("net_income")[-1]["fy"] == 2020


def test_edgar_units_and_instant_facts():
    _, by = parse()
    eps = by("eps_diluted")[0]
    assert eps["unit"] == "USD/shares" and eps["val"] == 2.55 and eps["fp"] == "Q1"
    assets = by("total_assets")[0]
    assert assets["start"] == "" and assets["unit"] == "USD"
    shares = by("shares_outstanding")[0]
    assert shares["unit"] == "shares" and shares["val"] == 4334335000.0
    assert by("total_equity") == []                                             # only an unsupported unit


def test_edgar_revenue_concept_priority_does_not_double_count_a_period():
    _, by = parse()
    rev = {(r["start"], r["end"]): r["val"] for r in by("revenue")}
    # the preferred concept (RevenueFromContract...) wins the period it covers; the fallback `Revenues` only adds periods it does not
    assert rev[("2019-12-29", "2020-03-28")] == 58310000000.0
    assert rev[("2019-09-29", "2019-12-28")] == 222.0
    assert len(rev) == 2


def test_edgar_empty_payload_gives_no_rows_and_fetch_facts_raises(monkeypatch):
    assert edgar.parse_companyfacts({}) == []
    monkeypatch.setattr(edgar, "_throttled_fetch", lambda url, ua: fetched({"facts": {}}, url=url))
    with pytest.raises(SourceError, match="no usable"):
        edgar.fetch_facts(320193, "ua")


def test_edgar_fetch_facts_returns_rows_and_provenance(monkeypatch):
    monkeypatch.setattr(edgar, "_throttled_fetch", lambda url, ua: fetched(facts_payload(), url=url))
    out = edgar.fetch_facts(320193, "ua test")
    assert out["facts"] and out["url"].endswith("CIK0000320193.json") and len(out["sha256"]) == 64


def test_edgar_submissions_parsing(monkeypatch):
    payload = {"name": "Apple Inc.", "tickers": ["aapl"], "filings": {"recent": {
        "form": ["8-K", "10-Q", "10-K", "10-Q", "4"], "filingDate": ["2021-02-01", "2020-05-01", "2020-10-30", "2020-07-31", "2021-03-01"]}}}
    monkeypatch.setattr(edgar, "_throttled_fetch", lambda url, ua: fetched(payload, url=url))
    out = edgar.fetch_submissions(320193, "ua test")
    assert out["tickers"] == ["AAPL"] and out["name"] == "Apple Inc."
    assert out["latest_filed"] == "2020-10-30"                  # newest 10-K/10-Q; the 8-K and Form 4 are ignored


def test_edgar_filing_url():
    assert edgar.filing_url(320193, "0000320193-20-000052") == "https://www.sec.gov/Archives/edgar/data/320193/000032019320000052/"


# ------------------------------------------------------------------ FRED


def run_fred(monkeypatch, text, since=None):
    seen = {}

    def fake(url, **kw):
        seen.update(url=url, **kw)
        return fetched(text=text, url=url)
    monkeypatch.setattr(fred, "fetch", fake)
    return fred.fetch_series("DGS10", since), seen


def test_fred_csv_skips_dot_and_empty_values(monkeypatch):
    csv = "observation_date,DGS10\n2020-01-01,.\n2020-01-02,1.88\n2020-01-03,\n2020-01-06,1.80\n,2.0\n2020-01-07,abc\n2020-01-08, 1.83 \n"
    out, seen = run_fred(monkeypatch, csv)
    assert out["rows"] == [("2020-01-02", 1.88), ("2020-01-06", 1.80), ("2020-01-08", 1.83)]
    assert seen["params"]["id"] == "DGS10" and seen["params"]["cosd"] == "2005-01-01"


def test_fred_incremental_start_and_no_custom_user_agent(monkeypatch):
    from datetime import date
    _, seen = run_fred(monkeypatch, "DATE,DGS10\n2020-01-02,1.0\n", since=date(2021, 5, 4))
    assert seen["params"]["cosd"] == "2021-05-04"
    assert seen["headers"] is None, "FRED timed out with a custom User-Agent (ARCHITECTURE.md); the default client agent must be used"


@pytest.mark.parametrize("bad", ["", "<html>blocked</html>", "only a header line"])
def test_fred_unexpected_payload_raises(monkeypatch, bad):
    with pytest.raises(SourceError):
        run_fred(monkeypatch, bad)


# ------------------------------------------------------------------ shared HTTP fetch


def test_fetch_retries_server_errors_then_succeeds(monkeypatch):
    seq = [httpx.Response(503, request=httpx.Request("GET", "http://x")), httpx.Response(429, request=httpx.Request("GET", "http://x")),
           httpx.Response(200, text="ok", request=httpx.Request("GET", "http://x"))]
    sleeps = []
    monkeypatch.setattr(http.httpx, "get", lambda *a, **k: seq.pop(0))
    monkeypatch.setattr(http.time, "sleep", lambda s: sleeps.append(s))
    f = http.fetch("http://x")
    assert f.response.text == "ok" and len(sleeps) == 2 and f.sha256 == hashlib.sha256(b"ok").hexdigest()


def test_fetch_404_is_not_found_and_not_retried(monkeypatch):
    calls = []
    monkeypatch.setattr(http.httpx, "get", lambda *a, **k: calls.append(1) or httpx.Response(404, request=httpx.Request("GET", "http://x")))
    with pytest.raises(NotFound):
        http.fetch("http://x")
    assert len(calls) == 1


def test_fetch_gives_up_after_three_tries_on_transport_errors(monkeypatch):
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise httpx.ConnectError("down")
    monkeypatch.setattr(http.httpx, "get", boom)
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    with pytest.raises(SourceError, match="failed after 3 tries"):
        http.fetch("http://x")
    assert len(calls) == 3


def test_fetch_other_4xx_is_a_source_error_without_retry(monkeypatch):
    calls = []
    monkeypatch.setattr(http.httpx, "get", lambda *a, **k: calls.append(1) or httpx.Response(403, request=httpx.Request("GET", "http://x")))
    with pytest.raises(SourceError, match="403"):
        http.fetch("http://x")
    assert len(calls) == 1
