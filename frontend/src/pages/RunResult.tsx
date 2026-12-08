import { memo, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { BacktestResult, Decision, Trade } from "../api/types";
import { useAsync, useDocumentTitle, useStrategyNames } from "../lib/hooks";
import { downloadExport } from "../lib/download";
import { fmtCompact, fmtDate, fmtDateTime, fmtInt, fmtMoney, fmtNum, fmtPct, fmtSigned, toUnix } from "../lib/format";
import { Chart, type ChartSeries } from "../components/Chart";
import { DataTable } from "../components/DataTable";
import { Disclaimer } from "../components/Disclaimer";
import { Empty, ErrorState, Loading, Section } from "../components/States";
import { LabelTag } from "../components/LabelTag";
import { MetricStrip } from "../components/MetricStrip";
import { Signed } from "../components/Signed";

const moneyAxis = (v: number) => "$" + fmtCompact(v);
const pctAxis = (v: number) => (v * 100).toFixed(0) + "%";
const icAxis = (v: number) => v.toFixed(2);

export default function RunResult() {
  const { id = "" } = useParams();
  useDocumentTitle(`Run ${id}`);
  const run = useAsync(() => api.run(id), [id]);
  return (
    <Section state={run} what="Backtest result">
      {(r) => <Result r={r} />}
    </Section>
  );
}

function Result({ r }: { r: BacktestResult }) {
  const c = r.config;
  const stratName = useStrategyNames();
  const x = useMemo(() => r.dates.map(toUnix), [r.dates]);
  const [logY, setLogY] = useState(false);
  const eqSeries = useMemo<ChartSeries[]>(() => [
    { label: "Strategy", values: r.equity, color: "c-accent", width: 2 },
    { label: `Benchmark (${c.benchmark})`, values: r.benchmark_equity, color: "c-bench", dash: [5, 4] },
  ], [r, c.benchmark]);
  const ddSeries = useMemo<ChartSeries[]>(() => [{ label: "Drawdown", values: r.drawdown, color: "c-neg", fill: true }], [r]);
  const [exportErr, setExportErr] = useState<string>();
  const [exporting, setExporting] = useState<string>();

  async function doExport(kind: "equity" | "trades" | "json") {
    setExportErr(undefined);
    setExporting(kind);
    try { await downloadExport(r.id, kind); } catch (e) { setExportErr((e as Error).message); } finally { setExporting(undefined); }
  }

  return (
    <>
      <div className="pagehead">
        <h1>{r.name || `Run ${r.id}`}</h1>
        <LabelTag label={r.label} source={r.sources?.[0]} note={r.data_hash ? `Price data hash: ${r.data_hash}` : undefined} />
        <Link to="/runs" className="muted">All runs</Link>
      </div>
      <dl className="meta" aria-label="Run configuration">
        <div><dt>Strategy</dt><dd>{stratName(c.strategy)}</dd></div>
        <div><dt>Period</dt><dd>{fmtDate(c.start)} to {fmtDate(c.end)}</dd></div>
        <div><dt>Universe</dt><dd>{c.tickers.length} tickers</dd></div>
        <div><dt>Rebalance</dt><dd>{c.rebalance}</dd></div>
        <div><dt>Capital</dt><dd>{fmtMoney(c.initial_capital)}</dd></div>
        <div><dt>Costs</dt><dd>{c.cost_bps} + {c.slippage_bps} bps</dd></div>
        <div><dt>Benchmark</dt><dd>{c.benchmark}</dd></div>
        {Object.entries(c.params ?? {}).map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
        {r.created_at && <div><dt>Saved</dt><dd>{fmtDateTime(r.created_at)}</dd></div>}
      </dl>
      <Disclaimer text={r.disclaimer} />
      {(r.notes?.length ?? 0) > 0 && (
        <details className="chartnote"><summary>Method notes ({r.notes!.length})</summary><ul className="notes">{r.notes!.map((n, i) => <li key={i}>{n}</li>)}</ul></details>
      )}
      {(r.warnings?.length ?? 0) > 0 && (
        <div className="notice" role="note">
          <strong>Warnings from the engine</strong>
          <ul>{r.warnings!.map((w, i) => <li key={i}>{w}</li>)}</ul>
        </div>
      )}

      <section className="panel" aria-labelledby="h-met">
        <header>
          <h2 id="h-met">Metrics</h2><span className="muted">strategy, with the benchmark underneath</span>
          <span className="grow" />
          <div className="btnrow" role="group" aria-label="Export">
            <span className="muted">Export</span>
            <button type="button" className="btn btn-sm" disabled={!!exporting} onClick={() => void doExport("equity")}>{exporting === "equity" ? "…" : "Equity CSV"}</button>
            <button type="button" className="btn btn-sm" disabled={!!exporting} onClick={() => void doExport("trades")}>{exporting === "trades" ? "…" : "Trades CSV"}</button>
            <button type="button" className="btn btn-sm" disabled={!!exporting} onClick={() => void doExport("json")}>{exporting === "json" ? "…" : "JSON"}</button>
          </div>
        </header>
        {exportErr && <div className="state state-error" role="alert">{exportErr}</div>}
        <MetricStrip metrics={r.metrics} bench={r.benchmark_metrics} />
        {r.metrics.max_drawdown_date && <p className="chartnote">Max drawdown low point: {fmtDate(r.metrics.max_drawdown_date)}.</p>}
      </section>

      <section className="panel" aria-labelledby="h-eq">
        <header>
          <h2 id="h-eq">Equity curve</h2>
          <span className="grow" />
          <label className="toggle"><input type="checkbox" checked={logY} onChange={(e) => setLogY(e.target.checked)} /> Log scale</label>
        </header>
        <Chart x={x} series={eqSeries} logY={logY} yFmt={moneyAxis} height={320}
          ariaLabel={`Equity curve of the strategy versus ${c.benchmark}, ${fmtDate(r.dates[0])} to ${fmtDate(r.dates[r.dates.length - 1])}. Final equity ${fmtMoney(r.metrics.final_equity)}.`} />
        <p className="chartnote">Drag on the chart to zoom, double-click to reset. Dollar values after costs and slippage.</p>
      </section>

      <section className="panel" aria-labelledby="h-dd">
        <header><h2 id="h-dd">Drawdown</h2></header>
        <Chart x={x} series={ddSeries} yFmt={pctAxis} height={200}
          ariaLabel={`Strategy drawdown over time. Maximum ${fmtPct(r.metrics.max_drawdown)}.`} />
      </section>

      <Weights r={r} />
      <Positions r={r} />
      <TradeLog trades={r.trades} />
      {r.model && <ModelPanel r={r} />}
      <Analyst r={r} />

      {(r.sources?.length ?? 0) > 0 && (
        <section className="panel" aria-labelledby="h-prov">
          <header><h2 id="h-prov">Data provenance</h2></header>
          <DataTable
            caption="Data sources used by this run"
            rows={r.sources!}
            rowKey={(s, i) => `${s.name}-${i}`}
            cols={[
              { key: "n", header: "Source", render: (s) => s.url ? <a href={s.url} target="_blank" rel="noopener noreferrer">{s.name}</a> : s.name },
              { key: "l", header: "Label", render: (s) => <LabelTag label={r.label} source={s} /> },
              { key: "t", header: "Retrieved", render: (s) => fmtDateTime(s.retrieved_at) },
            ]}
          />
          {r.data_hash && <p className="chartnote">Price data hash <code>{r.data_hash}</code>. The same inputs and the same stored data reproduce this result.</p>}
        </section>
      )}
    </>
  );
}

/* ---------- weights over time: holdings matrix ---------- */
const ROW_H = 18;
const LABEL_W = 56;
const AXIS_H = 24;
const MIN_COL = 1; // below this many pixels per column the matrix scrolls inside its box
const GAP_AT = 4; // columns at least this wide get a 1px gap between cells
const TIP_HALF = 80; // half the widest tooltip, used to keep it inside the chart
const RAMP = [1, 2, 3, 4, 5, 6, 7].map((i) => `var(--seq-${i})`);
const rampStep = (w: number, max: number) => Math.min(RAMP.length - 1, Math.max(0, Math.ceil((w / max) * RAMP.length) - 1));
const fmtWeight = (w: number) => (w * 100).toFixed(w > 0 && w < 0.005 ? 2 : 1) + "%";
const yearOf = (unix: number) => new Date(unix * 1000).getUTCFullYear();

type Cell = { x: number; w: number; weights: Record<string, number> };

/* The cell layer only depends on geometry, so hovering (which changes the cursor and tooltip) never re-renders it. */
const WCells = memo(function WCells({ names, grid, max, equal }: { names: string[]; grid: Cell[]; max: number; equal: boolean }) {
  return (
    <g>
      {names.map((t, i) => (
        <g key={t}>
          {grid.map((g, c) => {
            const w = g.weights[t] ?? 0;
            if (w < 0.0005) return null;
            const gap = g.w >= GAP_AT ? 1 : 0;
            return <rect key={c} x={g.x} y={i * ROW_H + 1} width={Math.max(g.w - gap, 1)} height={ROW_H - 2} style={{ fill: RAMP[equal ? RAMP.length - 1 : rampStep(w, max)] }} />;
          })}
        </g>
      ))}
    </g>
  );
});

function Weights({ r }: { r: BacktestResult }) {
  const built = useMemo(() => {
    if (r.weights.length === 0) return null;
    const mean: Record<string, number> = {};
    let max = 0;
    let min = Infinity;
    r.weights.forEach((w) => Object.entries(w.weights).forEach(([t, v]) => {
      mean[t] = (mean[t] ?? 0) + v / r.weights.length;
      max = Math.max(max, v);
      if (v >= 0.0005) min = Math.min(min, v);
    }));
    const names = Object.keys(mean).sort((a, b) => mean[b] - mean[a]);
    const xs = r.weights.map((w) => toUnix(w.date));
    return { names, xs, max: max > 0 ? max : 1, equal: max > 0 && max - min < 1e-4 };
  }, [r.weights]);

  const wrap = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const [boxW, setBoxW] = useState(0);
  const [scrollX, setScrollX] = useState(0);
  const [active, setActive] = useState<{ row: number; col: number } | null>(null);
  const [kbd, setKbd] = useState(false);
  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const measure = () => setBoxW(el.clientWidth);
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [built]);

  const n = built?.xs.length ?? 0;
  // fit every column into the box when it can; only scroll when there are more columns than pixels
  const plotW = Math.max(boxW - 4, n * MIN_COL, 120);
  const geo = useMemo(() => {
    if (!built) return null;
    const { xs } = built;
    const t0 = xs[0];
    const lastGap = n > 1 ? xs[n - 1] - xs[n - 2] : 86400 * 30;
    const t1 = xs[n - 1] + lastGap;
    const px = (t: number) => ((t - t0) / (t1 - t0)) * plotW;
    const grid: Cell[] = r.weights.map((w, c) => ({ x: px(xs[c]), w: px(c + 1 < n ? xs[c + 1] : t1) - px(xs[c]), weights: w.weights }));
    // year ticks along the bottom, thinned so the labels never touch
    const years: { x: number; label: string }[] = [];
    for (let y = yearOf(t0) + (Date.UTC(yearOf(t0), 0, 1) / 1000 >= t0 ? 0 : 1); ; y++) {
      const t = Date.UTC(y, 0, 1) / 1000;
      if (t > t1) break;
      years.push({ x: px(t), label: String(y) });
    }
    const stride = Math.max(1, Math.ceil(years.length / Math.max(1, Math.floor(plotW / 48))));
    return { grid, shown: years.filter((_, i) => i % stride === 0) };
  }, [built, r.weights, n, plotW]);

  if (!built || !geo) {
    return (
      <section className="panel" aria-labelledby="h-w">
        <header><h2 id="h-w">Weights over time</h2></header>
        <Empty>No rebalance weights were recorded for this run.</Empty>
      </section>
    );
  }

  const { names, max, equal } = built;
  const { grid, shown } = geo;
  const plotH = names.length * ROW_H;
  const overflow = plotW + 4 > boxW + 1;
  const atEnd = scrollX + boxW >= plotW + 4 - 2;

  const cellAt = (row: number, col: number) => {
    const t = names[row];
    return { ticker: t, date: r.weights[col].date, weight: r.weights[col].weights[t] ?? 0 };
  };

  function onMove(e: React.MouseEvent<SVGSVGElement>) {
    const box = e.currentTarget.getBoundingClientRect();
    const mx = e.clientX - box.left;
    const my = e.clientY - box.top;
    const row = Math.floor(my / ROW_H);
    if (row < 0 || row >= names.length || mx < 0 || mx > plotW) { setActive(null); return; }
    let lo = 0, hi = n - 1;
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (grid[mid].x <= mx) lo = mid; else hi = mid - 1; }
    setKbd(false);
    setActive((a) => (a && a.row === row && a.col === lo ? a : { row, col: lo }));
  }

  function onKey(e: React.KeyboardEvent) {
    const d: Record<string, [number, number]> = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] };
    if (e.key === "Escape") { setActive(null); return; }
    const m = d[e.key];
    if (!m) return;
    e.preventDefault();
    setKbd(true);
    // first arrow press only announces the top-left cell; the next ones move
    const next = active
      ? { row: Math.min(names.length - 1, Math.max(0, active.row + m[0])), col: Math.min(n - 1, Math.max(0, active.col + m[1])) }
      : { row: 0, col: 0 };
    setActive(next);
    const sc = scroller.current;
    if (sc) {
      const g = grid[next.col];
      if (g.x < sc.scrollLeft) sc.scrollLeft = g.x;
      else if (g.x + g.w > sc.scrollLeft + sc.clientWidth) sc.scrollLeft = g.x + g.w - sc.clientWidth;
    }
  }

  const tip = active ? cellAt(active.row, active.col) : null;
  let tipStyle: React.CSSProperties | undefined;
  let tipBelow = false;
  if (active && tip) {
    const g = grid[active.col];
    const sc = scroller.current;
    const view = sc?.clientWidth ?? plotW;
    const left = LABEL_W + g.x + g.w / 2 - (sc?.scrollLeft ?? 0);
    const clamped = Math.min(Math.max(left, LABEL_W + TIP_HALF), LABEL_W + view - TIP_HALF);
    tipBelow = active.row * ROW_H < 36; // no room above without covering the section heading
    tipStyle = { left: Math.max(TIP_HALF, clamped), top: tipBelow ? (active.row + 1) * ROW_H : active.row * ROW_H };
  }

  const heldText = `held, ${fmtWeight(max)} each`;

  return (
    <section className="panel" aria-labelledby="h-w">
      <header>
        <h2 id="h-w">Weights over time</h2>
        <span className="muted">
          {equal ? "each row is a ticker, each column a rebalance; filled means held" : "each row is a ticker, each column a rebalance; darker means a larger weight"}
        </span>
      </header>
      <div
        className="wmatrix" ref={wrap} tabIndex={0} role="group"
        aria-label={`Holdings matrix: ${names.length} tickers by ${n} rebalance dates. Use the arrow keys to read each weight; the final weights are also in the positions table below.`}
        onKeyDown={onKey} onBlur={() => setActive(null)} onMouseLeave={() => { if (!kbd) setActive(null); }}
      >
        <svg className="wm-labels" width={LABEL_W} height={plotH + AXIS_H} aria-hidden="true">
          {names.map((t, i) => (
            <text key={t} x={LABEL_W - 8} y={i * ROW_H + ROW_H / 2} textAnchor="end" dominantBaseline="central" className={active?.row === i ? "on" : undefined}>{t}</text>
          ))}
        </svg>
        <div className={"wm-view" + (overflow && !atEnd ? " wm-more" : "")}>
          <div className="wm-scroll" ref={scroller} onScroll={(e) => { setScrollX(e.currentTarget.scrollLeft); if (active) setActive({ ...active }); }}>
            <svg width={plotW + 4} height={plotH + AXIS_H} onMouseMove={onMove} aria-hidden="true">
              <WCells names={names} grid={grid} max={max} equal={equal} />
              <line x1={0} x2={plotW} y1={plotH + 0.5} y2={plotH + 0.5} className="wm-axis" />
              {shown.map((y) => (
                <g key={y.label}>
                  <line x1={y.x} x2={y.x} y1={plotH} y2={plotH + 5} className="wm-axis" />
                  <text x={y.x} y={plotH + 17} textAnchor={y.x < 16 ? "start" : y.x > plotW - 16 ? "end" : "middle"} className="wm-tick">{y.label}</text>
                </g>
              ))}
              {active && (
                <rect x={grid[active.col].x - 0.5} y={active.row * ROW_H + 0.5} width={Math.max(grid[active.col].w, 1) + 1} height={ROW_H - 1} className="wm-cursor" />
              )}
            </svg>
          </div>
        </div>
        {tip && tipStyle && (
          <div className={"wm-tip" + (tipBelow ? " below" : "")} style={tipStyle} role="status">
            <strong>{tip.ticker}</strong> {fmtDate(tip.date)}<br />{tip.weight < 0.0005 ? "not held" : fmtWeight(tip.weight)}
          </div>
        )}
      </div>
      {equal ? (
        <div className="wm-key" aria-label={`Colour key: filled means held at ${fmtWeight(max)} each, empty means not held`}>
          <span className="wm-sw" style={{ background: RAMP[RAMP.length - 1], marginLeft: 0 }} />
          <span>{heldText}</span>
          <span className="wm-sw wm-sw-0" />
          <span>not held</span>
        </div>
      ) : (
        <div className="wm-key" aria-label={`Colour key: empty means not held, darkest means ${fmtWeight(max)}`}>
          <span>0%</span>
          <span className="wm-sw wm-sw-0" />
          {RAMP.map((c) => <span key={c} className="wm-sw" style={{ background: c }} />)}
          <span>{fmtWeight(max)}</span>
        </div>
      )}
      <p className="chartnote">Empty cells are not held; the rest of the portfolio is cash. Exact final weights are in the positions table below.</p>
    </section>
  );
}

