# ARCHITECTURE

Project 01, AI Hedge Fund Simulator. Written 2026-12-07 before the build; sections marked "as built" are updated after it.

## Decision record (ADR-01-001): stack

| Layer | Chosen | Considered | Why |
|---|---|---|---|
| Backend language | Python 3.15 (the machine's interpreter) | Node/TypeScript, Rust | Numeric work with numpy; binary wheels for numpy 2.5, FastAPI 0.165, pydantic 2.14 were installed and imported on this machine on 2026-12-07 |
| API framework | FastAPI + uvicorn | Flask, Django | Typed request validation through pydantic, automatic OpenAPI at `/docs`, small footprint |
| Numerics | numpy only | pandas, polars, vectorbt, backtrader, zipline-reloaded | The engine is written by hand so that execution timing is explicit and testable for look-ahead. pandas would add about 60 MB against a 400 MB project budget and is not needed for date-aligned arrays. The backtesting libraries hide the timing rules this project has to prove |
| Storage | SQLite (stdlib `sqlite3`, WAL mode) | Postgres, DuckDB, Parquet files | One user, one machine, no Docker on this machine; a single file is easy to back up (`cp`) and needs no service |
| HTTP client | httpx | requests, yfinance | Timeouts and retries under our control. yfinance wraps the same Yahoo endpoint and pulls in pandas |
| Frontend | Vite + React + TypeScript | Next.js, SvelteKit, server-rendered templates | A single-page tool with no SEO or server rendering need; Vite keeps `node_modules` small |
| Charts | uPlot | Recharts, Plotly, lightweight-charts | About 50 KB, fast with 4,000-point daily series, and plain enough to style as a terminal-like tool |
| Model-driven strategy | Walk-forward ridge regression in numpy | scikit-learn, gradient boosting, an LLM | A real fitted model with out-of-sample scoring and no heavy dependency. An LLM is never used to produce numbers |
| Analyst layer | Deterministic explainer built from the computed signals, with optional LLM narration when `ANTHROPIC_API_KEY` is set | LLM-only | The app must run with no keys, and every number must trace to computation |

## Data sources (verified 2026-12-07)

| Need | Primary (keyless) | Notes |
|---|---|---|
| Daily prices, dividends, splits | Yahoo Finance chart endpoint `query1.finance.yahoo.com/v8/finance/chart/{ticker}` | Unofficial and undocumented. Returned 4,252 daily AAPL bars from 2010-01-04 with adjusted close. Labelled `historical · unofficial source` in the UI. May break without notice |
| Fundamentals | SEC EDGAR `data.sec.gov/api/xbrl/companyfacts/CIK##########.json` | Official, keyless, 10 requests per second limit. Needs a descriptive User-Agent |
| Company and filing index | SEC EDGAR `data.sec.gov/submissions/CIK##########.json` | Used to verify the ticker to CIK map |
| Macro series | FRED `fred.stlouisfed.org/graph/fredgraph.csv?id={series}` | Keyless CSV. A custom User-Agent string timed out twice; the default client agent returned 200, so the FRED client sends no custom agent |
| Keyed, not active | Alpha Vantage, Financial Modeling Prep, Polygon/Massive, FRED API | Status `authentication_required`. An Alpha Vantage price adapter is written but only exercised against the public `demo` key (IBM only) |
| Rejected | Stooq CSV (JavaScript bot check), Nasdaq Data Link (bot wall), `sec.gov/files/company_tickers.json` (403) | Not worked around |

## Layout

```
01-hedge-fund/
  run.sh                 one command: env, deps, DB init, config check, start both servers
  .env.example
  backend/
    app/
      main.py            FastAPI app, CORS for http://localhost:5101, routes
      config.py          settings from .env, universe, ports
      db.py              SQLite schema + migrations (schema_version table)
      sources/           yahoo.py, edgar.py, fred.py, alphavantage.py (each: fetch + parse + provenance)
      ingest.py          ingestion jobs, incremental updates, validation, data-quality report
      engine/
        backtest.py      the simulator loop
        metrics.py       CAGR, vol, Sharpe, Sortino, max drawdown, turnover, alpha/beta vs benchmark
        strategies.py    strategy registry
        model.py         walk-forward ridge
      analyst.py         explanations with sources
    tests/
    requirements.txt, requirements.lock
  frontend/              Vite React app on port 5101
```

## Engine rules (the part tests must prove)

1. **Calendar.** The trading calendar is the benchmark's (SPY) dates. A ticker with no bar on a date keeps its last price for valuation and cannot be traded that day.
2. **Prices.** All returns use split- and dividend-adjusted prices. `adj_factor = adjclose / close`; adjusted open = `open * adj_factor`.
3. **No look-ahead.** A strategy called for decision date `t` receives arrays sliced to index `<= t` only. The engine passes copies of the slice, never the full array. Target weights decided at the close of `t` are executed at the adjusted **open of `t+1`**.
4. **Fundamentals are point-in-time.** A fact is usable on date `t` only if its EDGAR `filed` date is `< t`. Fiscal period end dates are never used for availability.
5. **Macro is lagged.** A FRED observation dated `d` is usable from the next trading day after `d`.
6. **Costs.** Each trade pays `cost_bps` commission plus `slippage_bps` on traded notional, deducted from cash. Defaults 5 and 5.
7. **Long-only, fully collateralised.** Weights are clipped to `[0, 1]` and scaled so they sum to at most 1; the remainder is cash earning 0.
8. **Rebalance schedule.** `daily`, `weekly` (last trading day of the week), or `monthly` (last trading day of the month). Between rebalances positions drift.
9. **Benchmark.** Buy and hold of the benchmark ticker from the same start date with the same starting capital and one entry trade's costs.
10. **Metrics.** Daily returns from the equity curve. Sharpe = mean(excess daily return) / std(daily return, ddof=1) × √252, with the risk-free rate from FRED `DGS3MO` (annual percent / 252 per day, lagged per rule 5); if the series is missing, rate 0 and the result says so. Max drawdown = min over time of `equity / running_max − 1`. Turnover = sum of |traded notional| / average equity / years (one-way, annualised). CAGR uses actual calendar days / 365.25.
11. **Determinism.** Same inputs and same stored data give the same result; the result stores a hash of the price data used.

## Strategies

| id | Kind | Rule |
|---|---|---|
| `buy_hold` | rule | Equal weight at start, never rebalanced |
| `equal_weight` | rule | Equal weight, rebalanced on schedule |
| `sma_cross` | rule | Hold a ticker when its `fast`-day SMA is above its `slow`-day SMA; equal weight among held |
| `momentum` | rule | 12-1 momentum: rank by return from `t-252` to `t-21`, hold the top `n` |
| `mean_reversion` | rule | Hold tickers whose `window`-day z-score of price is below `-entry`; exit above 0 |
| `low_vol` | rule | Inverse-volatility weights over `window` days |
| `value_ey` | rule + filings | Rank by earnings yield = trailing-twelve-month EPS (EDGAR, point-in-time) / price; hold the top `n` |
| `macro_regime` | rule + macro | Risk-on (equal weight) when FRED `T10Y2Y` > 0, else cash |
| `ridge_ml` | model | Monthly walk-forward ridge on cross-sectional features (momentum 12-1, 1-month reversal, 63-day volatility, earnings yield), trained only on months whose forward return is fully known before `t`; hold the top `n` by predicted return. Reports out-of-sample information coefficient per month |

## API contract (backend on 8101, all JSON unless stated)

Every data-bearing response includes `label` (one of `live`, `historical`, `cached`, `delayed`, `synthetic`, `estimated`, `unavailable`) and `source` (`{name, url, retrieved_at}`) at the level it applies to. Errors are `{"detail": "..."}` with 4xx/5xx.

| Method and path | Body / query | Returns |
|---|---|---|
| `GET /api/health` | | `{status:"ok", version, db:"ok", data:{tickers_with_prices, last_price_date, fundamentals_tickers, macro_series}, keys:{alphavantage:false, anthropic:false, ...}}` |
| `GET /api/universe` | | `[{ticker, name, cik, sector, is_benchmark, first_date, last_date, bars, label, source}]` |
| `POST /api/universe` | `{ticker}` | Adds a ticker (validated against Yahoo, CIK looked up via EDGAR if possible) and ingests it. 422 if the ticker has no data |
| `POST /api/ingest` | `{tickers?: string[], what?: ["prices","fundamentals","macro"]}` | `{job_id}`; runs in a background thread |
| `GET /api/ingest/status` | | `{running, job_id, started_at, finished_at, steps:[{source, target, status:"ok"|"error"|"pending", rows, message}], quality:{...}}` |
| `GET /api/prices/{ticker}` | `start`, `end` | `{ticker, label, source, rows:[{date, open, high, low, close, adj_close, volume}]}` |
| `GET /api/fundamentals/{ticker}` | | `{ticker, cik, label, source, facts:[{metric, period_end, fiscal_year, fiscal_period, form, filed, value, unit, accession, url}]}` where metric ∈ `revenue, net_income, eps_diluted, total_assets, total_equity, shares_outstanding` |
| `GET /api/macro` | | `[{id, title, units, first_date, last_date, last_value, label, source}]` |
| `GET /api/macro/{id}` | `start`, `end` | `{id, title, label, source, rows:[{date, value}]}` |
| `GET /api/strategies` | | `[{id, name, kind:"rule"|"model", description, uses:["prices","fundamentals","macro"], params:[{name, type:"int"|"float", default, min, max, help}]}]` |
| `POST /api/backtests` | `{name?, strategy, params, tickers, start, end, initial_capital, cost_bps, slippage_bps, rebalance, benchmark}` | The full result below, synchronously, and saves it |
| `GET /api/backtests` | `q` (search name/strategy) | `[{id, name, strategy, created_at, start, end, metrics:{cagr, sharpe, max_drawdown, total_return}, benchmark_metrics:{...}}]` |
| `GET /api/backtests/{id}` | | Full result |
| `DELETE /api/backtests/{id}` | | `{deleted:true}` |
| `GET /api/backtests/{id}/export` | `kind=equity|trades|json` | CSV (`text/csv`) or JSON download |
| `GET /api/backtests/{id}/explain` | `date?` (a rebalance date; default the last) | `{date, executed_on, strategy, summary, decisions:[{ticker, action:"buy"|"sell"|"hold"|"skip", weight_before, weight_after, reason, signals:{name:value}, sources:[{name, url, detail}]}], narration:{text, model, label}|null, disclaimer}` |
| `GET /api/settings` | | `{initial_capital, cost_bps, slippage_bps, rebalance, benchmark, sec_user_agent, keys:{alphavantage:bool, anthropic:bool, fred:bool}}` (never key values) |
| `PUT /api/settings` | same fields except `keys` | Saved settings |
| `GET /api/sources` | | `[{name, kind, status, label, last_success, last_error, url, note}]` |

Full backtest result:

```
{id, name, created_at, config:{...request...}, data_hash, label:"historical", sources:[...],
 dates:[...], equity:[...], benchmark_equity:[...], cash:[...], drawdown:[...],
 metrics:{total_return, cagr, volatility, sharpe, sortino, max_drawdown, max_drawdown_date, turnover, trades, total_costs, alpha, beta, final_equity, risk_free_note},
 benchmark_metrics:{total_return, cagr, volatility, sharpe, max_drawdown},
 weights:[{date, weights:{ticker:w}}]        (at each rebalance),
 trades:[{date, ticker, side, shares, price, notional, cost}],
 positions:[{ticker, shares, price, value, weight}]   (at the end),
 model:{ic_by_month:[{date, ic}], mean_ic, n_train_months}|null,
 warnings:[...], disclaimer}
```

Validation: `start < end`; at least 1 and at most 50 tickers, all in the universe with price data; `initial_capital` 1,000 to 1e10; `cost_bps`, `slippage_bps` 0 to 200; strategy params within their declared min/max; fewer than 30 trading days in range is a 422.

## Not built

Authentication (single local user; the server binds to 127.0.0.1), shorting, leverage, intraday data, options, live trading of any kind.
