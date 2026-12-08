"""SEC EDGAR: submissions (ticker/CIK verification, latest filing) and XBRL company facts."""
from __future__ import annotations

import threading
import time

from .http import SourceError, check_cik, fetch

MAX_BYTES = 64_000_000  # companyfacts for a large filer is several MB (AAPL ~4 MB); stream and abort past 64 MB
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
NAME = "SEC EDGAR XBRL company facts"
MIN_INTERVAL = 0.25  # <= 4 requests per second, under the 5/s self-imposed cap

_lock = threading.Lock()
_last = [0.0]

CONCEPTS = {
    "revenue": [("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"), ("us-gaap", "Revenues"),
                ("us-gaap", "SalesRevenueNet")],
    "net_income": [("us-gaap", "NetIncomeLoss")],
    "eps_diluted": [("us-gaap", "EarningsPerShareDiluted")],
    "total_assets": [("us-gaap", "Assets")],
    "total_equity": [("us-gaap", "StockholdersEquity")],
    "shares_outstanding": [("dei", "EntityCommonStockSharesOutstanding")],
}
FORMS = ("10-K", "10-Q")


def filing_url(cik: int, accn: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accn.replace('-', '')}/"


def _throttled_fetch(url: str, ua: str):
    with _lock:
        wait = MIN_INTERVAL - (time.monotonic() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.monotonic()
    return fetch(url, headers={"User-Agent": ua, "Accept-Encoding": "gzip"}, timeout=60.0, max_bytes=MAX_BYTES)


def fetch_submissions(cik: int, ua: str) -> dict:
    cik = check_cik(cik)  # digits only; formatted zero-padded to 10 digits below
    f = _throttled_fetch(SUBMISSIONS.format(cik=cik), ua)
    j = f.response.json()
    recent = (j.get("filings") or {}).get("recent") or {}
    latest = None
    for form, filed in zip(recent.get("form", []), recent.get("filingDate", [])):
        if form in FORMS and (latest is None or filed > latest):
            latest = filed
    return {"tickers": [t.upper() for t in j.get("tickers", [])], "name": j.get("name"),
            "latest_filed": latest, "url": f.url, "sha256": f.sha256, "retrieved_at": f.retrieved_at}


def parse_companyfacts(j: dict) -> list[dict]:
    """Return one row per (metric, period_start, period_end): earliest `filed` wins (point-in-time)."""
    out: list[dict] = []
    facts = j.get("facts") or {}
    for metric, concepts in CONCEPTS.items():
        covered: set[tuple] = set()
        for taxonomy, concept in concepts:
            node = (facts.get(taxonomy) or {}).get(concept)
            if not node:
                continue
            units = node.get("units") or {}
            unit = next((u for u in ("USD", "USD/shares", "shares") if u in units), None)
            if unit is None:
                continue
            best: dict[tuple, dict] = {}
            for x in units[unit]:
                if x.get("form") not in FORMS or x.get("val") is None or not x.get("filed") or not x.get("end"):
                    continue
                key = (x.get("start") or "", x["end"])
                if key in covered:
                    continue
                cur = best.get(key)
                if cur is None or x["filed"] < cur["filed"]:
                    best[key] = {"metric": metric, "start": key[0], "end": key[1], "fy": x.get("fy"),
                                 "fp": x.get("fp"), "form": x["form"], "filed": x["filed"],
                                 "val": float(x["val"]), "unit": unit, "accn": x.get("accn", "")}
            covered.update(best)
            out.extend(best.values())
    return out


def fetch_facts(cik: int, ua: str) -> dict:
    cik = check_cik(cik)
    f = _throttled_fetch(FACTS.format(cik=cik), ua)
    rows = parse_companyfacts(f.response.json())
    if not rows:
        raise SourceError(f"EDGAR company facts for CIK {cik} had no usable 10-K/10-Q facts")
    return {"facts": rows, "url": f.url, "sha256": f.sha256, "retrieved_at": f.retrieved_at}
