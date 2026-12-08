// TEST-ONLY synthetic fixtures. Loaded only when VITE_USE_FIXTURES=1 (see api/client.ts).
// Every dataset here is labelled "synthetic"; nothing here represents real market data.
import type { BacktestResult, Explanation, Strategy } from "../api/types";

function rng(seed: number) {
  let s = seed >>> 0;
  return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
}
const SRC = { name: "Synthetic fixture (not real data)", url: "https://example.invalid/fixture", retrieved_at: "2026-12-07T12:00:00Z" };
const TICKERS = ["SPY", "AAPL", "MSFT", "JPM", "XOM", "JNJ", "KO", "NVDA"];

function bdays(start: string, n: number): string[] {
  const out: string[] = []; const d = new Date(start + "T00:00:00Z");
  while (out.length < n) { const w = d.getUTCDay(); if (w !== 0 && w !== 6) out.push(d.toISOString().slice(0, 10)); d.setUTCDate(d.getUTCDate() + 1); }
  return out;
}
const DATES = bdays("2022-01-03", 520);

function walk(seed: number, n: number, start: number, drift: number, vol: number) {
  const r = rng(seed); const v = [start];
  for (let i = 1; i < n; i++) v.push(v[i - 1] * (1 + drift + (r() - 0.5) * 2 * vol));
  return v;
}

const STRATS: Strategy[] = [
  { id: "buy_hold", name: "Buy and hold", kind: "rule", description: "Equal weight at start, never rebalanced.", uses: ["prices"], params: [] },
  { id: "sma_cross", name: "SMA crossover", kind: "rule", description: "Hold a ticker when its fast-day SMA is above its slow-day SMA; equal weight among held.", uses: ["prices"],
    params: [{ name: "fast", type: "int", default: 50, min: 5, max: 100, help: "Fast moving-average window in trading days." }, { name: "slow", type: "int", default: 200, min: 20, max: 400, help: "Slow moving-average window in trading days." }] },
  { id: "momentum", name: "12-1 momentum", kind: "rule", description: "Rank by return from t-252 to t-21, hold the top n.", uses: ["prices"], params: [{ name: "n", type: "int", default: 5, min: 1, max: 50, help: "Number of top-ranked tickers to hold." }] },
  { id: "value_ey", name: "Value by earnings yield", kind: "rule", description: "Rank by trailing EPS over price using filings available at the time; hold the top n.", uses: ["prices", "fundamentals"], params: [{ name: "n", type: "int", default: 5, min: 1, max: 50, help: "Number of tickers to hold." }] },
  { id: "ridge_ml", name: "Walk-forward ridge", kind: "model", description: "Monthly walk-forward ridge regression on cross-sectional features.", uses: ["prices", "fundamentals"], params: [{ name: "n", type: "int", default: 5, min: 1, max: 50, help: "Number of tickers to hold." }, { name: "alpha", type: "float", default: 1.0, min: 0.01, max: 100, help: "Ridge penalty strength." }] },
];

