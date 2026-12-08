# RESEARCH

## Question

What is the least a backtester must get right for its numbers to mean anything, and which free data can it stand on?

## Method

1. Called every candidate data source for real on 2026-12-07 and read the official limits pages for SEC and Alpha Vantage and the FRED API terms (16 fetches across 9 sites; 3 blocked). Results: `API_INTEGRATIONS.md`.
2. Compared stacks and backtesting libraries on fit and footprint (`ARCHITECTURE.md`, ADR-01-001).
3. Wrote the engine rules down before any code so they could be tested (`ARCHITECTURE.md`, "Engine rules").

## What the design rests on

These are standard practice in quantitative research; they were applied from general knowledge and **not checked against specific papers in this work**, so no citations are claimed:

- Look-ahead bias is avoided by separating decision time from execution time (decide at close, trade next open) and by giving strategies only data up to the decision date.
- Fundamentals must be point-in-time: usable from the filing date, not the fiscal period end.
- 12-1 momentum (skip the most recent month), short-term reversal, low volatility and earnings yield are long-documented cross-sectional equity signals.
- A model strategy must be evaluated walk-forward, training only on outcomes known at the time.
- Survivorship bias inflates results on a universe picked with hindsight (`LIMITATIONS.md`).

## Findings from the runs (2026-12-07, 2015-01-01 to 2024-12-31, 20 tickers, monthly, 5+5 bps)

| Strategy | Total return | CAGR | Sharpe | Max drawdown | Turnover/yr | Trades | Costs |
|---|---|---|---|---|---|---|---|
| buy_hold | +1,741% | 33.8% | 1.14 | −45.1% | 0.02 | 20 | $100 |
| equal_weight | +452% | 18.6% | 0.93 | −31.6% | 0.60 | 2,400 | $1,655 |
| sma_cross | +487% | 19.4% | 0.98 | −28.9% | 3.23 | 1,831 | $9,260 |
| momentum | +1,043% | 27.6% | 1.08 | −32.4% | 5.16 | 719 | $21,447 |
| mean_reversion | +383% | 17.1% | 0.77 | −32.1% | 16.40 | 1,036 | $47,620 |
| low_vol | +354% | 16.3% | 0.88 | −30.1% | 1.28 | 2,400 | $3,116 |
| value_ey | +190% | 11.2% | 0.54 | −36.0% | 2.32 | 644 | $4,356 |
| macro_regime | +258% | 13.6% | 0.74 | −31.6% | 0.87 | 1,900 | $2,181 |
| ridge_ml | +1,325% | 30.4% | 1.06 | −41.9% | 4.54 | 712 | $23,310 |
| SPY (benchmark) | +241% | 13.1% | 0.68 | −33.7% | | | |

These are computed outputs of the engine on real data. They are **not** evidence that any strategy works: the universe was chosen with hindsight, which is why nearly everything beats SPY. The useful readings are relative and mechanical, for example that mean reversion's 16× annual turnover cost $47,620 on $100,000 starting capital.
