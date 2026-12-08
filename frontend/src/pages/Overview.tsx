import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { useAsync, useDocumentTitle } from "../lib/hooks";
import { useIngest } from "../lib/useIngest";
import { Section, ErrorState, Loading } from "../components/States";
import { LabelTag } from "../components/LabelTag";
import { Disclaimer } from "../components/Disclaimer";
import { DataTable } from "../components/DataTable";
import { IngestProgress } from "../components/IngestPanel";
import { fmtDate, fmtDateTime, fmtInt } from "../lib/format";

export default function Overview() {
  useDocumentTitle("Overview");
  const health = useAsync(() => api.health(), []);
  const sources = useAsync(() => api.sources(), []);
  const ingest = useIngest(() => { health.reload(); sources.reload(); });
  const hasData = (health.data?.data?.tickers_with_prices ?? 0) > 0;
  const down = health.error instanceof ApiError && health.error.network;

  const intro = (
    <>
      <div className="pagehead"><h1>AI Hedge Fund Simulator</h1></div>
      <p className="lede">
        A local tool for running strategy backtests over real historical prices, SEC filings and macro series, and
        for reading why each trade happened. Nine strategies, next-day execution, transaction costs and a
        benchmark. Every dataset and result carries a label and a source.
      </p>
      <Disclaimer />
    </>
  );

  if (down) {
    return (
      <>
        {intro}
        <section className="panel" aria-labelledby="h-data">
          <header><h2 id="h-data">Data status</h2></header>
          <ErrorState error={health.error} onRetry={() => { health.reload(); sources.reload(); void ingest.refresh(); }} />
        </section>
      </>
    );
  }

  return (
    <>
      {intro}

      <section className="panel" aria-labelledby="h-data">
        <header><h2 id="h-data">Data status</h2></header>
        <Section state={health} what="Backend health">
          {(h) => (
            <>
              <dl className="strip strip-auto" aria-label="Data status">
                <div><dt>Tickers with prices</dt><dd><span className="big">{fmtInt(h.data?.tickers_with_prices)}</span></dd></div>
                <div><dt>Last price date</dt><dd><span className="big">{fmtDate(h.data?.last_price_date)}</span></dd></div>
                <div><dt>Tickers with filings</dt><dd><span className="big">{fmtInt(h.data?.fundamentals_tickers)}</span></dd></div>
                <div><dt>Macro series</dt><dd><span className="big">{fmtInt(h.data?.macro_series)}</span></dd></div>
                <div><dt>Database</dt><dd><span className="big">{h.db ?? "—"}</span></dd></div>
              </dl>
              {hasData ? (
                <div className="btnrow" style={{ marginTop: 12 }}>
                  <Link to="/backtest" className="btn btn-primary">Run your first backtest</Link>
                  <Link to="/data" className="btn">Browse data</Link>
                </div>
              ) : (
                <div className="notice" role="note">
                  <strong>No price data yet.</strong> Backtests need data first. Fetching downloads daily prices from Yahoo
                  (unofficial source), filings from SEC EDGAR and series from FRED. It can take a few minutes.
                </div>
              )}
            </>
          )}
        </Section>
      </section>

      <section className="panel" aria-labelledby="h-ingest">
        <header>
          <h2 id="h-ingest">{hasData ? "Ingestion" : "First run: fetch data"}</h2>
          <span className="grow" />
          <button type="button" className="btn btn-primary" disabled={ingest.starting || ingest.status?.running || !!ingest.error} onClick={() => void ingest.start()}>
            {ingest.status?.running ? "Fetching…" : hasData ? "Refresh all data" : "Fetch data"}
          </button>
        </header>
        {ingest.error ? <ErrorState error={ingest.error} onRetry={() => void ingest.refresh()} what="Ingestion status" />
          : !ingest.status ? <Loading what="Loading ingestion status" /> : <IngestProgress status={ingest.status} />}
      </section>

      <section className="panel" aria-labelledby="h-src">
        <header><h2 id="h-src">Sources</h2></header>
        <Section state={sources} what="Source status">
          {(rows) => (
            <DataTable
              caption="Data sources and their status"
              rows={rows}
              rowKey={(s) => s.name}
              cols={[
                { key: "name", header: "Source", render: (s) => s.url ? <a href={s.url} target="_blank" rel="noopener noreferrer">{s.name}</a> : s.name },
                { key: "kind", header: "Kind", render: (s) => s.kind ?? "" },
                { key: "status", header: "Status", render: (s) => s.status },
                { key: "label", header: "Label", render: (s) => <LabelTag label={s.label} source={{ name: s.name, url: s.url, retrieved_at: s.last_success }} /> },
                { key: "ok", header: "Last success", render: (s) => fmtDateTime(s.last_success) },
                { key: "note", header: "Note", render: (s) => <span className="wraptext">{s.last_error ? `Error: ${s.last_error}. ` : ""}{s.note ?? ""}</span> },
              ]}
            />
          )}
        </Section>
      </section>
    </>
  );
}