/* ---------- final positions ---------- */
function Positions({ r }: { r: BacktestResult }) {
  return (
    <section className="panel" aria-labelledby="h-pos">
      <header><h2 id="h-pos">Final positions</h2><span className="muted">on {fmtDate(r.dates[r.dates.length - 1])}</span></header>
      <DataTable
        caption="Final positions"
        rows={r.positions}
        rowKey={(p) => p.ticker}
        defaultSort={{ key: "w", dir: "desc" }}
        empty={<Empty>The portfolio held no positions at the end (fully in cash).</Empty>}
        cols={[
          { key: "t", header: "Ticker", render: (p) => <strong className="mono">{p.ticker}</strong>, sort: (p) => p.ticker },
          { key: "s", header: "Shares", align: "right", render: (p) => fmtNum(p.shares, 2), sort: (p) => p.shares },
          { key: "p", header: "Price", align: "right", render: (p) => fmtMoney(p.price, 2), sort: (p) => p.price },
          { key: "v", header: "Value", align: "right", render: (p) => fmtMoney(p.value, 0), sort: (p) => p.value },
          { key: "w", header: "Weight", align: "right", render: (p) => fmtPct(p.weight, 1), sort: (p) => p.weight },
        ]}
      />
    </section>
  );
}

/* ---------- trade log ---------- */
function TradeLog({ trades }: { trades: Trade[] }) {
  const [ticker, setTicker] = useState("");
  const [side, setSide] = useState("");
  const tickers = useMemo(() => [...new Set(trades.map((t) => t.ticker))].sort(), [trades]);
  const sides = useMemo(() => [...new Set(trades.map((t) => t.side))].sort(), [trades]);
  const rows = useMemo(() => trades.filter((t) => (!ticker || t.ticker === ticker) && (!side || t.side === side)), [trades, ticker, side]);
  return (
    <section className="panel" aria-labelledby="h-tr">
      <header><h2 id="h-tr">Trade log</h2><span className="muted">{rows.length} of {trades.length} trades</span></header>
      {trades.length === 0 ? <Empty>No trades were executed in this run.</Empty> : (
        <>
          <div className="filters">
            <div className="field"><label htmlFor="tf">Ticker</label>
              <select id="tf" value={ticker} onChange={(e) => setTicker(e.target.value)}>
                <option value="">All tickers</option>{tickers.map((t) => <option key={t}>{t}</option>)}
              </select></div>
            <div className="field"><label htmlFor="sf">Side</label>
              <select id="sf" value={side} onChange={(e) => setSide(e.target.value)}>
                <option value="">Both sides</option>{sides.map((t) => <option key={t}>{t}</option>)}
              </select></div>
            {(ticker || side) && <button type="button" className="btn btn-sm" onClick={() => { setTicker(""); setSide(""); }}>Clear filters</button>}
          </div>
          <DataTable
            caption="Trade log"
            rows={rows}
            pageSize={25}
            defaultSort={{ key: "d", dir: "asc" }}
            rowKey={(t, i) => `${t.date}-${t.ticker}-${i}`}
            empty={<Empty>No trades match these filters.</Empty>}
            cols={[
              { key: "d", header: "Date", render: (t) => fmtDate(t.date), sort: (t) => t.date },
              { key: "t", header: "Ticker", render: (t) => <strong className="mono">{t.ticker}</strong>, sort: (t) => t.ticker },
              { key: "s", header: "Side", render: (t) => <span className={`act act-${t.side.toLowerCase()}`}>{t.side}</span>, sort: (t) => t.side },
              { key: "sh", header: "Shares", align: "right", render: (t) => fmtNum(t.shares, 2), sort: (t) => t.shares },
              { key: "p", header: "Price", align: "right", render: (t) => fmtMoney(t.price, 2), sort: (t) => t.price },
              { key: "n", header: "Notional", align: "right", render: (t) => fmtMoney(t.notional, 0), sort: (t) => t.notional },
              { key: "c", header: "Cost", align: "right", render: (t) => fmtMoney(t.cost, 2), sort: (t) => t.cost },
            ]}
          />
        </>
      )}
    </section>
  );
}

