"""Ingestion jobs (background thread), incremental updates, validation, data-quality report."""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import uuid
from datetime import date, timedelta

from . import config, db
from .sources import alphavantage, edgar, fred, yahoo
from .sources.http import NotFound, SourceError, normalize_ticker

log = logging.getLogger(__name__)

_lock = threading.RLock()
_job: dict = {"running": False, "job_id": None, "started_at": None, "finished_at": None, "steps": [], "quality": None}


MAX_INGEST_TICKERS = 50


class IngestBusy(Exception):
    pass


# ---------------------------------------------------------------- prices

UNADJUSTED_SOURCES = {"alphavantage": "Alpha Vantage TIME_SERIES_DAILY", "yahoo_unadjusted": "Yahoo Finance without adjclose"}


def ingest_prices(conn: sqlite3.Connection, ticker: str, job_id: str | None = None, full: bool = False) -> dict:
    row = conn.execute("SELECT MAX(date) d, COUNT(*) n FROM prices WHERE ticker=?", (ticker,)).fetchone()
    last, stored_n = row["d"], row["n"]
    cur = conn.execute("SELECT price_source FROM tickers WHERE ticker=?", (ticker,)).fetchone()
    # Stored bars from an unadjusted source are replaced by a full Yahoo history (an incremental merge would mix bases
    # and relabel the ticker as adjusted).
    if cur and cur["price_source"] in UNADJUSTED_SOURCES:
        full = True
    start = date.fromisoformat(config.PRICE_START)
    incremental = bool(last) and not full
    if incremental:
        start = max(start, date.fromisoformat(last) - timedelta(days=7))
    fallback = False
    try:
        data = yahoo.fetch_daily(ticker, start)
        source, price_source = yahoo.NAME, "yahoo"
        if incremental and data.get("adjusted", True):
            # Dividends/splits rebase adj_close (and close) of old bars: detect and fall back to a full refetch.
            stored = {r["date"]: (r["close"], r["adj_close"]) for r in
                      conn.execute("SELECT date, close, adj_close FROM prices WHERE ticker=? AND date>=?", (ticker, start.isoformat()))}
            for r in data["rows"]:
                s = stored.get(r[0])
                if s and (abs(r[4] / s[0] - 1) > 1e-6 or abs(r[5] / s[1] - 1) > 1e-6):
                    log.info("%s: adjusted history changed (dividend/split); doing a full refetch", ticker)
                    data = yahoo.fetch_daily(ticker, date.fromisoformat(config.PRICE_START))
                    incremental = False
                    break
    except SourceError as e:
        key = config.env("ALPHAVANTAGE_API_KEY")
        if not key or isinstance(e, NotFound):
            raise
        if stored_n:
            # F1: the fallback is unadjusted (and was compact = ~100 bars): it must never replace stored adjusted history.
            raise SourceError(f"Yahoo failed ({e}); Alpha Vantage fallback NOT used because {ticker} already has "
                              f"{stored_n} stored bars (fallback prices are not dividend-adjusted). Stored history kept unchanged.")
        log.warning("%s: Yahoo failed (%s) and no prices are stored; trying the Alpha Vantage fallback (full history)", ticker, e)
        data = alphavantage.fetch_daily(ticker, key, full=True)
        source, price_source, incremental, fallback = alphavantage.NAME, "alphavantage", False, True
    if not data.get("adjusted", True):
        if stored_n and not fallback:
            # (a) never let an unadjusted Yahoo response overwrite stored adjusted bars
            raise SourceError(f"Yahoo returned no adjusted close for {ticker}; the {stored_n} stored bars were kept unchanged")
        if not fallback:
            price_source = "yahoo_unadjusted"
    with conn:
        if not incremental and not fallback:
            conn.execute("DELETE FROM prices WHERE ticker=?", (ticker,))
            conn.execute("DELETE FROM splits WHERE ticker=?", (ticker,))
        verb = "INSERT OR IGNORE" if fallback else "INSERT OR REPLACE"  # the fallback never overwrites a stored row
        conn.executemany(f"{verb} INTO prices VALUES (?,?,?,?,?,?,?,?)", [(ticker, *r) for r in data["rows"]])
        conn.executemany("INSERT OR REPLACE INTO splits VALUES (?,?,?,?)", [(ticker, *s) for s in data["splits"]])
        conn.execute("UPDATE tickers SET price_source=? WHERE ticker=?", (price_source, ticker))
        if data.get("name"):
            conn.execute("UPDATE tickers SET name=COALESCE(name, ?) WHERE ticker=?", (data["name"], ticker))
    db.log_ingest(conn, job_id, source, ticker, data["url"], data["retrieved_at"], len(data["rows"]), data["sha256"],
                  "ok", "incremental" if incremental else "full", data["extra"])
    msg = ("incremental from " + start.isoformat()) if incremental else "full history"
    if price_source in UNADJUSTED_SOURCES:
        msg += f" from {UNADJUSTED_SOURCES[price_source]} (NOT dividend-adjusted)"
    return {"rows": len(data["rows"]), "message": msg}


