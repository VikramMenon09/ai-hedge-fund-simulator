"""Yahoo Finance chart endpoint (unofficial, keyless)."""
from __future__ import annotations

import logging
import time
from datetime import date, datetime, timezone
from urllib.parse import quote

from .. import config
from .http import NotFound, SourceError, fetch, normalize_ticker

log = logging.getLogger(__name__)
BASE = "https://query1.finance.yahoo.com/v8/finance/chart/{t}"
NAME = "Yahoo Finance chart API (unofficial)"


def chart_url(ticker: str) -> str:
    """The chart URL with the (validated) ticker percent-encoded as one path segment."""
    return BASE.format(t=quote(normalize_ticker(ticker), safe=""))


def fetch_daily(ticker: str, start: date, user_agent: str | None = None) -> dict:
    ticker = normalize_ticker(ticker)  # defensive: the API validates too
    p1 = int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp())
    p2 = int(time.time()) + 86400
    f = fetch(chart_url(ticker), params={"period1": p1, "period2": p2, "interval": "1d", "events": "div,split"},
              headers={"User-Agent": user_agent or config.DEFAULT_USER_AGENT})
    j = f.response.json()
    chart = j.get("chart") or {}
    if chart.get("error"):
        raise NotFound(f"Yahoo: {chart['error'].get('description', chart['error'])}")
    res = (chart.get("result") or [None])[0]
    if not res or not res.get("timestamp"):
        raise NotFound(f"Yahoo returned no bars for {ticker}")
    meta = res.get("meta", {})
    off = int(meta.get("gmtoffset") or 0)
    q = res["indicators"]["quote"][0]
    adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose")
    adjusted = bool(adj)  # no adjclose array at all: close is used and the ticker is flagged unadjusted by ingest
    if not adjusted:
        log.warning("%s: Yahoo response has no adjclose; using unadjusted close", ticker)
    today = datetime.now(timezone.utc)
    rows: dict[str, tuple] = {}
    dropped_null = dups = nonpos = partial = 0
    for n, ts in enumerate(res["timestamp"]):
        o, h, l, c, v = (q[k][n] for k in ("open", "high", "low", "close", "volume"))
        a = adj[n] if adj else c
        if None in (o, h, l, c) or a is None:
            dropped_null += 1
            continue
        if min(o, h, l, c, a) <= 0:
            nonpos += 1
            continue
        d = datetime.fromtimestamp(ts + off, tz=timezone.utc).date()
        if d == today.date() and today.hour * 60 + today.minute < 21 * 60 + 30:
            partial += 1  # today's bar is not final until after the US close
            continue
        key = d.isoformat()
        if key in rows:
            dups += 1
        rows[key] = (key, float(o), float(h), float(l), float(c), float(a), float(v or 0))
    splits = []
    for s in (res.get("events") or {}).get("splits", {}).values():
        d = datetime.fromtimestamp(s["date"] + off, tz=timezone.utc).date().isoformat()
        splits.append((d, float(s["numerator"]), float(s["denominator"])))
    if not rows:
        raise NotFound(f"Yahoo returned no usable bars for {ticker}")
    return {
        "rows": [rows[k] for k in sorted(rows)], "splits": splits,
        "name": meta.get("longName") or meta.get("shortName"),
        "url": f.url, "sha256": f.sha256, "retrieved_at": f.retrieved_at, "adjusted": adjusted,
        "extra": {"dropped_null_bars": dropped_null, "duplicate_dates": dups,
                  "non_positive_dropped": nonpos, "partial_today_dropped": partial,
                  **({} if adjusted else {"adjclose_missing": True})},
    }
