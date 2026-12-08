"""FastAPI app: routes for the AI Hedge Fund Simulator backend (127.0.0.1:8101)."""
from __future__ import annotations

import csv
import io
import json
import logging
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import date

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
import threading

from pydantic import BaseModel, Field

from . import analyst, config, db, ingest, service
from .engine.strategies import list_strategies
from .service import ApiError, BacktestRequest, SettingsUpdate
from .sources import alphavantage, edgar, fred, yahoo
from .sources.http import InvalidInput, NotFound, SourceError, normalize_ticker

config.load_env()
config.setup_logging()
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = db.connect()
    ver = db.migrate(conn)
    db.seed_universe(conn)
    empty = conn.execute("SELECT COUNT(*) FROM prices").fetchone()[0] == 0
    conn.close()
    log.info("backend started: schema_version=%s db=%s", ver, config.DB_PATH)
    if empty:
        log.info("empty database: starting background ingest of the default universe")
        try:
            ingest.start_job()
        except Exception:
            log.exception("could not start initial ingest")
    yield


# POST is the only state-changing method a browser can send cross-site without a CORS preflight ("simple request");
# PUT/PATCH/DELETE are always preflighted, which only the CORS origins pass. So the JSON rule is enforced on POST.
STATE_CHANGING = {"POST"}


