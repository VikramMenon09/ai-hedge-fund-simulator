# PRD: AI Hedge Fund Simulator

Written 2026-12-07 from the project name; no further written brief was available.

## Problem

People who want to learn how systematic strategies behave either read about them or trust a backtest they cannot inspect. This tool lets one person run rule-based and model-driven strategies over real historical data, see what each would have done and what it cost, and read why each trade happened, with the source of every number.

It is a simulation for learning. It is not investment advice and never places a real trade. The UI says so on every results page.

## User

One person on their own machine. No accounts.

## What it does

1. **Data.** Pulls real daily prices, dividends and splits (Yahoo, unofficial), fundamentals from SEC filings (EDGAR XBRL), and macro series (FRED). Shows where each dataset came from, when, and its label.
2. **Backtests.** Runs a strategy over a chosen universe and period with transaction costs and slippage, next-day execution, and a benchmark. Reports total return, CAGR, volatility, Sharpe, Sortino, max drawdown, turnover, alpha, beta, costs paid.
3. **Strategies.** Nine: buy and hold, equal weight, SMA crossover, 12-1 momentum, mean reversion, low volatility, value by earnings yield (filings), macro regime (yield curve), and a walk-forward ridge model.
4. **Analyst.** For any rebalance date, explains each buy, sell and hold from the computed signals, with links to the filing or series behind them. Optional LLM narration of those same facts when a key is configured; off and labelled otherwise.
5. **Portfolio view.** Final positions, weights over time, trade log.
6. **History.** Saved runs, search, compare two runs, delete, export CSV and JSON.
7. **Settings.** Default capital, costs, rebalance schedule, benchmark, SEC user agent, key status.

## Not in scope

Live or paper trading through a broker, shorting, leverage, intraday data, options, multi-user accounts, hosted deployment (needs the user's authorization).

## Acceptance

- `./run.sh` starts the app from a clean checkout with no API keys.
- A backtest on real data completes and shows in the UI.
- Engine tests pass, including a look-ahead test and a known-answer test.
- Every dataset and result carries a data label and a source.
- Keyed features are visibly off, not broken, when keys are missing.

## Plan

