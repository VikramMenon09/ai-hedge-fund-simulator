# LIMITATIONS

Read this before trusting any number the simulator shows.

## Results are biased upward

- **Survivorship and selection bias.** The default universe is 20 companies chosen in 2026 because they are large now. Any strategy over 2015–2024 on this universe benefits from knowing who won. Buy and hold of the 20 returned +1,741% against SPY's +241% in the 2026-12-07 run, and most of that gap is this bias (one stock, NVDA, drives much of it). Do not read strategy-versus-SPY comparisons as skill.
- **Small universe.** Twenty names. "Top 5 by momentum" is a concentrated portfolio, and cross-sectional statistics (the ridge model's information coefficient) rest on 20 points a month.
- **No delisted companies, no index membership history.**

## Simplified execution

- Trades fill fully at the next day's adjusted open plus a flat slippage in basis points. No market impact, no partial fills, no bid-ask model, no borrow, no taxes.
- Long-only, no leverage, cash earns nothing.
- Fractional shares are allowed.
- Dividends are reflected through adjusted prices (as if reinvested), not paid as cash.

## Data

- Prices come from an unofficial Yahoo endpoint that can change or stop without notice and whose terms limit use to personal research.
- Fundamentals use the `filed` date for availability, which is right for original filings, but XBRL facts restated in later filings are attributed to the earliest filing that reported that period, and the value kept is that earliest one.
- Visa (V) has no usable EPS under the parsed tags and is skipped for value signals.
- The risk-free rate is the 3-month Treasury yield from FRED, simple-divided by 252.

## AI layer

- The explanations are deterministic text built from stored signals, not model output. The optional LLM narration has never been run (no key) and is untested.
- The "model-driven" strategy is a ridge regression on four features. Its mean out-of-sample rank IC in the 2026-12-07 run was 0.048 over 118 months, which is weak and, on 20 stocks, not distinguishable from noise without further testing.

## Engineering

- Single user, no authentication; the server binds to 127.0.0.1 only.
- The Dockerfile has never been built (no Docker on the build machine).
- Not deployed anywhere. Tested on macOS, Python 3.15, Node 24, in one browser.
- No CI is running (a workflow file would need a pushed repository).
- The default run in the UI covers 2012-05-18 to 2026-12-07 and showed buy and hold of the 20 at +3,272% against SPY's +611% (NVDA was 70% of the final weights). Same survivorship bias as above, larger window.

## Known issues the reviewer flagged below its reporting threshold

None of these was reproduced; they are recorded so they are not lost.

1. A ticker whose prices were stored as `yahoo_unadjusted` is never refreshed to adjusted prices later.
2. The Yahoo and FRED adapters put no cap on response size.
3. A retry that fetched nothing new can be logged as "filled".
4. A malformed `Location` header during a redirect could raise an uncaught error in the HTTP helper.

The HTTP helper (`backend/app/sources/http.py`) has had the general review only, not a dedicated security audit.