function buildRun(id: number, strategy: string, seed: number): BacktestResult {
  const n = DATES.length; const cap = 100000;
  const eq = walk(seed, n, cap, 0.0006, 0.011);
  const bm = walk(seed + 99, n, cap, 0.0004, 0.009);
  let peak = 0; const dd = eq.map((e) => { peak = Math.max(peak, e); return e / peak - 1; });
  const picks = TICKERS.slice(1);
  const reb: { date: string; weights: Record<string, number> }[] = [];
  const r = rng(seed + 5);
  DATES.forEach((d, i) => {
    if (i === 0 || DATES[i + 1]?.slice(0, 7) !== d.slice(0, 7)) {
      const held = picks.filter(() => r() > 0.45);
      const w: Record<string, number> = {}; held.forEach((t) => { w[t] = 1 / Math.max(held.length, 1) * 0.97; });
      reb.push({ date: d, weights: w });
    }
  });
  const trades = reb.slice(1).flatMap((rw) => Object.keys(rw.weights).slice(0, 3).map((t, k) => {
    const price = 80 + k * 40 + r() * 10; const shares = Math.round(20 + r() * 80);
    return { date: rw.date, ticker: t, side: r() > 0.5 ? "buy" : "sell", shares, price: +price.toFixed(2), notional: +(price * shares).toFixed(2), cost: +(price * shares * 0.001).toFixed(2) };
  }));
  const last = reb[reb.length - 1].weights; const fin = eq[n - 1];
  const positions = Object.entries(last).map(([t, w]) => ({ ticker: t, shares: +((fin * w) / 120).toFixed(2), price: 120, value: +(fin * w).toFixed(2), weight: w }));
  const tr = (a: number[]) => a[a.length - 1] / a[0] - 1;
  return {
    id, name: `${strategy} synthetic ${id}`, created_at: "2026-12-07T12:00:00Z",
    config: { strategy, params: { n: 5 }, tickers: TICKERS, start: DATES[0], end: DATES[n - 1], initial_capital: cap, cost_bps: 5, slippage_bps: 5, rebalance: "monthly", benchmark: "SPY" },
    data_hash: "synthetic-0000", label: "synthetic", sources: [SRC],
    dates: DATES, equity: eq, benchmark_equity: bm, cash: eq.map(() => 0), drawdown: dd,
    metrics: { total_return: tr(eq), cagr: 0.061, volatility: 0.172, sharpe: 0.41, sortino: 0.55, max_drawdown: Math.min(...dd), max_drawdown_date: DATES[200], turnover: 2.4, trades: trades.length, total_costs: 412.5, alpha: 0.012, beta: 0.93, final_equity: fin, risk_free_note: "Synthetic fixture: risk-free rate not applied." },
    benchmark_metrics: { total_return: tr(bm), cagr: 0.04, volatility: 0.14, sharpe: 0.3, max_drawdown: -0.15 },
    weights: reb, trades, positions,
    model: strategy === "ridge_ml" ? { ic_by_month: reb.slice(12).map((w, i) => ({ date: w.date, ic: Math.sin(i) * 0.12 + 0.03 })), mean_ic: 0.03, n_train_months: 12 } : null,
    warnings: ["Synthetic fixture: every number on this page is generated for layout testing."],
    disclaimer: "Synthetic layout fixture. Not real data, not investment advice.",
  };
}

const runs: BacktestResult[] = [buildRun(1, "momentum", 11), buildRun(2, "ridge_ml", 22)];
let settings = { initial_capital: 100000, cost_bps: 5, slippage_bps: 5, rebalance: "monthly", benchmark: "SPY", sec_user_agent: "Fixture User fixture@example.invalid", keys: { alphavantage: false, anthropic: false, fred: false } };
const delay = <T,>(v: T) => new Promise<T>((res) => setTimeout(() => res(v), 120));

