import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { BacktestResult, RunSummary } from "../api/types";
import { useAsync, useDebounced, useDocumentTitle, useStrategyNames } from "../lib/hooks";
import { alignSeries } from "../lib/align";
import { fmtDate, fmtDateTime, fmtNum, fmtPct } from "../lib/format";
import { METRICS } from "../lib/metrics";
import { Chart, type ChartSeries } from "../components/Chart";
import { DataTable } from "../components/DataTable";
import { Empty, ErrorState, Loading, Section } from "../components/States";
import { Signed } from "../components/Signed";

export default function Runs() {
  useDocumentTitle("History");
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const stratName = useStrategyNames();
  const list = useAsync(() => api.runs(dq || undefined), [dq]);
  const [sel, setSel] = useState<(string | number)[]>([]);
  const [confirm, setConfirm] = useState<string | number | null>(null);
  const [delErr, setDelErr] = useState<string>();
  const [deleting, setDeleting] = useState(false);

  async function del(id: string | number) {
    setDeleting(true); setDelErr(undefined);
    try {
      await api.deleteRun(id);
      setSel((s) => s.filter((x) => x !== id));
      setConfirm(null);
      list.reload();
    } catch (e) { setDelErr((e as Error).message); } finally { setDeleting(false); }
  }
  const toggle = (id: string | number) => setSel((s) => (s.includes(id) ? s.filter((x) => x !== id) : s.length >= 2 ? [s[1], id] : [...s, id]));

  return (
    <>
      <div className="pagehead"><h1>History</h1><Link to="/backtest" className="btn btn-primary btn-sm">New backtest</Link></div>
      <p className="lede">Saved runs. Tick two to compare them.</p>
      <div className="filters">
        <div className="field" style={{ width: 280 }}>
          <label htmlFor="rq">Search name or strategy</label>
          <input id="rq" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="momentum" autoComplete="off" />
        </div>
      </div>
      {delErr && <div className="state state-error" role="alert">Delete failed: {delErr}</div>}
      <Section state={list} what="Saved runs">
        {(rows) => rows.length === 0 ? (
          <Empty>
            {dq ? <>No saved runs match “{dq}”.</> : <>No saved runs yet. <Link to="/backtest">Run a backtest</Link> and it will appear here.</>}
          </Empty>
        ) : (
          <DataTable<RunSummary>
            caption="Saved backtest runs"
            rows={rows}
            rowKey={(r) => String(r.id)}
            defaultSort={{ key: "created", dir: "desc" }}
            pageSize={25}
            cols={[
              { key: "cmp", header: "Compare", render: (r) => <input type="checkbox" aria-label={`Select run ${r.name || r.id} for comparison`} checked={sel.includes(r.id)} onChange={() => toggle(r.id)} /> },
              { key: "name", header: "Name", sort: (r) => r.name || String(r.id), render: (r) => <Link to={`/runs/${r.id}`}>{r.name || `Run ${r.id}`}</Link> },
              { key: "strategy", header: "Strategy", sort: (r) => r.strategy, render: (r) => stratName(r.strategy) },
              { key: "created", header: "Saved", sort: (r) => r.created_at, render: (r) => fmtDateTime(r.created_at) },
              { key: "period", header: "Period", sort: (r) => r.start, render: (r) => `${fmtDate(r.start)} → ${fmtDate(r.end)}` },
              { key: "tr", header: "Total return", align: "right", sort: (r) => r.metrics.total_return, render: (r) => <Signed v={r.metrics.total_return} text={fmtPct(r.metrics.total_return, 1, true)} /> },
              { key: "btr", header: "Bench return", align: "right", sort: (r) => r.benchmark_metrics?.total_return, render: (r) => <Signed v={r.benchmark_metrics?.total_return} text={fmtPct(r.benchmark_metrics?.total_return, 1, true)} /> },
              { key: "cagr", header: "CAGR", align: "right", sort: (r) => r.metrics.cagr, render: (r) => fmtPct(r.metrics.cagr, 1, true) },
              { key: "sh", header: "Sharpe", align: "right", sort: (r) => r.metrics.sharpe, render: (r) => fmtNum(r.metrics.sharpe, 2) },
              { key: "dd", header: "Max DD", align: "right", sort: (r) => r.metrics.max_drawdown, render: (r) => fmtPct(r.metrics.max_drawdown, 1, true) },
              {
                key: "del", header: "Delete", render: (r) => confirm === r.id ? (
                  <span className="inline-confirm">
                    <button type="button" className="btn btn-sm btn-danger" disabled={deleting} onClick={() => void del(r.id)}>{deleting ? "Deleting…" : "Confirm delete"}</button>
                    <button type="button" className="btn btn-sm" onClick={() => setConfirm(null)}>Cancel</button>
                  </span>
                ) : <button type="button" className="btn btn-sm" aria-label={`Delete run ${r.name || r.id}`} onClick={() => setConfirm(r.id)}>Delete</button>,
              },
            ]}
          />
        )}
      </Section>
      {sel.length === 1 && <p className="muted" style={{ marginTop: 10 }}>Select one more run to compare.</p>}
      {sel.length === 2 && <Compare a={String(sel[0])} b={String(sel[1])} stratName={stratName} />}
    </>
  );
}