# ---------------------------------------------------------------- fundamentals

def ingest_fundamentals(conn: sqlite3.Connection, ticker: str, job_id: str | None = None) -> dict:
    t = conn.execute("SELECT cik, name FROM tickers WHERE ticker=?", (ticker,)).fetchone()
    if not t or t["cik"] is None:
        return {"rows": 0, "message": "no CIK (prices only)"}
    cik = int(t["cik"])
    ua = db.get_settings(conn)["sec_user_agent"]
    sub = edgar.fetch_submissions(cik, ua)
    name_hint = (t["name"] or "").split()[0].upper() if t["name"] else ""
    if sub["tickers"]:
        status = "verified" if ticker.upper() in sub["tickers"] else "mismatch"
    else:
        status = "name_match" if name_hint and name_hint in (sub["name"] or "").upper() else "mismatch"
    conn.execute("UPDATE tickers SET cik_status=? WHERE ticker=?", (status, ticker))
    conn.commit()
    db.log_ingest(conn, job_id, "SEC EDGAR submissions", ticker, sub["url"], sub["retrieved_at"], 1, sub["sha256"], "ok",
                  f"cik_status={status}; edgar tickers={sub['tickers']}; name={sub['name']}")
    if status == "mismatch":
        raise SourceError(f"CIK {cik} does not match {ticker} (EDGAR tickers {sub['tickers']}, name {sub['name']}); fundamentals skipped")
    have = conn.execute("SELECT MAX(filed) m, COUNT(*) n FROM fundamentals WHERE ticker=?", (ticker,)).fetchone()
    if have["n"] and sub["latest_filed"] and sub["latest_filed"] <= have["m"]:
        return {"rows": 0, "message": f"up to date (latest 10-K/10-Q filed {sub['latest_filed']})"}
    data = edgar.fetch_facts(cik, ua)  # parsed facts only; the raw payload is never stored
    with conn:
        conn.execute("DELETE FROM fundamentals WHERE ticker=?", (ticker,))
        conn.executemany(
            "INSERT OR REPLACE INTO fundamentals VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [(ticker, f["metric"], f["start"], f["end"], f["fy"], f["fp"], f["form"], f["filed"], f["val"], f["unit"], f["accn"])
             for f in data["facts"]])
    db.log_ingest(conn, job_id, edgar.NAME, ticker, data["url"], data["retrieved_at"], len(data["facts"]), data["sha256"], "ok", "full")
    return {"rows": len(data["facts"]), "message": f"{len(data['facts'])} facts"}


# ---------------------------------------------------------------- macro

def ingest_macro(conn: sqlite3.Connection, sid: str, job_id: str | None = None) -> dict:
    last = conn.execute("SELECT MAX(date) d FROM macro WHERE series=?", (sid,)).fetchone()["d"]
    since = date.fromisoformat(last) if last else None
    data = fred.fetch_series(sid, since)
    with conn:
        conn.executemany("INSERT OR REPLACE INTO macro VALUES (?,?,?)", [(sid, d, v) for d, v in data["rows"]])
    db.log_ingest(conn, job_id, fred.NAME, sid, data["url"], data["retrieved_at"], len(data["rows"]), data["sha256"], "ok",
                  "incremental" if since else "full")
    return {"rows": len(data["rows"]), "message": "incremental" if since else "full history"}


