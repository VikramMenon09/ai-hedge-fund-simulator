# AI Hedge Fund Simulator

Run rule-based and model-driven strategies over real historical market data, see what each would have done after costs, and read why each trade happened, with the source of every number.

**This is a simulation for learning. It is not investment advice and it never places a real trade.**

## Run it

```bash
./run.sh
```

That creates the Python environment, installs dependencies, creates the database, and starts the backend on http://127.0.0.1:8101 and the UI on http://localhost:5101. On first start it downloads about 17 years of daily prices for 21 tickers, SEC fundamentals for 20 companies and 8 FRED series in the background; the UI shows progress. No API keys are needed.

- `./run.sh --backend-only` starts only the API (docs at http://127.0.0.1:8101/docs).
- `./run.sh --check` prints the health of a running backend.

Requires Python 3.13+ and Node 20+ (built and tested on Python 3.15, Node 24, macOS).

## What is inside

- **Data:** Yahoo Finance daily bars (unofficial endpoint), SEC EDGAR XBRL company facts, FRED macro series. See `DATA_SOURCES.md`.
- **Engine:** hand-written backtester in numpy. Decisions at the close, execution at the next open, commission and slippage, point-in-time fundamentals, lagged macro, benchmark comparison. Rules in `ARCHITECTURE.md`.
- **Strategies:** buy and hold, equal weight, SMA crossover, 12-1 momentum, mean reversion, low volatility, value by earnings yield, macro regime, walk-forward ridge model.
- **Analyst:** per-trade explanations generated from the computed signals, with links to the filing or series behind them.

## Optional keys

Copy is automatic (`.env` from `.env.example`). Everything is optional:

| Variable | Enables | Where to get it |
|---|---|---|
| `SEC_USER_AGENT` | A proper contact string for SEC requests | Your own name and email |
| `ALPHAVANTAGE_API_KEY` | Price fallback if Yahoo fails (25 requests a day free) | alphavantage.co/support |
| `ANTHROPIC_API_KEY` | LLM narration of explanations, labelled `estimated` | console.anthropic.com |

## Tests

```bash
cd backend && .venv/bin/python -m pytest -q            # unit and API tests, no network
cd backend && .venv/bin/python -m pytest -q -m integration   # four real calls to Yahoo, EDGAR, FRED
```

## Docs

`PRD.md`, `ARCHITECTURE.md`, `DATA_SOURCES.md`, `API_INTEGRATIONS.md`, `MODEL_EVALUATION.md`, `LIMITATIONS.md`, `SECURITY.md`, `TEST_REPORT.md`, `DEPLOYMENT.md`.
