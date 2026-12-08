import { useMemo, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { Rebalance, Settings, Strategy, UniverseRow } from "../api/types";
import { useAsync, useDocumentTitle } from "../lib/hooks";
import { ErrorState, Loading } from "../components/States";
import { Help } from "../components/Help";
import { Disclaimer } from "../components/Disclaimer";
import { fmtDate } from "../lib/format";

const MAX_TICKERS = 50;

export default function NewBacktest() {
  useDocumentTitle("New backtest");
  const strategies = useAsync(() => api.strategies(), []);
  const universe = useAsync(() => api.universe(), []);
  const settings = useAsync(() => api.settings(), []);

  const err = strategies.error ?? universe.error ?? settings.error;
  const retry = () => { strategies.reload(); universe.reload(); settings.reload(); };

  return (
    <>
      <div className="pagehead"><h1>New backtest</h1></div>
      <p className="lede">Pick a strategy, a universe and a period. Decisions are made at the close and executed at the next day's open, with costs and slippage.</p>
      {err ? <ErrorState error={err} onRetry={retry} what="Loading the form" />
        : !strategies.data || !universe.data || !settings.data ? <Loading what="Loading strategies and universe" />
          : <Form strategies={strategies.data} universe={universe.data} settings={settings.data} />}
    </>
  );
}

const num = (s: string) => (s.trim() === "" ? NaN : Number(s));

function Form({ strategies, universe, settings }: { strategies: Strategy[]; universe: UniverseRow[]; settings: Settings }) {
  const nav = useNavigate();
  const withData = useMemo(() => universe.filter((u) => (u.bars ?? 0) > 0), [universe]);
  const firstAvail = useMemo(() => withData.map((u) => u.first_date).filter(Boolean).sort().pop() ?? "", [withData]);
  const lastAvail = useMemo(() => withData.map((u) => u.last_date).filter(Boolean).sort().pop() ?? "", [withData]);
  const earliest = useMemo(() => withData.map((u) => u.first_date).filter(Boolean).sort()[0] ?? "", [withData]);

  const [sid, setSid] = useState(strategies[0]?.id ?? "");
  const strat = strategies.find((s) => s.id === sid);
  const [params, setParams] = useState<Record<string, Record<string, string>>>({});
  const pv = (p: { name: string; default: number }) => params[sid]?.[p.name] ?? String(p.default);

  const [picked, setPicked] = useState<Set<string>>(() => new Set(withData.filter((u) => !u.is_benchmark).slice(0, MAX_TICKERS).map((u) => u.ticker)));
  const [q, setQ] = useState("");
  const [start, setStart] = useState(firstAvail);
  const [end, setEnd] = useState(lastAvail);
  const [capital, setCapital] = useState(String(settings.initial_capital));
  const [cost, setCost] = useState(String(settings.cost_bps));
  const [slip, setSlip] = useState(String(settings.slippage_bps));
  const [rebalance, setRebalance] = useState<Rebalance>(settings.rebalance);
  const [benchmark, setBenchmark] = useState(settings.benchmark);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [submitErr, setSubmitErr] = useState<ApiError | Error>();
  const [tried, setTried] = useState(false);

  const filtered = withData.filter((u) => `${u.ticker} ${u.name ?? ""}`.toLowerCase().includes(q.trim().toLowerCase()));

  const errors: Record<string, string> = {};
  strat?.params.forEach((p) => {
    const v = num(pv(p));
    if (!Number.isFinite(v)) errors[`params.${p.name}`] = "Enter a number";
    else if (p.type === "int" && !Number.isInteger(v)) errors[`params.${p.name}`] = "Must be a whole number";
    else if (p.min != null && v < p.min) errors[`params.${p.name}`] = `Minimum is ${p.min}`;
    else if (p.max != null && v > p.max) errors[`params.${p.name}`] = `Maximum is ${p.max}`;
  });
  if (picked.size < 1) errors.tickers = "Select at least one ticker";
  if (picked.size > MAX_TICKERS) errors.tickers = `Select at most ${MAX_TICKERS} tickers`;
  if (!start) errors.start = "Pick a start date";
  if (!end) errors.end = "Pick an end date";
  if (start && end && start >= end) errors.end = "End must be after start";
  const c = num(capital), cb = num(cost), sb = num(slip);
  if (!(c >= 1000 && c <= 1e10)) errors.initial_capital = "Between 1,000 and 10,000,000,000";
  if (!(cb >= 0 && cb <= 200)) errors.cost_bps = "Between 0 and 200";
  if (!(sb >= 0 && sb <= 200)) errors.slippage_bps = "Between 0 and 200";
  if (!benchmark) errors.benchmark = "Pick a benchmark";

  const serverFields = new Map<string, string>();
  if (submitErr instanceof ApiError) submitErr.fields.forEach((f) => serverFields.set(f.loc, f.msg));
  const fieldErr = (k: string) => (errors[k] && (tried || k.startsWith("params.")) ? errors[k] : serverFields.get(k));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setTried(true);
    setSubmitErr(undefined);
    if (Object.keys(errors).length || !strat) return;
    setBusy(true);
    try {
      const res = await api.runBacktest({
        ...(name.trim() ? { name: name.trim() } : {}),
        strategy: strat.id,
        params: Object.fromEntries(strat.params.map((p) => [p.name, num(pv(p))])),
        tickers: [...picked].sort(),
        start, end,
        initial_capital: c, cost_bps: cb, slippage_bps: sb,
        rebalance, benchmark,
      });
      nav(`/runs/${res.id}`);
    } catch (e2) {
      setSubmitErr(e2 as Error);
      setBusy(false);
    }
  }

  function toggle(t: string) {
    setPicked((p) => { const n = new Set(p); if (n.has(t)) n.delete(t); else n.add(t); return n; });
  }

  const invalidCount = Object.keys(errors).length;

  if (withData.length === 0) {
    return (
      <div className="state">
        <strong>No tickers have price data yet.</strong>
        <p>Fetch data first, then come back to run a backtest.</p>
        <Link to="/" className="btn btn-primary">Go to data status</Link>
      </div>
    );
  }

  return (
    <form onSubmit={submit} noValidate>
      <Disclaimer />

      <section className="panel" aria-labelledby="h-strat">
        <header><h2 id="h-strat">1. Strategy</h2></header>
        <div role="radiogroup" aria-labelledby="h-strat" className="picker">
          {strategies.map((s) => (
            <label key={s.id}>
              <input type="radio" name="strategy" value={s.id} checked={sid === s.id} onChange={() => setSid(s.id)} />
              <span>{s.name}</span>
              <span className="pmeta">
                <span className="tag tag-kind">{s.kind}</span>
                {s.uses.map((u) => <span key={u} className="tag tag-kind" title={`Uses ${u} data`}>{u}</span>)}
              </span>
            </label>
          ))}
        </div>
        {strat && (
          <>
            <p className="stratdesc"><strong>{strat.name}.</strong> {strat.description}</p>
            {strat.params.length > 0 ? (
              <div className="formgrid" style={{ marginTop: 10 }}>
                {strat.params.map((p) => {
                  const id = `p-${p.name}`;
                  const er = fieldErr(`params.${p.name}`);
                  return (
                    <div className="field" key={p.name}>
                      <label htmlFor={id}>{p.name.replace(/_/g, " ")}{p.help && <Help text={p.help} label={p.name} />}</label>
                      <input
                        id={id} type="number" inputMode="decimal" step={p.type === "int" ? 1 : "any"}
                        min={p.min ?? undefined} max={p.max ?? undefined}
                        value={pv(p)} aria-invalid={!!er} aria-describedby={`${id}-h`}
                        onChange={(e) => setParams((o) => ({ ...o, [sid]: { ...o[sid], [p.name]: e.target.value } }))}
                      />
                      <div id={`${id}-h`} className="hint">{p.type}, default {p.default}{p.min != null || p.max != null ? `, range ${p.min ?? "−∞"} to ${p.max ?? "∞"}` : ""}</div>
                      {er && <div className="ferr" role="alert">{er}</div>}
                    </div>
                  );
                })}
              </div>
            ) : <p className="muted">This strategy has no parameters.</p>}
          </>
        )}
      </section>

      <section className="panel" aria-labelledby="h-tick">
        <header>
          <h2 id="h-tick">2. Tickers</h2>
          <span className="muted" aria-live="polite">{picked.size} of {withData.length} selected (max {MAX_TICKERS})</span>
        </header>
        <div className="filters">
          <div className="field" style={{ width: 220 }}>
            <label htmlFor="tq">Search tickers</label>
            <input id="tq" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="AAPL, bank…" autoComplete="off" />
          </div>
          <button type="button" className="btn btn-sm" onClick={() => setPicked((p) => new Set([...p, ...filtered.map((u) => u.ticker)].slice(0, MAX_TICKERS)))}>
            Select all{q ? " shown" : ""}
          </button>
          <button type="button" className="btn btn-sm" onClick={() => setPicked((p) => { const n = new Set(p); filtered.forEach((u) => n.delete(u.ticker)); return n; })}>
            Select none{q ? " shown" : ""}
          </button>
        </div>
        {filtered.length === 0 ? <p className="muted">No ticker matches “{q}”.</p> : (
          <div className="tickbox" role="group" aria-label="Tickers">
            {filtered.map((u) => (
              <label key={u.ticker} title={u.name ?? undefined}>
                <input type="checkbox" checked={picked.has(u.ticker)} onChange={() => toggle(u.ticker)} />
                {u.ticker}
              </label>
            ))}
          </div>
        )}
        {fieldErr("tickers") && <div className="ferr field" role="alert" style={{ color: "var(--c-neg)" }}>{fieldErr("tickers")}</div>}
      </section>

      <section className="panel" aria-labelledby="h-set">
        <header><h2 id="h-set">3. Period, capital and costs</h2></header>
        <div className="formgrid">
          <Field id="start" label="Start date" err={fieldErr("start")} hint={earliest ? `Data from ${fmtDate(earliest)}` : undefined}>
            <input id="start" type="date" value={start} min={earliest || undefined} max={lastAvail || undefined} onChange={(e) => setStart(e.target.value)} aria-invalid={!!fieldErr("start")} />
          </Field>
          <Field id="end" label="End date" err={fieldErr("end")} hint={lastAvail ? `Data to ${fmtDate(lastAvail)}` : undefined}>
            <input id="end" type="date" value={end} min={earliest || undefined} max={lastAvail || undefined} onChange={(e) => setEnd(e.target.value)} aria-invalid={!!fieldErr("end")} />
          </Field>
          <Field id="cap" label="Initial capital ($)" err={fieldErr("initial_capital")} help="Starting cash. Between 1,000 and 10 billion.">
            <input id="cap" type="number" inputMode="decimal" step="any" value={capital} onChange={(e) => setCapital(e.target.value)} aria-invalid={!!fieldErr("initial_capital")} />
          </Field>
          <Field id="cost" label="Commission (bps)" err={fieldErr("cost_bps")} help="Basis points of traded notional paid as commission on every trade. 0 to 200. 1 bp = 0.01%.">
            <input id="cost" type="number" inputMode="decimal" step="any" value={cost} onChange={(e) => setCost(e.target.value)} aria-invalid={!!fieldErr("cost_bps")} />
          </Field>
          <Field id="slip" label="Slippage (bps)" err={fieldErr("slippage_bps")} help="Basis points of traded notional lost to market impact and spread on every trade. 0 to 200.">
            <input id="slip" type="number" inputMode="decimal" step="any" value={slip} onChange={(e) => setSlip(e.target.value)} aria-invalid={!!fieldErr("slippage_bps")} />
          </Field>
          <Field id="reb" label="Rebalance" help="How often target weights are recomputed. Weekly and monthly use the last trading day of the period. Between rebalances positions drift.">
            <select id="reb" value={rebalance} onChange={(e) => setRebalance(e.target.value as Rebalance)}>
              <option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option>
            </select>
          </Field>
          <Field id="bm" label="Benchmark" err={fieldErr("benchmark")} help="Buy and hold of this ticker from the same start date with the same capital and one entry trade's costs.">
            <select id="bm" value={benchmark} onChange={(e) => setBenchmark(e.target.value)}>
              {!universe.some((u) => u.ticker === benchmark) && <option value={benchmark}>{benchmark}</option>}
              {universe.map((u) => <option key={u.ticker} value={u.ticker}>{u.ticker}{u.name ? ` · ${u.name}` : ""}</option>)}
            </select>
          </Field>
          <Field id="nm" label="Run name (optional)">
            <input id="nm" type="text" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder="e.g. momentum top 5" />
          </Field>
        </div>
      </section>

      <section className="panel" aria-labelledby="h-go">
        <header><h2 id="h-go">4. Run</h2></header>
        <SubmitError err={submitErr} />
        {tried && invalidCount > 0 && <p className="ferr field" role="alert" style={{ color: "var(--c-neg)" }}>Fix {invalidCount} highlighted field{invalidCount > 1 ? "s" : ""} before running.</p>}
        <div className="btnrow">
          <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Running backtest…" : "Run backtest"}</button>
          {busy && <span role="status"><span className="spinner" aria-hidden="true" /> Simulating. Longer histories with model strategies can take a while.</span>}
        </div>
      </section>
    </form>
  );
}

