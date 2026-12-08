"""Optional Alpha Vantage TIME_SERIES_DAILY adapter. Only used when ALPHAVANTAGE_API_KEY is set, and only for a ticker
that has NO stored prices (ingest.ingest_prices never lets it replace stored adjusted history).

NOT TESTED with a real key. TIME_SERIES_DAILY is not dividend-adjusted: adj_close is set equal
to close and the ticker is flagged price_source='alphavantage' so the engine can warn.
Whether outputsize=full is available on a free key was not verified; if it is refused, the error surfaces as a step error.
"""
from __future__ import annotations

import re

from .http import SourceError, fetch, normalize_ticker

BASE = "https://www.alphavantage.co/query"
NAME = "Alpha Vantage TIME_SERIES_DAILY"


def _redact(text: str, api_key: str) -> str:
    return text.replace(api_key, "REDACTED") if api_key else text


def fetch_daily(ticker: str, api_key: str, full: bool = False) -> dict:
    # The ticker goes in the query string (httpx percent-encodes params); there is no user-derived path segment.
    ticker = normalize_ticker(ticker)
    f = fetch(BASE, params={"function": "TIME_SERIES_DAILY", "symbol": ticker, "outputsize": "full" if full else "compact",
                            "apikey": api_key}, max_bytes=50_000_000)
    j = f.response.json()
    ts = j.get("Time Series (Daily)")
    if not ts:
        msg = j.get("Error Message") or j.get("Note") or j.get("Information") or "no time series in response"
        raise SourceError(_redact(f"Alpha Vantage: {msg}", api_key)[:300])
    rows = []
    for d in sorted(ts):
        b = ts[d]
        o, h, l, c = (float(b[k]) for k in ("1. open", "2. high", "3. low", "4. close"))
        if min(o, h, l, c) <= 0:
            continue
        rows.append((d, o, h, l, c, c, float(b["5. volume"])))
    # the key is never stored: blank the apikey value (in whatever encoding httpx used) in the provenance URL
    url = re.sub(r"(apikey=)[^&]*", r"\1REDACTED", f.url)
    return {"rows": rows, "splits": [], "name": None, "url": url, "sha256": f.sha256,
            "retrieved_at": f.retrieved_at, "adjusted": False, "extra": {"note": "unadjusted close"}}
