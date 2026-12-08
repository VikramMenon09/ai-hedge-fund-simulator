"""Glue between the database and the pure engine: loading inputs, validating requests, storing results."""
from __future__ import annotations

import json
import sqlite3
import uuid
import zlib
from datetime import date
from typing import Literal, Optional

import numpy as np
from pydantic import BaseModel, Field

from . import config, db, ingest
from .engine.backtest import BacktestError, run_backtest
from .engine.strategies import STRATEGIES, resolve_params
from .sources import edgar, fred, yahoo


class ApiError(Exception):
    def __init__(self, status: int, detail: str):
        self.status, self.detail = status, detail


class BacktestRequest(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    strategy: str
    params: dict = Field(default_factory=dict)
    tickers: list[str] = Field(min_length=1, max_length=50)
    start: date
    end: date
    # allow_inf_nan=False: Infinity / NaN / 1e999 are a 422, never a 500 (F6)
    initial_capital: Optional[float] = Field(None, ge=1_000, le=1e10, allow_inf_nan=False)
    cost_bps: Optional[float] = Field(None, ge=0, le=200, allow_inf_nan=False)
    slippage_bps: Optional[float] = Field(None, ge=0, le=200, allow_inf_nan=False)
    rebalance: Optional[Literal["daily", "weekly", "monthly"]] = None
    benchmark: Optional[str] = None


class SettingsUpdate(BaseModel):
    initial_capital: Optional[float] = Field(None, ge=1_000, le=1e10, allow_inf_nan=False)
    cost_bps: Optional[float] = Field(None, ge=0, le=200, allow_inf_nan=False)
    slippage_bps: Optional[float] = Field(None, ge=0, le=200, allow_inf_nan=False)
    rebalance: Optional[Literal["daily", "weekly", "monthly"]] = None
    benchmark: Optional[str] = None
    sec_user_agent: Optional[str] = Field(None, min_length=8, max_length=200)


# ------------------------------------------------------------------ loaders

def load_prices(conn: sqlite3.Connection, tickers, end: str | None = None) -> dict:
    out = {}
    for t in tickers:
        q = "SELECT date,open,high,low,close,adj_close,volume FROM prices WHERE ticker=?"
        args: list = [t]
        if end:
            q += " AND date<=?"
            args.append(end)
        rows = conn.execute(q + " ORDER BY date", args).fetchall()
        if not rows:
            continue
        num = np.array([tuple(r)[1:] for r in rows], dtype=float)
        out[t] = {"dates": np.array([r[0] for r in rows], dtype="datetime64[D]"), "open": num[:, 0], "high": num[:, 1],
                  "low": num[:, 2], "close": num[:, 3], "adj_close": num[:, 4], "volume": num[:, 5]}
    return out


def load_fundamentals(conn: sqlite3.Connection, tickers) -> dict:
    out = {}
    for t in tickers:
        info = conn.execute("SELECT cik FROM tickers WHERE ticker=?", (t,)).fetchone()
        eps = [{"start": r["period_start"], "end": r["period_end"], "filed": r["filed"], "val": r["value"], "form": r["form"],
                "accn": r["accession"]} for r in conn.execute(
                    "SELECT period_start,period_end,filed,value,form,accession FROM fundamentals "
                    "WHERE ticker=? AND metric='eps_diluted' ORDER BY period_end, filed", (t,))]
        splits = [(r["date"], r["numerator"] / r["denominator"]) for r in
                  conn.execute("SELECT date,numerator,denominator FROM splits WHERE ticker=? AND denominator>0", (t,))]
        out[t] = {"cik": info["cik"] if info else None, "eps": eps, "splits": splits}
    return out


def load_macro(conn: sqlite3.Connection, ids) -> dict:
    out = {}
    for sid in ids:
        rows = conn.execute("SELECT date,value FROM macro WHERE series=? ORDER BY date", (sid,)).fetchall()
        if rows:
            out[sid] = {"dates": np.array([r[0] for r in rows], dtype="datetime64[D]"),
                        "values": np.array([r[1] for r in rows], dtype=float)}
    return out


# ------------------------------------------------------------------ backtests

def _src(conn, name, source_key, target, url_fallback) -> dict:
    r = db.last_ok(conn, source_key, target)
    return {"name": name, "url": r["url"] if r else url_fallback, "retrieved_at": r["retrieved_at"] if r else None}


def run_request(conn: sqlite3.Connection, req: BacktestRequest) -> dict:
    s = db.get_settings(conn)
    if req.start >= req.end:
        raise ApiError(422, "start must be before end")
    if req.strategy not in STRATEGIES:
        raise ApiError(422, f"unknown strategy '{req.strategy}'; see GET /api/strategies")
    try:
        params = resolve_params(req.strategy, req.params)
    except ValueError as e:
        raise ApiError(422, str(e))
    tickers = list(dict.fromkeys(t.strip().upper() for t in req.tickers))
    bench = (req.benchmark or s["benchmark"]).strip().upper()
    known = {r["ticker"]: r for r in conn.execute("SELECT ticker, price_source FROM tickers")}
    unknown = [t for t in tickers + [bench] if t not in known]
    if unknown:
        raise ApiError(422, f"not in the universe: {', '.join(unknown)} (add with POST /api/universe)")
    st = ingest.status(conn)
    have = {r["ticker"] for r in conn.execute("SELECT DISTINCT ticker FROM prices")}
    missing = [t for t in tickers + [bench] if t not in have]
    if missing:
        if st["running"]:
            p = st["progress"]
            raise ApiError(409, f"Price data is not available yet for {', '.join(missing)}: the data ingest is still running "
                                f"({p['done']}/{p['total']} steps). Retry when GET /api/ingest/status shows running=false.")
        if not have:
            raise ApiError(409, "No price data has been ingested yet. Start it with POST /api/ingest and wait for it to finish.")
        raise ApiError(422, f"no price data for: {', '.join(missing)}. Re-run ingestion with POST /api/ingest.")
    cfg = {"strategy": req.strategy, "params": params, "tickers": tickers, "start": req.start.isoformat(), "end": req.end.isoformat(),
           "initial_capital": req.initial_capital if req.initial_capital is not None else s["initial_capital"],
           "cost_bps": req.cost_bps if req.cost_bps is not None else s["cost_bps"],
           "slippage_bps": req.slippage_bps if req.slippage_bps is not None else s["slippage_bps"],
           "rebalance": req.rebalance or s["rebalance"], "benchmark": bench}
    uses = STRATEGIES[req.strategy]["uses"]
    prices = load_prices(conn, set(tickers) | {bench}, cfg["end"])
    funds = load_fundamentals(conn, tickers) if "fundamentals" in uses else {}
    macro_ids = ["DGS3MO"] + (["T10Y2Y"] if "macro" in uses else [])
    macro = load_macro(conn, macro_ids)
    try:
        res = run_backtest(cfg, prices, funds, macro)
    except BacktestError as e:
        raise ApiError(422, str(e))
    # provenance
    srcs = [_src(conn, f"{yahoo.NAME}: {t}", "Yahoo Finance chart API (unofficial)", t, yahoo.BASE.format(t=t))
            for t in sorted(set(tickers) | {bench})]
    if "fundamentals" in uses:
        srcs += [_src(conn, f"{edgar.NAME}: {t}", edgar.NAME, t, edgar.FACTS.format(cik=funds[t]["cik"] or 0))
                 for t in tickers if funds.get(t, {}).get("eps")]
    srcs += [_src(conn, f"{fred.NAME}: {m}", fred.NAME, m, fred.series_page(m)) for m in macro]
    res["sources"] = srcs
    for ps, label in ingest.UNADJUSTED_SOURCES.items():
        un = [t for t in set(tickers) | {bench} if known[t]["price_source"] == ps]
        if un:
            res["warnings"].append(f"Prices for {', '.join(sorted(un))} come from {label} and are NOT dividend-adjusted.")
    decisions = res.pop("decision_log")
    res["id"] = uuid.uuid4().hex[:12]
    res["name"] = (req.name or "").strip() or f"{STRATEGIES[req.strategy]['name']} {cfg['start']} to {cfg['end']}"
    res["created_at"] = db.utcnow()
    conn.execute(
        'INSERT INTO backtests (id,name,strategy,created_at,start,"end",metrics_json,benchmark_metrics_json,result_blob,decisions_blob) '
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (res["id"], res["name"], req.strategy, res["created_at"], cfg["start"], cfg["end"], json.dumps(res["metrics"]),
         json.dumps(res["benchmark_metrics"]), zlib.compress(json.dumps(res).encode(), 6),
         zlib.compress(json.dumps(decisions).encode(), 6)))
    conn.commit()
    ordered = {k: res[k] for k in ("id", "name", "created_at")}
    ordered.update({k: v for k, v in res.items() if k not in ordered})
    return ordered


def get_result(conn: sqlite3.Connection, bid: str) -> dict:
    r = conn.execute("SELECT result_blob FROM backtests WHERE id=?", (bid,)).fetchone()
    if not r:
        raise ApiError(404, f"backtest {bid} not found")
    return json.loads(zlib.decompress(r["result_blob"]))


def get_decisions(conn: sqlite3.Connection, bid: str) -> list:
    r = conn.execute("SELECT decisions_blob FROM backtests WHERE id=?", (bid,)).fetchone()
    if not r or r["decisions_blob"] is None:
        raise ApiError(404, f"backtest {bid} not found")
    return json.loads(zlib.decompress(r["decisions_blob"]))


def list_results(conn: sqlite3.Connection, q: str | None) -> list[dict]:
    sql = "SELECT id,name,strategy,created_at,start,\"end\",metrics_json,benchmark_metrics_json FROM backtests"
    args: list = []
    if q:
        lit = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")  # q is literal text, not a LIKE pattern
        sql += " WHERE name LIKE ? ESCAPE '\\' OR strategy LIKE ? ESCAPE '\\'"
        args = [f"%{lit}%", f"%{lit}%"]
    keep = ("cagr", "sharpe", "max_drawdown", "total_return")
    out = []
    for r in conn.execute(sql + " ORDER BY created_at DESC, rowid DESC", args):
        m, b = json.loads(r["metrics_json"]), json.loads(r["benchmark_metrics_json"])
        out.append({"id": r["id"], "name": r["name"], "strategy": r["strategy"], "created_at": r["created_at"],
                    "start": r["start"], "end": r["end"], "metrics": {k: m.get(k) for k in keep},
                    "benchmark_metrics": {k: b.get(k) for k in keep}})
    return out
