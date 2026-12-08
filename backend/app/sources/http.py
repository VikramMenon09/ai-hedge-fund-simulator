"""Shared HTTP fetch with retries (3 tries, backoff) and provenance, plus the shared validators for anything that ends up
in an outbound URL (ticker symbols, FRED series ids, EDGAR CIKs)."""
from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx

log = logging.getLogger(__name__)

MAX_REDIRECTS = 3


class SourceError(Exception):
    pass


class NotFound(SourceError):
    pass


class InvalidInput(ValueError):
    """A ticker / series id / CIK that must never be sent to an external host."""


class _Retry(Exception):
    pass


# ------------------------------------------------------------------ validators (one place: the API and every source use them)

# ASCII only. Optional leading '^' (Yahoo index symbols such as ^GSPC), then a letter or digit, so '.', '..', '-X' fail.
TICKER_RE = re.compile(r"\^?[A-Z0-9][A-Z0-9.\-^=]*")
TICKER_MAX = 12
FRED_ID_RE = re.compile(r"[A-Z0-9][A-Z0-9_]{0,39}")


def normalize_ticker(t) -> str:
    """Strip, upper-case and validate a ticker symbol; raises InvalidInput. ASCII is checked BEFORE upper-casing
    (str.upper maps some non-ASCII letters to ASCII, e.g. 'ß' -> 'SS'). fullmatch, not `$` (which accepts a trailing newline)."""
    if not isinstance(t, str):
        raise InvalidInput("ticker must be a string")
    s = t.strip()
    if not s.isascii():
        raise InvalidInput(f"invalid ticker symbol {t!r}: ASCII letters, digits and . - ^ = only")
    s = s.upper()
    if not (1 <= len(s) <= TICKER_MAX) or not TICKER_RE.fullmatch(s):
        raise InvalidInput(f"invalid ticker symbol {t!r}: 1-{TICKER_MAX} ASCII letters, digits and . - ^ =, "
                           "starting with a letter or digit (optionally after ^)")
    return s


def check_fred_id(sid) -> str:
    if not isinstance(sid, str) or not sid.isascii() or not FRED_ID_RE.fullmatch(sid):
        raise InvalidInput(f"invalid FRED series id {sid!r}")
    return sid


def check_cik(cik) -> int:
    """EDGAR CIK: a positive integer of at most 10 digits (the caller formats it zero-padded)."""
    if isinstance(cik, bool):
        raise InvalidInput(f"invalid CIK {cik!r}")
    if isinstance(cik, str):
        if not (cik.isascii() and cik.isdigit()):
            raise InvalidInput(f"invalid CIK {cik!r}: digits only")
        cik = int(cik)
    if not isinstance(cik, int) or not (0 < cik < 10 ** 10):
        raise InvalidInput(f"invalid CIK {cik!r}")
    return cik


# ------------------------------------------------------------------ fetch

@dataclass
class Fetched:
    response: httpx.Response
    url: str
    sha256: str
    retrieved_at: str

    @property
    def content(self) -> bytes:
        return self.response.content


def _get(url, params, headers, timeout, max_bytes, deadline):
    """One GET, redirects NOT followed. With max_bytes the body is streamed and the download is aborted past the limit
    (counted on decoded bytes, so a compressed bomb is bounded too) or past the overall deadline."""
    if max_bytes is None:
        return httpx.get(url, params=params, headers=headers, timeout=timeout, follow_redirects=False)
    with httpx.stream("GET", url, params=params, headers=headers, timeout=timeout, follow_redirects=False) as r:
        if r.is_redirect or r.status_code >= 400:
            r.read()
            return r
        cl = r.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > max_bytes:
            raise SourceError(f"response from {r.request.url.host} too large ({int(cl)} bytes > {max_bytes})")
        buf = bytearray()
        for chunk in r.iter_bytes():
            buf += chunk
            if len(buf) > max_bytes:
                raise SourceError(f"response from {r.request.url.host} exceeded {max_bytes} bytes; aborted")
            if time.monotonic() > deadline:
                raise _Retry(f"download from {r.request.url.host} exceeded the overall time limit")
        keep = {k: v for k, v in r.headers.items() if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")}
        return httpx.Response(r.status_code, headers=keep, content=bytes(buf), request=r.request)


def _follow(url, params, headers, timeout, max_bytes):
    """GET; a redirect is followed only to the SAME host over https, never to another host."""
    host = httpx.URL(url).host
    deadline = time.monotonic() + 2 * timeout
    r = _get(url, params, headers, timeout, max_bytes, deadline)
    for _ in range(MAX_REDIRECTS):
        if not (300 <= r.status_code < 400 and "location" in r.headers):
            return r
        base = r.request.url if r.request is not None else httpx.URL(url)
        nxt = base.join(r.headers["location"])
        if nxt.host != host or nxt.scheme != "https":
            raise SourceError(f"refused redirect from {host} to {nxt.scheme}://{nxt.host} (only same-host https redirects are followed)")
        r = _get(str(nxt), None, headers, timeout, max_bytes, deadline)  # the query string is already in Location
    if 300 <= r.status_code < 400:
        raise SourceError(f"too many redirects from {host}")
    return r


def _err(e) -> str:
    return f"{type(e).__name__}: {e}" if isinstance(e, httpx.TransportError) else str(e)


def fetch(url: str, *, params=None, headers=None, tries: int = 3, timeout: float = 30.0, backoff: float = 1.5,
          max_bytes: int | None = None) -> Fetched:
    """`url` is a code-defined base URL; user-derived parts go in `params` (encoded by httpx) or are percent-encoded by
    the caller. Messages and logs use `url` only, never the query string (which may carry an API key)."""
    last: Exception | None = None
    for attempt in range(1, tries + 1):
        try:
            r = _follow(url, params, headers, timeout, max_bytes)
            if r.status_code == 404:
                raise NotFound(f"HTTP 404 for {url}")
            if r.status_code == 429 or r.status_code >= 500:
                raise _Retry(f"HTTP {r.status_code}")
            if r.status_code >= 300:
                raise SourceError(f"HTTP {r.status_code} for {url}")
            return Fetched(r, str(r.request.url), hashlib.sha256(r.content).hexdigest(),
                           datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        except (httpx.TransportError, _Retry) as e:
            last = e
            log.warning("fetch %s attempt %d/%d failed: %s", url, attempt, tries, _err(e))
            if attempt < tries:
                time.sleep(backoff ** attempt)
    raise SourceError(f"{url} failed after {tries} tries: {_err(last)}")
