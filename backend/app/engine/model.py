"""Walk-forward ridge regression (closed form, numpy only) for the `ridge_ml` strategy."""
from __future__ import annotations

import numpy as np

FEATURES = ["mom_12_1", "rev_1m", "vol_63d", "earnings_yield"]
MIN_TRAIN_MONTHS = 24
MIN_NAMES = 5


def rank_avg(a: np.ndarray) -> np.ndarray:
    order = np.argsort(a, kind="mergesort")
    ranks = np.empty(len(a))
    ranks[order] = np.arange(len(a), dtype=float)
    s = a[order]
    i = 0
    while i < len(a):
        j = i
        while j + 1 < len(a) and s[j + 1] == s[i]:
            j += 1
        if j > i:
            ranks[order[i:j + 1]] = (i + j) / 2.0
        i = j + 1
    return ranks


def spearman(a: np.ndarray, b: np.ndarray) -> float | None:
    if len(a) < MIN_NAMES:
        return None
    ra, rb = rank_avg(a), rank_avg(b)
    if np.std(ra) == 0 or np.std(rb) == 0:
        return None
    return float(np.corrcoef(ra, rb)[0, 1])


def zscore_cross_section(F: np.ndarray) -> np.ndarray:
    """Standardise each column across names; non-finite entries become 0 (the cross-sectional mean)."""
    Z = np.zeros_like(F, dtype=float)
    for j in range(F.shape[1]):
        col = F[:, j]
        ok = np.isfinite(col)
        if ok.sum() < MIN_NAMES:
            continue
        sd = col[ok].std()
        if sd > 0:
            Z[ok, j] = (col[ok] - col[ok].mean()) / sd
    return Z


def fit_ridge(X: np.ndarray, y: np.ndarray, alpha: float) -> tuple[np.ndarray, float]:
    ym = float(y.mean())
    A = X.T @ X + alpha * np.eye(X.shape[1])
    return np.linalg.solve(A, X.T @ (y - ym)), ym


def features_at(ctx, idx: int) -> tuple[np.ndarray, np.ndarray]:
    """Raw feature matrix (K x 4) and validity mask at slice index idx (uses data <= idx only)."""
    cache = ctx.state.setdefault("feat", {})
    if idx in cache and idx != ctx.i:
        return cache[idx]
    adj = ctx.adj
    K = adj.shape[1]
    F = np.full((K, 4), np.nan)
    with np.errstate(all="ignore"):
        if idx >= 252:
            F[:, 0] = adj[idx - 21] / adj[idx - 252] - 1.0
            F[:, 1] = -(adj[idx] / adj[idx - 21] - 1.0)
            w = adj[idx - 63: idx + 1]
            F[:, 2] = (w[1:] / w[:-1] - 1.0).std(axis=0, ddof=1)
    for k in range(K):
        ey, _ = ctx.ey(k, idx)
        F[k, 3] = ey if ey is not None else np.nan
    active = ctx.has_bar[max(0, idx - 4): idx + 1].any(axis=0)
    valid = np.isfinite(F[:, :3]).all(axis=1) & active & np.isfinite(adj[idx])
    cache[idx] = (F, valid)
    return F, valid


def ridge_decide(ctx):
    p = ctx.params
    n, alpha = int(p["n"]), float(p["alpha"])
    K = len(ctx.tickers)
    st = ctx.state
    i = ctx.i
    adj = ctx.adj
    # --- out-of-sample IC of the previous month-end prediction (realised return now known)
    lp = st.get("last_pred")
    if lp is not None and lp["month_end"]:
        with np.errstate(all="ignore"):
            realised = adj[i] / adj[lp["idx"]] - 1.0
        m = lp["valid"] & np.isfinite(realised)
        ic = spearman(lp["scores"][m], realised[m]) if m.sum() >= MIN_NAMES else None
        if ic is not None:
            st.setdefault("ic", []).append({"date": lp["date"], "ic": ic})
    st["last_pred"] = None

    me = ctx.month_ends  # month-end indices <= i
    X_parts, y_parts, n_months = [], [], 0
    for a, b in zip(me[:-1], me[1:]):
        a, b = int(a), int(b)
        if b >= i or a < 252:  # forward window must have ended strictly before t
            continue
        F, valid = features_at(ctx, a)
        with np.errstate(all="ignore"):
            y = adj[b] / adj[a] - 1.0
        ok = valid & np.isfinite(y)
        if ok.sum() < MIN_NAMES:
            continue
        Z = zscore_cross_section(F[ok])
        X_parts.append(Z)
        y_parts.append(y[ok])
        n_months += 1
    st["n_train_months"] = n_months
    F_now, valid_now = features_at(ctx, i)
    reasons, signals = [""] * K, [dict() for _ in range(K)]
    w = np.zeros(K)
    extra = {"n_train_months": n_months, "alpha": alpha}
    if n_months < MIN_TRAIN_MONTHS or valid_now.sum() < MIN_NAMES:
        why = (f"only {n_months} usable training months (need {MIN_TRAIN_MONTHS})" if n_months < MIN_TRAIN_MONTHS
               else "too few tickers with valid features")
        for k in range(K):
            reasons[k] = f"no model prediction: {why}"
        extra["status"] = why
        return {"weights": w, "signals": signals, "reasons": reasons, "extra": extra}
    X, y = np.vstack(X_parts), np.concatenate(y_parts)
    coef, ym = fit_ridge(X, y, alpha)
    Znow = np.zeros((K, 4))
    Znow[valid_now] = zscore_cross_section(F_now[valid_now])
    scores = np.where(valid_now, Znow @ coef + ym, np.nan)
    order = [k for k in np.argsort(-np.where(valid_now, scores, -np.inf), kind="mergesort") if valid_now[k]]
    chosen = order[:n]
    rank_of = {k: r + 1 for r, k in enumerate(order)}
    for k in range(K):
        if not valid_now[k]:
            reasons[k] = "insufficient price history (needs 253 bars) or no recent bar"
            continue
        signals[k] = {FEATURES[j]: float(F_now[k, j]) for j in range(3)}
        signals[k]["earnings_yield"] = float(F_now[k, 3]) if np.isfinite(F_now[k, 3]) else None
        signals[k]["ey_imputed"] = 0.0 if np.isfinite(F_now[k, 3]) else 1.0
        signals[k]["predicted_return"] = float(scores[k])
        signals[k]["rank"] = float(rank_of[k])
        reasons[k] = (f"ranked {rank_of[k]} of {len(order)} by predicted next-month return {scores[k]:+.4f}"
                      + ("; in top " + str(n) if k in chosen else "; outside top " + str(n)))
    for k in chosen:
        w[k] = 1.0 / len(chosen)
    extra["coefficients"] = {FEATURES[j]: float(coef[j]) for j in range(4)}
    extra["intercept"] = ym
    st["last_pred"] = {"idx": i, "date": str(ctx.date), "month_end": bool(ctx.is_month_end), "valid": valid_now.copy(),
                       "scores": scores.copy()}
    return {"weights": w, "signals": signals, "reasons": reasons, "extra": extra}