export async function fixtureRequest(path: string, init?: RequestInit): Promise<unknown> {
  const method = init?.method ?? "GET";
  const [p, query] = path.split("?"); const qp = new URLSearchParams(query ?? "");
  const seg = p.split("/").filter(Boolean); // api, x, ...
  const body = init?.body ? JSON.parse(String(init.body)) : undefined;
  const a = seg[1];
  if (a === "health") return delay({ status: "ok", version: "fixture", db: "ok", data: { tickers_with_prices: TICKERS.length, last_price_date: DATES[DATES.length - 1], fundamentals_tickers: 6, macro_series: 2 }, keys: settings.keys });
  if (a === "universe") {
    if (method === "POST") { if (!/^[A-Z]{1,5}$/.test(body.ticker)) throw Object.assign(new Error("x"), {}); return delay({ ticker: body.ticker }); }
    return delay(TICKERS.map((t) => ({ ticker: t, name: `${t} (synthetic)`, cik: "0000000000", sector: "Synthetic", is_benchmark: t === "SPY", first_date: DATES[0], last_date: DATES[DATES.length - 1], bars: DATES.length, label: "synthetic", source: SRC })));
  }
  if (a === "ingest" && seg[2] === "status") return delay({ running: false, job_id: 1, started_at: SRC.retrieved_at, finished_at: SRC.retrieved_at, steps: [{ source: "synthetic", target: "SPY", status: "ok", rows: 520, message: "" }, { source: "synthetic", target: "AAPL", status: "error", rows: 0, message: "fixture error row" }], quality: { gaps: { SPY: 0, AAPL: 2 }, flags: ["fixture"] } });
  if (a === "ingest") return delay({ job_id: 1 });
  if (a === "prices") { const v = walk(seg[2].length * 7, DATES.length, 100, 0.0005, 0.012); return delay({ ticker: seg[2], label: "synthetic", source: SRC, rows: DATES.map((d, i) => ({ date: d, open: v[i], high: v[i] * 1.01, low: v[i] * 0.99, close: v[i], adj_close: v[i] * 0.98, volume: 1e6 })) }); }
  if (a === "fundamentals") return delay({ ticker: seg[2], cik: "0000000000", label: "synthetic", source: SRC, facts: ["eps_diluted", "revenue", "net_income"].flatMap((m, k) => [0, 1, 2, 3].map((q) => ({ metric: m, period_end: `2023-0${q * 3 + 3 > 9 ? 9 : q * 3 + 3}-30`, fiscal_year: 2023, fiscal_period: `Q${q + 1}`, form: "10-Q", filed: `2023-1${q}-05`, value: m === "eps_diluted" ? 1.5 + q * 0.1 : 1e9 * (k + 1), unit: m === "eps_diluted" ? "USD/shares" : "USD", accession: `0000000000-23-00000${q}`, url: "https://example.invalid/filing" }))) });
  if (a === "macro") {
    if (seg[2]) { const v = walk(3, 300, 1, 0.0, 0.03); return delay({ id: seg[2], title: seg[2] + " (synthetic)", label: "synthetic", source: SRC, rows: DATES.slice(0, 300).map((d, i) => ({ date: d, value: v[i] - 1 })) }); }
    return delay(["T10Y2Y", "DGS3MO"].map((id) => ({ id, title: id + " (synthetic)", units: "Percent", first_date: DATES[0], last_date: DATES[299], last_value: 0.5, label: "synthetic", source: SRC })));
  }
  if (a === "strategies") return delay(STRATS);
  if (a === "settings") { if (method === "PUT") { settings = { ...settings, ...body }; } return delay(settings); }
  if (a === "sources") return delay([
    { name: "Yahoo Finance (synthetic row)", kind: "prices", status: "ok", label: "synthetic", last_success: SRC.retrieved_at, last_error: null, url: "https://finance.yahoo.com", note: "Fixture row" },
    { name: "SEC EDGAR (synthetic row)", kind: "fundamentals", status: "ok", label: "synthetic", last_success: SRC.retrieved_at, last_error: null, url: "https://www.sec.gov", note: "" },
  ]);
  if (a === "backtests") {
    const id = seg[2];
    if (!id) {
      if (method === "POST") { const r = buildRun(runs.length + 1, body.strategy, 30 + runs.length); r.config = { ...r.config, ...body }; runs.push(r); return delay(r); }
      const q = (qp.get("q") ?? "").toLowerCase();
      return delay(runs.filter((r) => `${r.name} ${r.config.strategy}`.toLowerCase().includes(q)).map((r) => ({ id: r.id, name: r.name, strategy: r.config.strategy, created_at: r.created_at, start: r.config.start, end: r.config.end, metrics: r.metrics, benchmark_metrics: r.benchmark_metrics })));
    }
    const run = runs.find((r) => String(r.id) === id);
    if (!run) throw Object.assign(new Error("Backtest not found"), { status: 404 });
    if (method === "DELETE") { runs.splice(runs.indexOf(run), 1); return delay({ deleted: true }); }
    if (seg[3] === "explain") {
      const date = qp.get("date") ?? run.weights[run.weights.length - 1].date;
      const w = run.weights.find((x) => x.date === date) ?? run.weights[0];
      const ex: Explanation = {
        date, executed_on: date, strategy: run.config.strategy, summary: "Synthetic fixture explanation for layout testing.",
        decisions: Object.entries(w.weights).slice(0, 3).map(([t, wt], i) => ({ ticker: t, action: (["buy", "hold", "sell"] as const)[i % 3], weight_before: 0.1, weight_after: wt, reason: `Synthetic reason for ${t}: signal above threshold.`, signals: { momentum_12_1: 0.234 + i, sma_fast: 101.2, sma_slow: 98.7 }, sources: [{ name: "Synthetic filing", url: "https://example.invalid/filing", detail: "fixture" }] })),
        narration: null, disclaimer: "Synthetic fixture. Not investment advice.",
      };
      return delay(ex);
    }
    return delay(run);
  }
  throw new Error("fixture: unhandled " + method + " " + path);
}