/* ---------- model panel ---------- */
function ModelPanel({ r }: { r: BacktestResult }) {
  const m = r.model!;
  const x = useMemo(() => m.ic_by_month.map((p) => toUnix(p.date)), [m]);
  const s = useMemo<ChartSeries[]>(() => [{ label: "IC", values: m.ic_by_month.map((p) => p.ic), color: "c-accent", bars: true }], [m]);
  return (
    <section className="panel" aria-labelledby="h-model">
      <header><h2 id="h-model">Model: out-of-sample information coefficient</h2></header>
      <dl className="strip strip-auto" style={{ maxWidth: 520, marginBottom: 10 }}>
        <div><dt>Mean IC</dt><dd><span className="big"><Signed v={m.mean_ic} text={fmtSigned(m.mean_ic, 3)} /></span></dd></div>
        <div><dt>Months scored</dt><dd><span className="big">{fmtInt(m.ic_by_month.length)}</span></dd></div>
        <div><dt>Training months</dt><dd><span className="big">{fmtInt(m.n_train_months)}</span></dd></div>
      </dl>
      <Chart x={x} series={s} yFmt={icAxis} height={200} ariaLabel={`Monthly out-of-sample information coefficient, mean ${fmtSigned(m.mean_ic, 3)}.`} />
      <p className="chartnote">IC measures how well the model's predicted returns ordered the realised returns of the following month. Near zero means little predictive skill; it is computed only on months the model had not trained on.</p>
    </section>
  );
}