# ---------------------------------------------------------------- jobs

def _plan(conn, tickers, what) -> list[dict]:
    steps = []
    if tickers:
        # F4: the API validates too; this keeps any other caller from sending an unvalidated symbol to a source.
        universe = list(dict.fromkeys(normalize_ticker(t) for t in tickers))
        known = {r["ticker"] for r in conn.execute("SELECT ticker FROM tickers")}
        unknown = [t for t in universe if t not in known]
        if unknown:
            raise ValueError(f"not in the universe: {', '.join(unknown)} (add with POST /api/universe)")
    else:
        universe = [r["ticker"] for r in conn.execute("SELECT ticker FROM tickers ORDER BY is_benchmark DESC, ticker")]
    if "prices" in what:
        steps += [{"source": "yahoo", "target": t, "kind": "prices"} for t in universe]
    if "fundamentals" in what:
        for t in universe:
            r = conn.execute("SELECT cik, is_benchmark FROM tickers WHERE ticker=?", (t,)).fetchone()
            if r and r["cik"] is not None and not r["is_benchmark"]:
                steps.append({"source": "edgar", "target": t, "kind": "fundamentals"})
    if "macro" in what:
        steps += [{"source": "fred", "target": s, "kind": "macro"} for s in config.FRED_SERIES]
    for s in steps:
        s.update(status="pending", rows=0, message="")
    return steps


def start_job(tickers: list[str] | None = None, what: list[str] | None = None) -> str:
    what = what or ["prices", "fundamentals", "macro"]
    bad = [w for w in what if w not in ("prices", "fundamentals", "macro")]
    if bad:
        raise ValueError(f"unknown ingest target(s): {bad[:5]}")
    if tickers is not None and len(tickers) > MAX_INGEST_TICKERS:
        raise ValueError(f"at most {MAX_INGEST_TICKERS} tickers per ingest request ({len(tickers)} given)")
    with _lock:
        if _job["running"]:
            raise IngestBusy("an ingest job is already running")
        conn = db.connect()
        try:
            steps = _plan(conn, tickers, what)
        finally:
            conn.close()
        job_id = uuid.uuid4().hex[:10]
        _job.update(running=True, job_id=job_id, started_at=db.utcnow(), finished_at=None, steps=steps, quality=None)
    threading.Thread(target=_run, args=(job_id,), name=f"ingest-{job_id}", daemon=True).start()
    return job_id


def _run(job_id: str) -> None:
    conn = db.connect()
    log.info("ingest job %s started (%d steps)", job_id, len(_job["steps"]))
    try:
        for step in _job["steps"]:
            fn = {"prices": ingest_prices, "fundamentals": ingest_fundamentals, "macro": ingest_macro}[step["kind"]]
            try:
                res = fn(conn, step["target"], job_id)
                step.update(status="ok", rows=res["rows"], message=res["message"])
            except Exception as e:  # per-source capture: one failure never stops the job
                log.warning("ingest step %s %s failed: %s", step["source"], step["target"], e)
                step.update(status="error", message=str(e)[:300])
                db.log_ingest(conn, job_id, step["source"], step["target"], None, db.utcnow(), 0, None, "error", str(e)[:500])
            time.sleep(0.2)
        quality = quality_report(conn)
        db.save_settings(conn, {"last_quality": quality})
        _job["quality"] = quality
    except Exception:
        log.exception("ingest job %s crashed", job_id)
    finally:
        _job.update(running=False, finished_at=db.utcnow())
        conn.close()
        log.info("ingest job %s finished", job_id)


def status(conn: sqlite3.Connection) -> dict:
    with _lock:
        out = {k: _job[k] for k in ("running", "job_id", "started_at", "finished_at")}
        out["steps"] = [{k: s[k] for k in ("source", "target", "status", "rows", "message")} for s in _job["steps"]]
        done = sum(1 for s in _job["steps"] if s["status"] != "pending")
        out["progress"] = {"done": done, "total": len(_job["steps"])}
        q = _job["quality"]
    if q is None:
        q = db.get_settings(conn).get("last_quality") or quality_report(conn)
    out["quality"] = q
    return out


