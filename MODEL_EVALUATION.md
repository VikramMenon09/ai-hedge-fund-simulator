# MODEL_EVALUATION

## What counts as a model here

| Component | Type | Evaluated how |
|---|---|---|
| `ridge_ml` strategy | Walk-forward ridge regression (closed form, numpy) on four cross-sectionally standardised features: 12-1 momentum, 1-month reversal, 63-day volatility, earnings yield. Target: next-month return. Expanding window, minimum 24 training months, a training month is used only when its forward return was fully known | Out-of-sample rank information coefficient per month, plus the backtest metrics |
| Analyst explanations | Deterministic templates over stored signals. Not a model | Checked by reading outputs against the signals |
| LLM narration | Optional, `claude-haiku-5-5`, given only the computed decisions | **Never run. No key. Untested.** |

## Ridge result (run of 2026-12-07, 2015–2024, 20 tickers, monthly, n=5)

- Mean out-of-sample rank IC: **0.048** over **118** months; 165 training months available by the end.
- Backtest: +1,325% total, Sharpe 1.06, max drawdown −41.9%, against momentum alone at +1,043%, Sharpe 1.08.

## How to read it

- An IC of 0.048 on a 20-stock cross-section is small. No significance test has been run; with 20 names a month the standard error of a single month's rank correlation is roughly 0.23, so the mean over 118 months has a standard error near 0.02. That estimate assumes independent months and is a back-of-envelope estimate, not a computed statistic from the app.
- The model does not beat plain momentum on Sharpe, and its return comes with higher drawdown. On this evidence it adds nothing reliable over its strongest input.
- All of it sits on a hindsight-selected universe (`LIMITATIONS.md`).

## Not done

No hyperparameter search (ridge penalty is a fixed default), no comparison against other model classes, no significance testing in the app, no evaluation dataset for narration since narration has never run.
