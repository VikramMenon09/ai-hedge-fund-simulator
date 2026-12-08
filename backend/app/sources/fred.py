"""FRED keyless CSV. Must NOT send a custom User-Agent (it timed out): httpx default agent only."""
from __future__ import annotations

from datetime import date

from .. import config
from .http import SourceError, check_fred_id, fetch

BASE = "https://fred.stlouisfed.org/graph/fredgraph.csv"
NAME = "FRED (St. Louis Fed) fredgraph.csv"


def series_page(series: str) -> str:
    return f"https://fred.stlouisfed.org/series/{series}"


def fetch_series(series: str, since: date | None = None) -> dict:
    check_fred_id(series)  # query parameter (encoded by httpx); validated anyway
    cosd = since.isoformat() if since else config.FRED_START
    f = fetch(BASE, params={"id": series, "cosd": cosd}, headers=None, timeout=30.0)
    lines = f.response.text.strip().splitlines()
    if len(lines) < 2 or "," not in lines[0]:
        raise SourceError(f"FRED {series}: unexpected CSV header {lines[:1]}")
    rows = []
    for ln in lines[1:]:
        d, _, v = ln.partition(",")
        v = v.strip()
        if not d or v in ("", "."):
            continue
        try:
            rows.append((d.strip(), float(v)))
        except ValueError:
            continue
    return {"rows": rows, "url": f.url, "sha256": f.sha256, "retrieved_at": f.retrieved_at}
