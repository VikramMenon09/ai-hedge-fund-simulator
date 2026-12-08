"""Deterministic explanations from stored decisions, plus optional LLM narration (labelled `estimated`)."""
from __future__ import annotations

import logging

import httpx

from . import config
from .engine.strategies import STRATEGIES

log = logging.getLogger(__name__)
DISCLAIMER = ("Explanations are generated deterministically from the signals stored at each rebalance. This is a historical "
              "simulation, not investment advice.")
NARRATION_MODEL = "claude-haiku-5-5"


def _pct(x):
    return "n/a" if x is None else f"{x:.1%}"


def explain(result: dict, log_: list[dict], date: str | None) -> dict:
    from .service import ApiError
    if not log_:
        raise ApiError(404, "this backtest has no rebalance decisions to explain")
    dates = [e["date"] for e in log_]
    date = date or dates[-1]
    entry = next((e for e in log_ if e["date"] == date), None)
    if entry is None:
        raise ApiError(422, f"{date} is not a rebalance date of this backtest ({len(dates)} available, {dates[0]} to {dates[-1]})")
    strat = result["config"]["strategy"]
    name = STRATEGIES[strat]["name"]
    uses = STRATEGIES[strat]["uses"]
    decisions = []
    for d in entry["decisions"]:
        srcs = list(d.get("src") or [])
        if d["signals"] or d["action"] != "skip":
            srcs.append({"name": "Yahoo Finance daily bars (adjusted close; unofficial)",
                         "url": f"https://query1.finance.yahoo.com/v8/finance/chart/{d['ticker']}",
                         "detail": f"price signals use stored daily bars up to and including {date}"})
        decisions.append({"ticker": d["ticker"], "action": d["action"], "weight_before": d["weight_before"],
                          "weight_after": d["weight_after"], "reason": d["reason"], "signals": d["signals"], "sources": srcs})
    decisions.sort(key=lambda x: (-(x["weight_after"] or 0), x["ticker"]))
    held = [d for d in decisions if (d["weight_after"] or 0) > 0]
    buys = [d["ticker"] for d in decisions if d["action"] == "buy"]
    sells = [d["ticker"] for d in decisions if d["action"] == "sell"]
    total_w = sum(d["weight_after"] or 0 for d in held)
    parts = [f"On {date} the {name} strategy chose {len(held)} of {len(decisions)} tickers"
             + (f" ({', '.join(f'{d['ticker']} {_pct(d['weight_after'])}' for d in held[:8])}"
                + (", ..." if len(held) > 8 else "") + ")" if held else " (all cash)")
             + f", with {_pct(max(0.0, 1 - total_w))} in cash."]
    parts.append(f"Buys: {', '.join(buys) or 'none'}. Sells: {', '.join(sells) or 'none'}.")
    ex = entry.get("extra") or {}
    if strat == "macro_regime" and ex.get("regime"):
        parts.append(f"Regime is {ex['regime'].replace('_', '-')}"
                     + (f" because T10Y2Y was {ex['T10Y2Y']:+.2f} on {ex['observation_date']}." if "T10Y2Y" in ex else "."))
    if strat == "ridge_ml":
        if ex.get("status"):
            parts.append(f"No model prediction: {ex['status']}.")
        elif ex.get("coefficients"):
            parts.append(f"Model trained on {ex['n_train_months']} months (ridge alpha {ex['alpha']:g}); coefficients "
                         + ", ".join(f"{k} {v:+.4f}" for k, v in ex["coefficients"].items()) + ".")
    ex_on = entry.get("executed_on")
    parts.append(f"Orders execute at the adjusted open on {ex_on}." if ex_on else "No later trading day exists in the range, so no orders execute.")
    out = {"date": date, "executed_on": ex_on, "strategy": strat, "summary": " ".join(parts), "decisions": decisions,
           "narration": None, "disclaimer": DISCLAIMER}
    key = config.env("ANTHROPIC_API_KEY")
    if key:
        out["narration"] = narrate(key, out)
    return out


def narrate(key: str, ex: dict) -> dict | None:
    """Optional. Prompt contains only the already-computed decisions. NOT TESTED without a real key."""
    lines = [f"{d['ticker']}: {d['action']} {d['weight_before']} -> {d['weight_after']}; {d['reason']}" for d in ex["decisions"]]
    prompt = ("Rewrite these already-computed backtest decisions as a short plain-English paragraph for a student. "
              "Use only the facts below; do not add numbers, predictions or advice.\n\n" + ex["summary"] + "\n" + "\n".join(lines))
    try:
        r = httpx.post("https://api.anthropic.com/v1/messages", timeout=30,
                       headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                       json={"model": NARRATION_MODEL, "max_tokens": 400, "messages": [{"role": "user", "content": prompt}]})
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text").strip()
        return {"text": text, "model": NARRATION_MODEL, "label": "estimated"} if text else None
    except Exception as e:
        log.warning("narration failed: %s", e)
        return None
