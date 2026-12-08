"""Point-in-time trailing-twelve-month EPS built from EDGAR duration facts.

Rules: a fact is usable at date t only if its `filed` date is strictly before t (never the period end).
Quarterly values come from 3-month facts (~90 days), or are derived from year-to-date facts
(Q2 = H1 - Q1, Q3 = 9M - H1, Q4 = annual - the three quarters). EPS reported before a later stock split is
re-based to the post-split share count (value / product of split ratios dated after the filing) so that
facts filed at different times are comparable; the caller divides by the split-adjusted close.
If four consecutive, recent quarters cannot be assembled, TTM is None (never guessed).
"""
from __future__ import annotations

from datetime import date


def _o(s: str) -> int:
    return date.fromisoformat(s).toordinal()


def _iso(o: int) -> str:
    return date.fromordinal(o).isoformat()


class QuarterlyEPS:
    def __init__(self, facts: list[dict], splits: list[tuple[str, float]] | None = None):
        self.splits = sorted((_o(d), float(r)) for d, r in (splits or []))
        self.quarters = self._build(facts)
        self._cache: dict[int, tuple] = {}

    def _norm(self, val: float, filed: int) -> float:
        f = 1.0
        for sd, r in self.splits:
            if sd > filed and r > 0:
                f *= r
        return val / f

    def _build(self, facts: list[dict]) -> list[dict]:
        F = []
        for x in facts:
            if x.get("form") not in ("10-K", "10-Q") or not x.get("start") or not x.get("end") or not x.get("filed"):
                continue
            s, e, fl = _o(x["start"]), _o(x["end"]), _o(x["filed"])
            F.append({"s": s, "e": e, "filed": fl, "val": self._norm(float(x["val"]), fl), "accn": x.get("accn", ""),
                      "dur": e - s})
        Q: dict[int, dict] = {}
        for f in F:
            if 75 <= f["dur"] <= 105:
                Q[f["e"]] = {"s": f["s"], "e": f["e"], "val": f["val"], "avail": f["filed"], "accn": f["accn"]}
        groups: dict[int, dict[int, dict]] = {}
        levels = ((75, 105, 1), (165, 200, 2), (255, 290, 3), (350, 380, 4))
        for f in F:
            for lo, hi, lv in levels:
                if lo <= f["dur"] <= hi:
                    groups.setdefault(f["s"], {})[lv] = f
        for s0, lv_map in sorted(groups.items()):
            for lv in (2, 3, 4):
                c = lv_map.get(lv)
                if c is None or c["e"] in Q:
                    continue
                prev = sorted((q for q in Q.values() if q["s"] >= s0 - 5 and q["e"] <= c["e"] - 30), key=lambda q: q["e"])
                if len(prev) != lv - 1:
                    continue
                if any(not (70 <= b["e"] - a["e"] <= 125) for a, b in zip(prev, prev[1:])):
                    continue
                if prev and not (70 <= c["e"] - prev[-1]["e"] <= 125):
                    continue
                contrib = prev + [{"avail": c["filed"], "accn": c["accn"]}]
                last = max(contrib, key=lambda q: q["avail"])
                Q[c["e"]] = {"s": (prev[-1]["e"] + 1) if prev else c["s"], "e": c["e"],
                             "val": c["val"] - sum(q["val"] for q in prev),
                             "avail": max(q["avail"] for q in contrib), "accn": last["accn"]}
        return sorted(Q.values(), key=lambda q: q["e"])

    def ttm(self, t_ord: int) -> tuple[float | None, dict]:
        hit = self._cache.get(t_ord)
        if hit is not None:
            return hit
        avail = [q for q in self.quarters if q["avail"] < t_ord]
        if len(avail) < 4:
            res = (None, {"reason": "fewer than 4 quarters filed before this date"})
        else:
            last4 = avail[-4:]
            if any(not (70 <= b["e"] - a["e"] <= 125) for a, b in zip(last4, last4[1:])):
                res = (None, {"reason": "last 4 filed quarters are not consecutive"})
            elif t_ord - last4[-1]["e"] > 210:
                res = (None, {"reason": "latest filed quarter is more than 210 days old"})
            else:
                latest = max(last4, key=lambda q: q["avail"])
                res = (sum(q["val"] for q in last4),
                       {"accn": latest["accn"], "filed": _iso(latest["avail"]), "period_end": _iso(last4[-1]["e"])})
        self._cache[t_ord] = res
        return res