function Compare({ a, b, stratName }: { a: string; b: string; stratName: (id: string) => string }) {
  const ra = useAsync(() => api.run(a), [a]);
  const rb = useAsync(() => api.run(b), [b]);
  const [rebase, setRebase] = useState(true);
  const err = ra.error ?? rb.error;
  return (
    <section className="panel" aria-labelledby="h-cmp">
      <header><h2 id="h-cmp">Compare</h2></header>
      {err ? <ErrorState error={err} onRetry={() => { ra.reload(); rb.reload(); }} what="Loading the runs" />
        : !ra.data || !rb.data ? <Loading what="Loading both runs" />
          : <CompareBody a={ra.data} b={rb.data} rebase={rebase} setRebase={setRebase} stratName={stratName} />}
    </section>
  );
}

function CompareBody({ a, b, rebase, setRebase, stratName }: { a: BacktestResult; b: BacktestResult; rebase: boolean; setRebase: (v: boolean) => void; stratName: (id: string) => string }) {
  const la = a.name || `Run ${a.id}`, lb = b.name || `Run ${b.id}`;
  const built = useMemo(() => {
    const norm = (v: number[]) => (rebase && v[0] ? v.map((e) => (e / v[0]) * 100) : v);
    const al = alignSeries([{ dates: a.dates, values: norm(a.equity) }, { dates: b.dates, values: norm(b.equity) }]);
    const series: ChartSeries[] = [
      { label: la, values: al.values[0], color: "c-accent", width: 2 },
      { label: lb, values: al.values[1], color: "c-s2", width: 2, dash: [6, 3] },
    ];
    return { x: al.x, series };
  }, [a, b, rebase, la, lb]);
  const fmtY = useMemo(() => (rebase ? (v: number) => v.toFixed(0) : (v: number) => "$" + Math.round(v / 1000) + "k"), [rebase]);
  return (
    <>
      <div className="filters">
        <label className="toggle"><input type="checkbox" checked={rebase} onChange={(e) => setRebase(e.target.checked)} /> Rebase both curves to 100 at their start</label>
      </div>
      <Chart x={built.x} series={built.series} yFmt={fmtY} height={300} ariaLabel={`Equity curves of ${la} and ${lb} overlaid.`} />
      <p className="chartnote">Dashed line: {lb}. The two runs may cover different periods; each curve only draws where it has data.</p>
      <div style={{ marginTop: 12 }}>
        <DataTable
          caption="Side-by-side metrics"
          rows={METRICS}
          rowKey={(m) => String(m.key)}
          cols={[
            { key: "m", header: "Metric", render: (m) => m.label },
            { key: "a", header: la, align: "right", render: (m) => { const v = a.metrics[m.key] as number | null | undefined; return m.signed ? <Signed v={v} text={m.fmt(v)} /> : m.fmt(v); } },
            { key: "b", header: lb, align: "right", render: (m) => { const v = b.metrics[m.key] as number | null | undefined; return m.signed ? <Signed v={v} text={m.fmt(v)} /> : m.fmt(v); } },
          ]}
        />
      </div>
      <div style={{ marginTop: 12 }}>
        <DataTable
          caption="Run configuration"
          rows={[
            { k: "Strategy", a: stratName(a.config.strategy), b: stratName(b.config.strategy) },
            { k: "Period", a: `${fmtDate(a.config.start)} → ${fmtDate(a.config.end)}`, b: `${fmtDate(b.config.start)} → ${fmtDate(b.config.end)}` },
            { k: "Tickers", a: String(a.config.tickers.length), b: String(b.config.tickers.length) },
            { k: "Rebalance", a: a.config.rebalance, b: b.config.rebalance },
            { k: "Costs (bps)", a: `${a.config.cost_bps} + ${a.config.slippage_bps}`, b: `${b.config.cost_bps} + ${b.config.slippage_bps}` },
            { k: "Benchmark", a: a.config.benchmark, b: b.config.benchmark },
            { k: "Benchmark total return", a: fmtPct(a.benchmark_metrics?.total_return, 2, true), b: fmtPct(b.benchmark_metrics?.total_return, 2, true) },
          ]}
          rowKey={(r) => r.k}
          cols={[
            { key: "k", header: "Setting", render: (r) => r.k },
            { key: "a", header: la, align: "right", render: (r) => r.a },
            { key: "b", header: lb, align: "right", render: (r) => r.b },
          ]}
        />
      </div>
    </>
  );
}
