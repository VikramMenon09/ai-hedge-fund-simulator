import { useMemo, useState, type FormEvent } from "react";
import { api, ApiError } from "../api/client";
import type { Fact, MacroSummary, UniverseRow } from "../api/types";
import { useAsync, useDocumentTitle } from "../lib/hooks";
import { useIngest } from "../lib/useIngest";
import { fmtCompact, fmtDate, fmtDateTime, fmtInt, fmtNum, titleCase, toUnix } from "../lib/format";
import { Chart, type ChartSeries } from "../components/Chart";
import { DataTable } from "../components/DataTable";
import { Empty, ErrorState, Loading, Section } from "../components/States";
import { LabelTag } from "../components/LabelTag";
import { IngestProgress } from "../components/IngestPanel";
import { KV } from "../components/KV";

const priceAxis = (v: number) => v.toFixed(0);
const plainAxis = (v: number) => String(+v.toFixed(2));

export default function DataPage() {
  useDocumentTitle("Data");
  const universe = useAsync(() => api.universe(), []);
  const macro = useAsync(() => api.macroList(), []);
  const sources = useAsync(() => api.sources(), []);
  const ingest = useIngest(() => { universe.reload(); macro.reload(); sources.reload(); });

  return (
    <>
      <div className="pagehead"><h1>Data</h1></div>
      <p className="lede">What the simulator has downloaded, where it came from and when. Prices are daily and adjusted for splits and dividends. Filings are only usable after their filed date.</p>
      <nav className="sectionnav" aria-label="On this page">
        <a href="#universe">Universe</a><a href="#ticker">Ticker detail</a><a href="#macro">Macro</a><a href="#quality">Data quality</a><a href="#sources">Sources</a>
      </nav>

      <section className="panel" id="universe" aria-labelledby="h-uni">
        <header>
          <h2 id="h-uni">Universe</h2>
          <span className="grow" />
          <button type="button" className="btn btn-sm" disabled={ingest.starting || ingest.status?.running || !!ingest.error} onClick={() => void ingest.start()}>
            {ingest.status?.running ? "Refreshing…" : "Refresh all data"}
          </button>
        </header>
        <AddTicker onAdded={() => { universe.reload(); }} />
        {ingest.status && (ingest.status.running || (ingest.status.steps?.length ?? 0) > 0) && <IngestProgress status={ingest.status} />}
        <Section state={universe} what="Universe">
          {(rows) => rows.length === 0 ? <Empty>The universe is empty. Fetch data from the Overview page, or add a ticker above.</Empty> : (
            <DataTable<UniverseRow>
              caption="Universe: tickers, coverage and labels"
              rows={rows}
              rowKey={(r) => r.ticker}
              defaultSort={{ key: "t", dir: "asc" }}
              cols={[
                { key: "t", header: "Ticker", sort: (r) => r.ticker, render: (r) => <strong className="mono">{r.ticker}</strong> },
                { key: "n", header: "Name", sort: (r) => r.name, render: (r) => <>{r.name ?? ""}{r.is_benchmark && <> <span className="tag tag-kind">benchmark</span></>}</> },
                { key: "s", header: "Sector", sort: (r) => r.sector, render: (r) => r.sector ?? "" },
                { key: "f", header: "First bar", sort: (r) => r.first_date, render: (r) => fmtDate(r.first_date) },
                { key: "l", header: "Last bar", sort: (r) => r.last_date, render: (r) => fmtDate(r.last_date) },
                { key: "b", header: "Bars", align: "right", sort: (r) => r.bars, render: (r) => fmtInt(r.bars) },
                { key: "cik", header: "CIK", render: (r) => r.cik ?? "—" },
                { key: "lab", header: "Label", render: (r) => <LabelTag label={r.label} source={r.source} /> },
                { key: "src", header: "Source", render: (r) => r.source?.url ? <a href={r.source.url} target="_blank" rel="noopener noreferrer">{r.source.name}</a> : (r.source?.name ?? "—") },
              ]}
            />
          )}
        </Section>
      </section>

      <TickerDetail universe={universe.data ?? []} loading={universe.loading} />
      <MacroSection state={macro} />

      <section className="panel" id="quality" aria-labelledby="h-q">
        <header><h2 id="h-q">Data-quality report</h2><span className="muted">from the latest ingestion</span></header>
        {ingest.error ? <ErrorState error={ingest.error} onRetry={() => void ingest.refresh()} what="Ingestion status" />
          : !ingest.status ? <Loading what="Loading quality report" />
            : !ingest.status.quality || Object.keys(ingest.status.quality).length === 0
              ? <Empty>No quality report yet. It is produced when an ingestion finishes.</Empty>
              : <Quality q={ingest.status.quality} />}
      </section>

      <section className="panel" id="sources" aria-labelledby="h-s">
        <header><h2 id="h-s">Source status</h2></header>
        <Section state={sources} what="Source status">
          {(rows) => (
            <DataTable
              caption="Source status"
              rows={rows}
              rowKey={(s) => s.name}
              cols={[
                { key: "n", header: "Source", render: (s) => s.url ? <a href={s.url} target="_blank" rel="noopener noreferrer">{s.name}</a> : s.name },
                { key: "k", header: "Kind", render: (s) => s.kind ?? "" },
                { key: "st", header: "Status", render: (s) => s.status },
                { key: "l", header: "Label", render: (s) => <LabelTag label={s.label} source={{ name: s.name, url: s.url, retrieved_at: s.last_success }} /> },
                { key: "ok", header: "Last success", render: (s) => fmtDateTime(s.last_success) },
                { key: "er", header: "Last error", render: (s) => <span className="wraptext">{s.last_error ?? "—"}</span> },
                { key: "no", header: "Note", render: (s) => <span className="wraptext">{s.note ?? ""}</span> },
              ]}
            />
          )}
        </Section>
      </section>
    </>
  );
}

