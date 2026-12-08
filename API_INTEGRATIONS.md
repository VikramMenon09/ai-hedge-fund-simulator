# API_INTEGRATIONS

Statuses below are from real calls on 2026-12-07.

| Provider | Role | Status | Evidence |
|---|---|---|---|
| Yahoo Finance chart endpoint | Primary prices | Integrated: 21 tickers ingested (4,258 bars each; Meta 3,659) and used in backtests | `GET /api/universe` shows the coverage |
| SEC EDGAR company facts | Primary fundamentals | Integrated: 20 tickers; AAPL has 586 facts with filing links | `GET /api/fundamentals/AAPL` |
| SEC EDGAR submissions | CIK verification | Integrated | `/api/sources` reports ok |
| FRED graph CSV | Primary macro | Integrated: 8 series to 2026-12-04/07 | `GET /api/macro` |
| Alpha Vantage | Price fallback | Authentication required. Adapter written (`backend/app/sources/alphavantage.py`), **untested with a real key**; only the public `demo` key (IBM) was called | Probed 2026-12-07 |
| Anthropic Messages API | Optional narration | Authentication required. Code path written, **never executed** | `/api/sources` |
| FRED API, Financial Modeling Prep, Polygon/Massive | Not used | Authentication required (400/401 without a key) | Probed 2026-12-07 |
| Stooq, Nasdaq Data Link, `sec.gov/files/company_tickers.json` | Rejected / unavailable | Bot check or 403; not worked around | Probed 2026-12-07 |

## Client behaviour

- Timeouts of 30 s, three tries with backoff, per-step error capture so one failing ticker does not stop a job.
- EDGAR requests stay under 5 per second (the SEC limit is 10) and send a descriptive User-Agent, configurable as `SEC_USER_AGENT`.
- FRED is called with the default HTTP client User-Agent, because a custom User-Agent string timed out twice in testing.
- Nothing is fetched at backtest time: backtests read only the local database, so results do not depend on network state.

## Why these

Yahoo is the only keyless source that returned long adjusted history for individual US equities in testing. It is unofficial, which is why the price layer is an adapter with a keyed fallback and why every price label says "unofficial source". EDGAR and FRED are official primary sources and need no key through the endpoints used.
