# DATA_SOURCES

Verified 2026-12-07; ingest re-verified 2026-12-08 from a clean checkout. Everything below is real external data, labelled `historical` in the app. The app ships no synthetic data; the only synthetic data in the repo is the frontend's test fixture (`frontend/src/__fixtures__`, loaded only with `VITE_USE_FIXTURES=1`, bannered and labelled `synthetic`) and the arrays inside unit tests.

| Dataset | Source | URL pattern | Retrieved | Licence / terms | Stored as |
|---|---|---|---|---|---|
| Daily OHLCV, adjusted close, dividends, splits for 20 US large caps + SPY, 2010-01-04 to 2026-12-07 (4,258 bars each; Meta has 3,659, from its listing on 2012-05-18) | Yahoo Finance chart endpoint (unofficial, undocumented) | `https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?period1&period2&interval=1d&events=div,split` | 2026-12-07/08 UTC | No API licence. Yahoo's terms restrict use; treat as personal research only, do not redistribute | SQLite `prices` |
| Company financial facts (revenue, net income, diluted EPS, total assets, equity, shares outstanding) for 20 companies, with fiscal period, form, `filed` date and accession number | SEC EDGAR XBRL company facts | `https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json` | 2026-12-08 UTC | US government public data | SQLite `fundamentals` (parsed facts only; raw payloads are not kept) |
| Ticker to CIK verification | SEC EDGAR submissions | `https://data.sec.gov/submissions/CIK{cik}.json` | 2026-12-08 UTC | US government public data | `tickers.cik` |
| Macro: DGS10, DGS2, DGS3MO, T10Y2Y, FEDFUNDS, CPIAUCSL, UNRATE, VIXCLS | FRED graph CSV | `https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}` | 2026-12-08 UTC | FRED terms of use; VIXCLS is Cboe data redistributed by FRED | SQLite `macro` |

## Provenance and quality

- Every ingest step is logged with source URL, retrieval time, row count and a SHA-256 of the payload.
- The data-quality report (`GET /api/ingest/status` → `quality`) checks each ticker against the SPY calendar: on 2026-12-08 UTC it showed 0 missing bars, 0 duplicate dates, 0 non-positive prices for the tickers inspected (SPY and AAPL were read directly; the rest are in the report).
- Ingestion is incremental: a refresh fetches only dates after the last stored bar.
- Each backtest result stores a hash of the price data it used.

## Known data issues

- **V (Visa):** no usable diluted-EPS facts were found under the tags the parser reads, so V is skipped for value signals. The backtest says so in `warnings`.
- **Survivorship bias:** the universe is 20 companies that are large today. See `LIMITATIONS.md`.
- **Yahoo adjusted close** is restated whenever a dividend or split occurs, so re-ingesting later can change old adjusted values slightly; the stored `data_hash` shows when that happened.
- **Monthly macro series** (CPI, unemployment, fed funds) are stored by observation month, not publication date, and are not used by any strategy for that reason.