function Field({ id, label, help, hint, err, children }: { id: string; label: string; help?: string; hint?: string; err?: string; children: React.ReactNode }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}{help && <Help text={help} label={label} />}</label>
      {children}
      {hint && <div className="hint">{hint}</div>}
      {err && <div className="ferr" role="alert">{err}</div>}
    </div>
  );
}

function SubmitError({ err }: { err?: ApiError | Error }) {
  if (!err) return null;
  if (err instanceof ApiError) {
    if (err.network) return <ErrorState error={err} />;
    if (err.status === 409) {
      return (
        <div className="state state-error" role="alert">
          <strong>No data yet.</strong> {err.message}
          <p>The backtest needs price data first. <Link to="/">Check data status and fetch data</Link>.</p>
        </div>
      );
    }
    if (err.status === 429) {
      return <div className="state state-error" role="alert"><strong>Too many runs at once.</strong><p>The server is rate limiting backtests. Wait a few seconds and run it again.</p></div>;
    }
    if (err.status === 422) {
      return (
        <div className="state state-error" role="alert">
          <strong>The server rejected these settings.</strong>
          {err.fields.length > 0
            ? <ul>{err.fields.map((f, i) => <li key={i}>{f.loc ? <code>{f.loc}</code> : null} {f.msg}</li>)}</ul>
            : <p>{err.message}</p>}
        </div>
      );
    }
  }
  return <ErrorState error={err} what="Backtest" />;
}