/* ---------- analyst ---------- */
function Analyst({ r }: { r: BacktestResult }) {
  const dates = r.weights.map((w) => w.date);
  const [date, setDate] = useState(dates[dates.length - 1] ?? "");
  const idx = dates.indexOf(date);
  const ex = useAsync(() => api.explain(String(r.id), date || undefined), [r.id, date]);
  return (
    <section className="panel" aria-labelledby="h-an">
      <header>
        <h2 id="h-an">Analyst</h2><span className="muted">why each decision was made</span>
      </header>
      <div className="filters">
        <div className="field" style={{ width: 200 }}>
          <label htmlFor="ad">Rebalance date</label>
          <select id="ad" value={date} onChange={(e) => setDate(e.target.value)} disabled={dates.length === 0}>
            {dates.length === 0 && <option value="">latest</option>}
            {dates.map((d) => <option key={d} value={d}>{fmtDate(d)}</option>)}
          </select>
        </div>
        <button type="button" className="btn btn-sm" disabled={idx <= 0} onClick={() => setDate(dates[idx - 1])}>Earlier</button>
        <button type="button" className="btn btn-sm" disabled={idx < 0 || idx >= dates.length - 1} onClick={() => setDate(dates[idx + 1])}>Later</button>
      </div>
      {ex.error ? <ErrorState error={ex.error} onRetry={ex.reload} what="Explanation" />
        : ex.loading || !ex.data ? <Loading what="Loading explanation" /> : (
          <>
            <p><strong>Decided {fmtDate(ex.data.date)}</strong>{ex.data.executed_on && <>, executed at the open of {fmtDate(ex.data.executed_on)}</>}.</p>
            {ex.data.summary && <p>{ex.data.summary}</p>}
            {ex.data.narration?.text ? (
              <div className="narration">
                <span className="tag tag-estimated" title={`Generated by ${ex.data.narration.model ?? "an LLM"} from the facts below. It is not a computed number.`}>estimated · LLM narration</span>
                <p style={{ margin: "6px 0 0" }}>{ex.data.narration.text}</p>
                {ex.data.narration.model && <p className="chartnote">Model: {ex.data.narration.model}</p>}
              </div>
            ) : (
              <p className="chartnote">LLM narration is off because no Anthropic key is configured. The reasons below are computed deterministically from the signals. <Link to="/settings">How to enable it</Link>.</p>
            )}
            {ex.data.decisions.length === 0 ? <Empty>No decisions were recorded for this date.</Empty>
              : <Decisions rows={ex.data.decisions} />}
            {ex.data.disclaimer && <p className="chartnote">{ex.data.disclaimer}</p>}
          </>
        )}
    </section>
  );
}