function AddTicker({ onAdded }: { onAdded: () => void }) {
  const [t, setT] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error>();
  const [ok, setOk] = useState<string>();
  async function submit(e: FormEvent) {
    e.preventDefault();
    const tk = t.trim().toUpperCase();
    if (!tk) { setErr(new Error("Enter a ticker symbol")); return; }
    setBusy(true); setErr(undefined); setOk(undefined);
    try { await api.addTicker(tk); setOk(`Added ${tk}.`); setT(""); onAdded(); } catch (e2) { setErr(e2 as Error); } finally { setBusy(false); }
  }
  return (
    <form onSubmit={submit} className="filters" noValidate>
      <div className="field">
        <label htmlFor="addt">Add a ticker</label>
        <input id="addt" type="text" value={t} onChange={(e) => setT(e.target.value)} placeholder="e.g. NVDA" maxLength={12} autoComplete="off" autoCapitalize="characters" aria-invalid={!!err} />
      </div>
      <button type="submit" className="btn btn-sm" disabled={busy}>{busy ? "Validating and ingesting…" : "Add ticker"}</button>
      <div role="status" aria-live="polite">
        {ok && <span className="pos">{ok}</span>}
        {err && (err instanceof ApiError && err.network ? <ErrorState error={err} /> : <span className="ferr" style={{ color: "var(--c-neg)", fontWeight: 600 }}>{err.message}</span>)}
      </div>
    </form>
  );
}

