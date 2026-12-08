# SECURITY

## Posture

A local, single-user tool. No accounts, no authentication, no remote access.

- The backend binds to `127.0.0.1:8101`; the UI dev server to `127.0.0.1:5101`. Neither is reachable from the network.
- CORS allows only `http://localhost:5101` and `http://127.0.0.1:5101`.
- Secrets live in `.env`, which is git-ignored; `.env.example` holds no values. `GET /api/settings` and `/api/health` report keys as true/false only and never return a value. The UI cannot set keys.
- All request bodies are validated by pydantic models with range limits (capital, costs, ticker count, strategy parameter bounds).
- SQL uses parameterised queries. The reviewer found no injection path at its reporting threshold.
- `POST /api/backtests` is limited to 30 per minute in memory.
- Outbound requests go only to Yahoo, SEC and FRED hosts, plus Alpha Vantage and Anthropic when their keys are set. Tickers are validated before being placed in a URL, redirects are followed only to the same host over https, and keys are redacted from logged URLs (covered by `backend/tests/test_hardening.py`).
- The API rejects requests whose `Host` header is not a local one and write requests without a JSON content type, which blocks DNS-rebinding and simple cross-site form posts.
- Limits: 30 backtests per 60 seconds, a cap on decision cells per backtest, and at most 50 tickers per ingest.
- No user data is collected or sent anywhere.

## Not done

- No dependency vulnerability scan has been run (`pip-audit` / `npm audit`); `npm install` reported 0 vulnerabilities on 2026-12-07.
- No secret scan beyond confirming `.env` contains no keys and is ignored.
- No response size cap on the Yahoo and FRED adapters, and no dedicated security audit of `backend/app/sources/http.py` (see `LIMITATIONS.md`).
- If this were ever exposed beyond localhost it would need authentication, HTTPS and a persistent rate limiter first.

## Backup and recovery

All state is one file: `backend/data/hedgefund.sqlite`. Back up with `cp` while the server is stopped (or `sqlite3 hedgefund.sqlite ".backup copy.sqlite"` while it runs). To recover from a damaged database, delete the file and start the app: market data is re-downloaded; saved backtests are lost.