def add_ticker(conn: sqlite3.Connection, ticker: str) -> dict:
    """Validate a new ticker against Yahoo, add it (CIK only if in the built-in map; no EDGAR lookup), ingest prices.
    A failed add of a NEW ticker leaves no row behind, whatever the error (F7)."""
    ticker = normalize_ticker(ticker)
    exists = conn.execute("SELECT 1 FROM tickers WHERE ticker=?", (ticker,)).fetchone()
    if not exists:
        conn.execute("INSERT INTO tickers (ticker,name,cik,sector,is_benchmark,added_at) VALUES (?,?,?,?,0,?)",
                     (ticker, None, config.CIK_MAP.get(ticker), None, db.utcnow()))
        conn.commit()
    try:
        res = ingest_prices(conn, ticker, None, full=True)
    except BaseException:
        if not exists:
            with conn:
                conn.execute("DELETE FROM prices WHERE ticker=?", (ticker,))
                conn.execute("DELETE FROM splits WHERE ticker=?", (ticker,))
                conn.execute("DELETE FROM tickers WHERE ticker=?", (ticker,))
        raise
    if config.CIK_MAP.get(ticker) is not None:
        try:
            ingest_fundamentals(conn, ticker)
        except Exception as e:
            log.warning("fundamentals for new ticker %s failed: %s", ticker, e)
    return res


# ---------------------------------------------------------------- quality

def quality_report(conn: sqlite3.Connection) -> dict:
    bench = db.get_settings(conn)["benchmark"]
    bdates = [r["date"] for r in conn.execute("SELECT date FROM prices WHERE ticker=? ORDER BY date", (bench,))]
    bset = set(bdates)
    blast = bdates[-1] if bdates else None
    items, issues = [], []
    for t in conn.execute("SELECT ticker FROM tickers ORDER BY is_benchmark DESC, ticker"):
        tk = t["ticker"]
        agg = conn.execute("SELECT COUNT(*) n, MIN(date) a, MAX(date) b, "
                           "SUM(CASE WHEN open<=0 OR high<=0 OR low<=0 OR close<=0 OR adj_close<=0 THEN 1 ELSE 0 END) np "
                           "FROM prices WHERE ticker=?", (tk,)).fetchone()
        if not agg["n"]:
            items.append({"ticker": tk, "bars": 0, "first_date": None, "last_date": None, "missing_bars_vs_benchmark": None,
                          "duplicate_dates": 0, "non_positive_prices": 0, "stale": True})
            issues.append(f"{tk}: no price data")
            continue
        have = {r["date"] for r in conn.execute("SELECT date FROM prices WHERE ticker=?", (tk,))}
        missing = sum(1 for d in bdates if agg["a"] <= d <= agg["b"] and d not in have)
        extra = conn.execute("SELECT extra FROM ingest_log WHERE source LIKE 'Yahoo%' AND target=? AND status='ok' ORDER BY id DESC LIMIT 1", (tk,)).fetchone()
        ex = json.loads(extra["extra"]) if extra and extra["extra"] else {}
        stale = bool(blast) and (date.fromisoformat(blast) - date.fromisoformat(agg["b"])).days > 7
        items.append({"ticker": tk, "bars": agg["n"], "first_date": agg["a"], "last_date": agg["b"],
                      "missing_bars_vs_benchmark": missing, "duplicate_dates": ex.get("duplicate_dates", 0),
                      "dropped_null_bars": ex.get("dropped_null_bars", 0), "non_positive_prices": agg["np"] or 0,
                      "stale": stale})
        if stale:
            issues.append(f"{tk}: stale, last bar {agg['b']} vs benchmark {blast}")
        if missing:
            issues.append(f"{tk}: {missing} bars missing vs benchmark calendar")
        if agg["np"]:
            issues.append(f"{tk}: {agg['np']} non-positive prices")
    return {"generated_at": db.utcnow(), "benchmark": bench, "benchmark_last_date": blast, "tickers": items,
            "totals": {"tickers": len(items), "with_prices": sum(1 for i in items if i["bars"]),
                       "stale": sum(1 for i in items if i["stale"]),
                       "missing_bars": sum(i["missing_bars_vs_benchmark"] or 0 for i in items)},
            "issues": issues}
