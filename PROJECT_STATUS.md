# PROJECT_STATUS

Last updated 2026-12-08.

| Field | Value |
|---|---|
| Phase | done locally (built, tested, reviewed); not deployed |
| Application status | Runs with `./run.sh` from a fresh clone with no API keys. A backtest on real data completed and displayed in the browser on 2026-12-08 |
| API integration status | Yahoo chart, SEC EDGAR and FRED graph CSV integrated and exercised by the first-run ingest (49 of 49 steps ok). Alpha Vantage fallback and Anthropic narration are written but have never run with a key |
| Testing status | 438 offline tests pass, 4 integration tests pass, browser check at desktop and 375 px. Gaps are listed in `TEST_REPORT.md` under "Not tested" |
| Research status | API discovery done and recorded in `API_INTEGRATIONS.md`. The ridge model's evaluation is in `MODEL_EVALUATION.md`; no significance testing |
| Acceptance decision | Meets the stated "done when" criteria. No independent acceptance review |
| Deployment URL | none (local only) |
| Outstanding blockers | None for local use. Push and deployment need the user's authorization. Optional keys are the user's to add |

Only write a status here that you have run and seen. Untested means "untested".