function TickerDetail({ universe, loading }: { universe: UniverseRow[]; loading: boolean }) {
  const [sel, setSel] = useState("");
  const ticker = sel || universe.find((u) => (u.bars ?? 0) > 0 && !u.is_benchmark)?.ticker || universe[0]?.ticker || "";
  const prices = useAsync(() => (ticker ? api.prices(ticker) : Promise.resolve(undefined)), [ticker]);
  const fund = useAsync(() => (ticker ? api.fundamentals(ticker) : Promise.resolve(undefined)), [ticker]);
  const [metric, setMetric] = useState("");

  const x = useMemo(() => prices.data?.rows.map((r) => toUnix(r.date)) ?? [], [prices.data]);
  const series = useMemo<ChartSeries[]>(() => prices.data ? [
    { label: "Adj. close", values: prices.data.rows.map((r) => r.adj_close), color: "c-accent" },
    { label: "Close", values: prices.data.rows.map((r) => r.close), color: "c-bench", dash: [4, 3], width: 1 },
  ] : [], [prices.data]);
  const metrics = useMemo(() => [...new Set(fund.data?.facts.map((f) => f.metric) ?? [])].sort(), [fund.data]);
  const facts = useMemo(() => (fund.data?.facts ?? []).filter((f) => !metric || f.metric === metric), [fund.data, metric]);

  return (
    <section className="panel" id="ticker" aria-labelledby="h-t">
      <header><h2 id="h-t">Ticker detail</h2></header>
      {loading && universe.length === 0 ? <Loading /> : universe.length === 0 ? <Empty>No tickers yet.</Empty> : (
        <>
          <div className="filters">
            <div className="field"><label htmlFor="tsel">Ticker</label>
              <select id="tsel" value={ticker} onChange={(e) => { setSel(e.target.value); setMetric(""); }}>
                {universe.map((u) => <option key={u.ticker} value={u.ticker}>{u.ticker}</option>)}
              </select></div>
          </div>
          <div className="stack">
            <div style={{ minWidth: 0 }}>
              <h3>Daily prices <LabelTag label={prices.data?.label} source={prices.data?.source} /></h3>
              <Section state={prices} what="Prices">
                {(p) => p && (p.rows.length === 0 ? <Empty>No price bars for {ticker}.</Empty> : (
                  <>
                    <Chart x={x} series={series} yFmt={priceAxis} height={260} ariaLabel={`Daily price of ${ticker}, ${fmtDate(p.rows[0].date)} to ${fmtDate(p.rows[p.rows.length - 1].date)}.`} />
                    <p className="chartnote">{fmtInt(p.rows.length)} bars. Adjusted close includes splits and dividends; backtests use the adjusted series.</p>
                  </>
                ))}
              </Section>
            </div>
            <div style={{ minWidth: 0 }}>
              <h3>Fundamentals (SEC filings) <LabelTag label={fund.data?.label} source={fund.data?.source} /></h3>
              <Section state={fund} what="Fundamentals">
                {(f) => f && (f.facts.length === 0 ? <Empty>No filings data for {ticker}. Strategies that use filings cannot rank it.</Empty> : (
                  <>
                    <div className="filters">
                      <div className="field"><label htmlFor="mf">Metric</label>
                        <select id="mf" value={metric} onChange={(e) => setMetric(e.target.value)}>
                          <option value="">All metrics</option>{metrics.map((m) => <option key={m} value={m}>{titleCase(m)}</option>)}
                        </select></div>
                    </div>
                    <DataTable<Fact>
                      caption={`Fundamental facts for ${ticker}`}
                      rows={facts}
                      pageSize={12}
                      rowKey={(r, i) => `${r.metric}-${r.period_end}-${r.accession}-${i}`}
                      defaultSort={{ key: "filed", dir: "desc" }}
                      cols={[
                        { key: "m", header: "Metric", sort: (r) => r.metric, render: (r) => titleCase(r.metric) },
                        { key: "pe", header: "Period end", sort: (r) => r.period_end, render: (r) => fmtDate(r.period_end) },
                        { key: "fp", header: "Period", render: (r) => `${r.fiscal_year ?? ""} ${r.fiscal_period ?? ""}`.trim() || "—" },
                        { key: "filed", header: "Filed", sort: (r) => r.filed, title: "Usable in a backtest only after this date", render: (r) => fmtDate(r.filed) },
                        { key: "v", header: "Value", align: "right", sort: (r) => r.value, render: (r) => (r.metric.includes("eps") ? fmtNum(r.value, 2) : fmtCompact(r.value)) + (r.unit ? ` ${r.unit}` : "") },
                        { key: "form", header: "Form", render: (r) => r.form ?? "" },
                        { key: "link", header: "Filing", render: (r) => r.url ? <a href={r.url} target="_blank" rel="noopener noreferrer">{r.accession ?? "open"}<span className="sr-only"> (opens in a new tab)</span></a> : "—" },
                      ]}
                    />
                  </>
                ))}
              </Section>
            </div>
          </div>
        </>
      )}
    </section>
  );
}