class HostAndContentTypeGuard:
    """(e) Pure ASGI guard. 1) The Host header must be in config.ALLOWED_HOSTS (read per request), which defeats DNS
    rebinding. 2) POST must send Content-Type: application/json, so a cross-site "simple request"
    (form / text/plain, no CORS preflight) cannot trigger them; a JSON content type forces a preflight that only the
    CORS origins pass. The real frontend sends Content-Type: application/json on every request (frontend/src/api/client.ts)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        hdrs = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        host = hdrs.get("host", "").strip().lower()
        if host not in config.ALLOWED_HOSTS:
            return await JSONResponse({"detail": "host not allowed"}, status_code=400)(scope, receive, send)
        if scope["method"] in STATE_CHANGING:
            ct = hdrs.get("content-type", "").split(";")[0].strip().lower()
            if ct != "application/json":
                return await JSONResponse({"detail": "Content-Type must be application/json"}, status_code=415)(scope, receive, send)
        return await self.app(scope, receive, send)


app = FastAPI(title="AI Hedge Fund Simulator API", version=config.VERSION, lifespan=lifespan)
app.add_middleware(HostAndContentTypeGuard)  # inner: added first
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])  # outer


def get_conn():
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


@app.exception_handler(ApiError)
async def _api_error(_: Request, e: ApiError):
    return JSONResponse({"detail": e.detail}, status_code=e.status)


@app.exception_handler(RequestValidationError)
async def _validation(_: Request, e: RequestValidationError):
    msgs = []
    for err in e.errors():
        loc = ".".join(str(x) for x in err["loc"] if x != "body")
        msgs.append(f"{loc}: {err['msg']}" if loc else err["msg"])
    return JSONResponse({"detail": "; ".join(msgs)}, status_code=422)


@app.exception_handler(Exception)
async def _unhandled(_: Request, e: Exception):
    log.exception("unhandled error")
    return JSONResponse({"detail": f"internal error: {type(e).__name__}"}, status_code=500)


def _check_date(v: str | None, name: str) -> str | None:
    if v is None:
        return None
    try:
        date.fromisoformat(v)
    except ValueError:
        raise ApiError(422, f"{name} must be YYYY-MM-DD")
    return v


def _price_source(conn, ticker: str) -> dict:
    ps = conn.execute("SELECT price_source FROM tickers WHERE ticker=?", (ticker,)).fetchone()
    name, key = (alphavantage.NAME, alphavantage.NAME) if ps and ps["price_source"] == "alphavantage" else (yahoo.NAME, yahoo.NAME)
    r = db.last_ok(conn, key, ticker)
    return {"name": name, "url": r["url"] if r else yahoo.BASE.format(t=ticker), "retrieved_at": r["retrieved_at"] if r else None}


# ------------------------------------------------------------------ health / universe / ingest

@app.get("/api/health")
def health(conn=Depends(get_conn)):
    n = conn.execute("SELECT COUNT(DISTINCT ticker) FROM prices").fetchone()[0]
    last = conn.execute("SELECT MAX(date) FROM prices").fetchone()[0]
    nf = conn.execute("SELECT COUNT(DISTINCT ticker) FROM fundamentals").fetchone()[0]
    nm = conn.execute("SELECT COUNT(DISTINCT series) FROM macro").fetchone()[0]
    st = ingest.status(conn)
    return {"status": "ok", "version": config.VERSION, "db": "ok",
            "data": {"tickers_with_prices": n, "last_price_date": last, "fundamentals_tickers": nf, "macro_series": nm},
            "ingest": {"running": st["running"], "progress": st["progress"]},
            "keys": config.key_status()}


def _universe_rows(conn, only: str | None = None) -> list[dict]:
    agg = {r["ticker"]: r for r in conn.execute("SELECT ticker, MIN(date) a, MAX(date) b, COUNT(*) n FROM prices GROUP BY ticker")}
    out = []
    for t in conn.execute("SELECT * FROM tickers ORDER BY is_benchmark DESC, ticker"):
        if only and t["ticker"] != only:
            continue
        a = agg.get(t["ticker"])
        out.append({"ticker": t["ticker"], "name": t["name"], "cik": t["cik"], "sector": t["sector"],
                    "is_benchmark": bool(t["is_benchmark"]), "first_date": a["a"] if a else None,
                    "last_date": a["b"] if a else None, "bars": a["n"] if a else 0,
                    "label": "historical" if a else "unavailable", "source": _price_source(conn, t["ticker"])})
    return out


@app.get("/api/universe")
def universe(conn=Depends(get_conn)):
    return _universe_rows(conn)


class UniverseAdd(BaseModel):
    ticker: str


@app.post("/api/universe")
def universe_add(body: UniverseAdd, conn=Depends(get_conn)):
    try:
        t = normalize_ticker(body.ticker)
    except InvalidInput as e:
        raise ApiError(422, str(e))
    if ingest.status(conn)["running"]:
        raise ApiError(409, "an ingest job is running; try again when it finishes")
    try:
        ingest.add_ticker(conn, t)
    except NotFound as e:
        raise ApiError(422, f"{t} has no price data on Yahoo Finance ({e})")
    except SourceError as e:
        raise ApiError(502, f"could not reach the price source for {t}: {e}")
    return _universe_rows(conn, t)[0]


class IngestRequest(BaseModel):
    tickers: list[str] | None = Field(None, max_length=ingest.MAX_INGEST_TICKERS)
    what: list[str] | None = Field(None, max_length=3)


@app.post("/api/ingest")
def ingest_start(body: IngestRequest | None = None, conn=Depends(get_conn)):
    body = body or IngestRequest()
    if body.tickers is not None:
        try:
            tickers = list(dict.fromkeys(normalize_ticker(t) for t in body.tickers))
        except InvalidInput as e:
            raise ApiError(422, str(e))
        known = {r["ticker"] for r in conn.execute("SELECT ticker FROM tickers")}
        unknown = [t for t in tickers if t not in known]
        if unknown:
            raise ApiError(422, f"not in the universe: {', '.join(unknown)} (add with POST /api/universe)")
        body.tickers = tickers
    try:
        return {"job_id": ingest.start_job(body.tickers, body.what)}
    except ingest.IngestBusy as e:
        raise ApiError(409, str(e))
    except ValueError as e:
        raise ApiError(422, str(e))


@app.get("/api/ingest/status")
def ingest_status(conn=Depends(get_conn)):
    return ingest.status(conn)


# ------------------------------------------------------------------ data

@app.get("/api/prices/{ticker}")
def prices(ticker: str, start: str | None = None, end: str | None = None, conn=Depends(get_conn)):
    ticker = ticker.upper()
    if not conn.execute("SELECT 1 FROM tickers WHERE ticker=?", (ticker,)).fetchone():
        raise ApiError(404, f"{ticker} is not in the universe")
    q, args = "SELECT date,open,high,low,close,adj_close,volume FROM prices WHERE ticker=?", [ticker]
    if _check_date(start, "start"):
        q += " AND date>=?"
        args.append(start)
    if _check_date(end, "end"):
        q += " AND date<=?"
        args.append(end)
    rows = [{"date": r[0], "open": r[1], "high": r[2], "low": r[3], "close": r[4], "adj_close": r[5], "volume": r[6]}
            for r in conn.execute(q + " ORDER BY date", args)]
    return {"ticker": ticker, "label": "historical" if rows else "unavailable", "source": _price_source(conn, ticker), "rows": rows}


@app.get("/api/fundamentals/{ticker}")
def fundamentals(ticker: str, conn=Depends(get_conn)):
    ticker = ticker.upper()
    t = conn.execute("SELECT cik FROM tickers WHERE ticker=?", (ticker,)).fetchone()
    if not t:
        raise ApiError(404, f"{ticker} is not in the universe")
    cik = t["cik"]
    facts = [{"metric": r["metric"], "period_end": r["period_end"], "fiscal_year": r["fiscal_year"],
              "fiscal_period": r["fiscal_period"], "form": r["form"], "filed": r["filed"], "value": r["value"], "unit": r["unit"],
              "accession": r["accession"], "url": edgar.filing_url(cik, r["accession"]) if cik and r["accession"] else None}
             for r in conn.execute("SELECT * FROM fundamentals WHERE ticker=? ORDER BY period_end, metric, period_start", (ticker,))]
    r = db.last_ok(conn, edgar.NAME, ticker)
    return {"ticker": ticker, "cik": cik, "label": "historical" if facts else "unavailable",
            "source": {"name": edgar.NAME, "url": r["url"] if r else (edgar.FACTS.format(cik=cik) if cik else None),
                       "retrieved_at": r["retrieved_at"] if r else None}, "facts": facts}


def _macro_source(conn, sid):
    r = db.last_ok(conn, fred.NAME, sid)
    return {"name": fred.NAME, "url": r["url"] if r else fred.series_page(sid), "retrieved_at": r["retrieved_at"] if r else None}


@app.get("/api/macro")
def macro_list(conn=Depends(get_conn)):
    out = []
    for s in conn.execute("SELECT * FROM macro_series ORDER BY id"):
        a = conn.execute("SELECT MIN(date) a, MAX(date) b FROM macro WHERE series=?", (s["id"],)).fetchone()
        last = conn.execute("SELECT value FROM macro WHERE series=? ORDER BY date DESC LIMIT 1", (s["id"],)).fetchone()
        out.append({"id": s["id"], "title": s["title"], "units": s["units"], "first_date": a["a"], "last_date": a["b"],
                    "last_value": last["value"] if last else None, "label": "historical" if a["a"] else "unavailable",
                    "source": _macro_source(conn, s["id"])})
    return out


@app.get("/api/macro/{sid}")
def macro_series(sid: str, start: str | None = None, end: str | None = None, conn=Depends(get_conn)):
    sid = sid.upper()
    s = conn.execute("SELECT * FROM macro_series WHERE id=?", (sid,)).fetchone()
    if not s:
        raise ApiError(404, f"unknown macro series {sid}")
    q, args = "SELECT date,value FROM macro WHERE series=?", [sid]
    if _check_date(start, "start"):
        q += " AND date>=?"
        args.append(start)
    if _check_date(end, "end"):
        q += " AND date<=?"
        args.append(end)
    rows = [{"date": r[0], "value": r[1]} for r in conn.execute(q + " ORDER BY date", args)]
    return {"id": sid, "title": s["title"], "units": s["units"], "label": "historical" if rows else "unavailable",
            "source": _macro_source(conn, sid), "rows": rows}


@app.get("/api/strategies")
def strategies():
    return list_strategies()


# ------------------------------------------------------------------ backtests

_hits: deque = deque()
_hits_lock = threading.Lock()
RATE_LIMIT, RATE_WINDOW = 30, 60.0


def _rate_limit():
    # (c) sync routes run in a thread pool: check-and-append under a lock. A 429 is not counted; a request that passes
    # the limiter is counted even if it later fails validation (it still cost a request).
    with _hits_lock:
        now = time.monotonic()
        while _hits and now - _hits[0] > RATE_WINDOW:
            _hits.popleft()
        if len(_hits) >= RATE_LIMIT:
            raise ApiError(429, f"rate limit: at most {RATE_LIMIT} backtests per minute")
        _hits.append(now)


@app.post("/api/backtests")
def backtest_create(body: BacktestRequest, conn=Depends(get_conn)):
    _rate_limit()
    return service.run_request(conn, body)


@app.get("/api/backtests")
def backtest_list(q: str | None = None, conn=Depends(get_conn)):
    return service.list_results(conn, q)


@app.get("/api/backtests/{bid}")
def backtest_get(bid: str, conn=Depends(get_conn)):
    return service.get_result(conn, bid)


@app.delete("/api/backtests/{bid}")
def backtest_delete(bid: str, conn=Depends(get_conn)):
    cur = conn.execute("DELETE FROM backtests WHERE id=?", (bid,))
    conn.commit()
    if cur.rowcount == 0:
        raise ApiError(404, f"backtest {bid} not found")
    return {"deleted": True}


def _csv(header, rows) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


@app.get("/api/backtests/{bid}/export")
def backtest_export(bid: str, kind: str = Query("json", pattern="^(equity|trades|json)$"), conn=Depends(get_conn)):
    r = service.get_result(conn, bid)
    if kind == "equity":
        body = _csv(["date", "equity", "benchmark_equity", "cash", "drawdown"],
                    zip(r["dates"], r["equity"], r["benchmark_equity"], r["cash"], r["drawdown"]))
        mt, fn = "text/csv", f"backtest_{bid}_equity.csv"
    elif kind == "trades":
        body = _csv(["date", "ticker", "side", "shares", "price", "notional", "cost"],
                    [[t["date"], t["ticker"], t["side"], t["shares"], t["price"], t["notional"], t["cost"]] for t in r["trades"]])
        mt, fn = "text/csv", f"backtest_{bid}_trades.csv"
    else:
        body, mt, fn = json.dumps(r), "application/json", f"backtest_{bid}.json"
    return Response(body, media_type=mt, headers={"Content-Disposition": f'attachment; filename="{fn}"'})


@app.get("/api/backtests/{bid}/explain")
def backtest_explain(bid: str, date: str | None = None, conn=Depends(get_conn)):
    _check_date(date, "date")
    return analyst.explain(service.get_result(conn, bid), service.get_decisions(conn, bid), date)


# ------------------------------------------------------------------ settings / sources

def _settings_view(conn) -> dict:
    s = db.get_settings(conn)
    keys = config.key_status()
    return {"initial_capital": s["initial_capital"], "cost_bps": s["cost_bps"], "slippage_bps": s["slippage_bps"],
            "rebalance": s["rebalance"], "benchmark": s["benchmark"], "sec_user_agent": s["sec_user_agent"], "keys": keys}


@app.get("/api/settings")
def settings_get(conn=Depends(get_conn)):
    return _settings_view(conn)


@app.put("/api/settings")
def settings_put(body: SettingsUpdate, conn=Depends(get_conn)):
    vals = {k: v for k, v in body.model_dump().items() if v is not None}
    if "benchmark" in vals:
        vals["benchmark"] = vals["benchmark"].strip().upper()
        if not conn.execute("SELECT 1 FROM tickers WHERE ticker=?", (vals["benchmark"],)).fetchone():
            raise ApiError(422, f"benchmark {vals['benchmark']} is not in the universe")
        if not conn.execute("SELECT 1 FROM prices WHERE ticker=? LIMIT 1", (vals["benchmark"],)).fetchone():
            raise ApiError(422, f"benchmark {vals['benchmark']} has no price data; ingest it first")  # (d)
    db.save_settings(conn, vals)
    return _settings_view(conn)


@app.get("/api/sources")
def sources(conn=Depends(get_conn)):
    def info(src_like: str):
        ok = conn.execute("SELECT retrieved_at FROM ingest_log WHERE source LIKE ? AND status='ok' ORDER BY id DESC LIMIT 1", (src_like,)).fetchone()
        er = conn.execute("SELECT message, retrieved_at FROM ingest_log WHERE source LIKE ? AND status='error' ORDER BY id DESC LIMIT 1", (src_like,)).fetchone()
        last_ok_ts = ok["retrieved_at"] if ok else None
        last_err = er["message"] if er else None
        if ok and (not er or er["retrieved_at"] <= ok["retrieved_at"]):
            status = "ok"
        elif er:
            status = "error"
        else:
            status = "not_run"
        return status, last_ok_ts, last_err
    keys = config.key_status()
    rows = []
    for name, kind, like, url, note in [
        (yahoo.NAME, "prices", "Yahoo%", "https://query1.finance.yahoo.com/v8/finance/chart/",
         "Daily OHLCV with adjusted close. Unofficial and undocumented; may break without notice."),
        (edgar.NAME, "fundamentals", edgar.NAME, "https://data.sec.gov/api/xbrl/companyfacts/",
         "Official, keyless. Facts are point-in-time: earliest filing date per period is kept."),
        ("SEC EDGAR submissions", "fundamentals", "SEC EDGAR submissions", "https://data.sec.gov/submissions/",
         "Used to verify the ticker to CIK map and detect new filings."),
        (fred.NAME, "macro", fred.NAME, fred.BASE,
         "Keyless CSV (default HTTP agent only). Monthly series (CPI, UNRATE, FEDFUNDS) are not publication-lagged and are not used by any strategy."),
    ]:
        status, ok_ts, err = info(like)
        rows.append({"name": name, "kind": kind, "status": status, "label": "historical", "last_success": ok_ts,
                     "last_error": err, "url": url, "note": note})
    if keys["alphavantage"]:
        status, ok_ts, err = info("Alpha Vantage%")
        status = status if status != "not_run" else "configured_untested"
    else:
        status, ok_ts, err = "authentication_required", None, None
    rows.append({"name": alphavantage.NAME, "kind": "prices", "status": status, "label": "unavailable" if not keys["alphavantage"] else "historical",
                 "last_success": ok_ts, "last_error": err, "url": alphavantage.BASE,
                 "note": "Optional fallback when Yahoo fails. Needs ALPHAVANTAGE_API_KEY. Unadjusted close. Not tested with a real key."})
    rows.append({"name": "Anthropic Messages API (narration)", "kind": "narration",
                 "status": "configured_untested" if keys["anthropic"] else "authentication_required",
                 "label": "estimated" if keys["anthropic"] else "unavailable", "last_success": None, "last_error": None,
                 "url": "https://api.anthropic.com/v1/messages",
                 "note": "Optional. Needs ANTHROPIC_API_KEY; output is labelled estimated. Without a key explanations stay deterministic."})
    return rows
