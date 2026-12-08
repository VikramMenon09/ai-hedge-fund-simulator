# TEST_REPORT

Everything here was run on 2026-12-08 on macOS, Python 3.15, Node 24, against commit `948ce8f`, unless a line says otherwise.

## Automated tests

| Suite | Command (from the project folder) | Result |
|---|---|---|
| Offline (unit and API, no network) | `backend/.venv/bin/python -m pytest backend/tests -q` | `438 passed, 4 deselected, 1 warning in 4.83s` |
| Integration (real calls to Yahoo, SEC EDGAR, FRED) | `backend/.venv/bin/python -m pytest backend/tests -m integration -q` | `4 passed, 438 deselected in 1.99s` |
| Frontend build (type check and bundle) | `npm run build` in `frontend/` | clean (run again by `./run.sh` in the clean-checkout test) |

What the offline suite covers, by file in `backend/tests/`: engine known-answer cases, no look-ahead, point-in-time fundamentals, macro lag, costs and constraints, metrics, determinism, strategies, the ridge model, parsers, schedule / missing data / benchmark, database isolation, the API, the hardening changes, and the engine fixes.

There are no frontend unit tests and no automated browser tests.

## Real-data checks over the API

Run with `curl` against `127.0.0.1:8101` after the fixes; raw results in `real-data-check-after-fixes.json`.

- SPY buy and hold, 2015-01-01 to 2024-12-31: total return 2.4133, CAGR 13.07%, Sharpe 0.683, max drawdown −33.72%. The strategy curve equals the benchmark curve.
- All nine strategies returned HTTP 200 over the same window, and a second run of each gave identical metrics and `data_hash`.
- Bad dates, an unknown ticker, a cost out of range and an unknown strategy each returned 422.

## Browser checks

A Chromium browser was used for testing only.

- Main checkout: momentum run `c6edabbed111` rendered at desktop width and at 375 px; History page rendered; no horizontal overflow at 375 px; no console errors. Screenshots `final-desktop-run-detail.jpg`, `final-desktop-history.jpg`, `final-mobile-run-detail.jpg`, `final-mobile-new-backtest.jpg`.
- Earlier passes with real data and with fixtures: the `real-*.jpg` and `fe-*.jpg` screenshots.

## Clean-checkout test

A fresh `git clone` of `948ce8f` into a temporary folder, with no API key variables set, then `./run.sh`:

- It created the virtualenv, ran `npm install` (75 packages), and had both servers up in about 12 seconds.
- First-run ingest finished 49 of 49 steps in about 40 seconds: Yahoo 21, SEC EDGAR 20, FRED 8.
- `/api/health`: ok, 21 price tickers (last price 2026-12-07), 20 fundamentals tickers, 8 macro series, all optional keys false.
- In the browser at `http://localhost:5101/backtest`, "Run backtest" with the defaults led to `/runs/ce5b99965e40`: buy and hold of 20 tickers, 2012-05-18 to 2026-12-07, monthly, $100,000, 5+5 bps, benchmark SPY. Total return +3,272.08% (benchmark +611.07%), CAGR +27.34%, Sharpe +0.95, max drawdown −45.25%, 20 trades, costs $100. Equity, drawdown and weights charts and the positions table rendered; the HISTORICAL and UNOFFICIAL SOURCE badges and the simulation disclaimer were shown; no console errors. Screenshot `clean-checkout-run-detail.jpg`.
- Stopping the task (SIGTERM) shut both servers down and freed ports 8101 and 5101.

The size of that return is survivorship bias in the default universe, not a result to trust. See `LIMITATIONS.md`.

## Code review

A review read the diff of `backend/app`, `frontend/src` and `run.sh`: "nothing qualifies at confidence >= 80". It did not review `backend/tests/test_engine_fixes.py` or `conftest.py`. Its lower-confidence notes are recorded in `LIMITATIONS.md` under Engineering.

## Not tested

- Ctrl-C in a real terminal (only SIGTERM was exercised).
- The Alpha Vantage price fallback with a real key.
- LLM narration with a real Anthropic key. It has never run.
- The Dockerfile. It has never been built.
- Clicking the CSV / JSON export downloads in the browser (the export endpoints were called with `curl`).
- The light theme beyond one page (`real-run-top-light-desktop.jpg`).
- Any browser other than the one Chromium browser used; any OS other than macOS.
- Dependency vulnerability scans (`pip-audit`, `npm audit`), load, and long-running stability.
- No CI has run; the repository has not been pushed.