function MacroSection({ state }: { state: ReturnType<typeof useAsync<MacroSummary[]>> }) {
  const [sel, setSel] = useState("");
  const list = state.data ?? [];
  const id = sel || list[0]?.id || "";
  const series = useAsync(() => (id ? api.macro(id) : Promise.resolve(undefined)), [id]);
  const rows = (series.data?.rows ?? []).filter((r) => r.value !== null);
  const x = useMemo(() => rows.map((r) => toUnix(r.date)), [series.data]); // eslint-disable-line react-hooks/exhaustive-deps
  const cs = useMemo<ChartSeries[]>(() => [{ label: id, values: rows.map((r) => r.value), color: "c-accent" }], [series.data, id]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <section className="panel" id="macro" aria-labelledby="h-m">
      <header><h2 id="h-m">Macro series</h2><span className="muted">FRED, usable from the day after each observation</span></header>
      <Section state={state} what="Macro series">
        {(l) => l.length === 0 ? <Empty>No macro series loaded yet.</Empty> : (
          <div className="stack">
            <DataTable<MacroSummary>
              caption="Macro series"
              rows={l}
              rowKey={(m) => m.id}
              rowClass={(m) => (m.id === id ? "selected" : undefined)}
              cols={[
                { key: "id", header: "Series", sort: (m) => m.id, render: (m) => <button type="button" className="btn btn-sm" aria-pressed={m.id === id} onClick={() => setSel(m.id)}>{m.id}</button> },
                { key: "t", header: "Title", render: (m) => <span className="wraptext">{m.title}</span> },
                { key: "u", header: "Units", render: (m) => m.units ?? "" },
                { key: "r", header: "Range", render: (m) => `${fmtDate(m.first_date)} → ${fmtDate(m.last_date)}` },
                { key: "lv", header: "Last", align: "right", render: (m) => fmtNum(m.last_value, 2) },
                { key: "lab", header: "Label", render: (m) => <LabelTag label={m.label} source={m.source} /> },
              ]}
            />
            <div style={{ minWidth: 0 }}>
              <h3>{series.data?.title ?? id} <LabelTag label={series.data?.label} source={series.data?.source} /></h3>
              <Section state={series} what="Macro series data">
                {(s) => s && (rows.length === 0 ? <Empty>No observations.</Empty> : (
                  <Chart x={x} series={cs} yFmt={plainAxis} height={240} ariaLabel={`${s.title ?? id} over time, ${fmtDate(rows[0].date)} to ${fmtDate(rows[rows.length - 1].date)}.`} />
                ))}
              </Section>
            </div>
          </div>
        )}
      </Section>
    </section>
  );
}

interface QRow { ticker: string; bars: number; first_date: string; last_date: string; missing_bars_vs_benchmark: number; duplicate_dates: number; dropped_null_bars: number; non_positive_prices: number; stale: boolean }

function Quality({ q }: { q: Record<string, unknown> }) {
  const { tickers, ...rest } = q as { tickers?: QRow[] } & Record<string, unknown>;
  return (
    <>
      <div className="subpanel" style={{ marginBottom: 12 }}><KV value={rest} /></div>
      {Array.isArray(tickers) && tickers.length > 0 && (
        <DataTable<QRow>
          caption="Per-ticker data quality"
          rows={tickers}
          rowKey={(r) => r.ticker}
          pageSize={12}
          cols={[
            { key: "t", header: "Ticker", sort: (r) => r.ticker, render: (r) => <strong className="mono">{r.ticker}</strong> },
            { key: "b", header: "Bars", align: "right", sort: (r) => r.bars, render: (r) => fmtInt(r.bars) },
            { key: "f", header: "First", render: (r) => fmtDate(r.first_date) },
            { key: "l", header: "Last", render: (r) => fmtDate(r.last_date) },
            { key: "m", header: "Missing vs benchmark", align: "right", sort: (r) => r.missing_bars_vs_benchmark, render: (r) => fmtInt(r.missing_bars_vs_benchmark) },
            { key: "d", header: "Duplicates", align: "right", render: (r) => fmtInt(r.duplicate_dates) },
            { key: "n", header: "Null bars dropped", align: "right", render: (r) => fmtInt(r.dropped_null_bars) },
            { key: "p", header: "Bad prices", align: "right", render: (r) => fmtInt(r.non_positive_prices) },
            { key: "s", header: "Stale", render: (r) => (r.stale ? "stale" : "fresh") },
          ]}
        />
      )}
    </>
  );
}