function Decisions({ rows }: { rows: Decision[] }) {
  const order: Record<string, number> = { buy: 0, sell: 1, hold: 2, skip: 3 };
  return (
    <DataTable<Decision>
      caption="Decisions at this rebalance"
      rows={rows}
      rowKey={(d) => d.ticker}
      defaultSort={{ key: "a", dir: "asc" }}
      cols={[
        { key: "t", header: "Ticker", sort: (d) => d.ticker, render: (d) => <strong className="mono">{d.ticker}</strong> },
        { key: "a", header: "Action", sort: (d) => order[d.action] ?? 9, render: (d) => <span className={`act act-${d.action}`}>{d.action}</span> },
        { key: "w", header: "Weight", align: "right", sort: (d) => d.weight_after, title: "Weight before to weight after", render: (d) => `${fmtPct(d.weight_before, 1)} \u2192 ${fmtPct(d.weight_after, 1)}` },
        { key: "r", header: "Reason", render: (d) => <span className="wraptext">{d.reason}</span> },
        {
          key: "s", header: "Signals",
          render: (d) => <span className="wraptext mono sigs">{Object.entries(d.signals ?? {}).map(([k, v]) => `${k} ${typeof v === "number" ? Number(v.toPrecision(6)) : v ?? "\u2014"}`).join(" \u00B7 ")}</span>,
        },
        {
          key: "src", header: "Sources",
          render: (d) => (
            <span className="wraptext">
              {(d.sources ?? []).map((s, i) => (
                <span key={i} className="srcitem">
                  {s.url ? <a href={s.url} target="_blank" rel="noopener noreferrer" title={s.detail ?? undefined}>{s.name}<span className="sr-only"> (opens in a new tab)</span></a> : s.name}
                </span>
              ))}
            </span>
          ),
        },
      ]}
    />
  );
}
