import { useState, type FormEvent } from "react";
import { api, ApiError } from "../api/client";
import type { Rebalance, Settings } from "../api/types";
import { useAsync, useDocumentTitle } from "../lib/hooks";
import { Section } from "../components/States";
import { Help } from "../components/Help";

interface KeyInfo { env: string; name: string; enables: string; where: string; url: string; note?: string }
const KEYS: Record<string, KeyInfo> = {
  alphavantage: {
    env: "ALPHAVANTAGE_API_KEY", name: "Alpha Vantage",
    enables: "An optional second source of daily prices. Without it, prices come from Yahoo Finance only.",
    where: "Request a free key at alphavantage.co/support.", url: "https://www.alphavantage.co/support/",
  },
  anthropic: {
    env: "ANTHROPIC_API_KEY", name: "Anthropic",
    enables: "LLM narration in the Analyst panel: a plain-language retelling of the computed facts, labelled estimated. Numbers are never produced by the LLM.",
    where: "Create a key in the Anthropic Console (console.anthropic.com), under API keys.", url: "https://console.anthropic.com/",
  },
  fred: {
    env: "FRED_API_KEY", name: "FRED",
    enables: "Not needed today. Macro series are read from FRED's public CSV downloads without a key.",
    where: "Optional. Request a key at fred.stlouisfed.org/docs/api/api_key.html.", url: "https://fred.stlouisfed.org/docs/api/api_key.html",
  },
};

export default function SettingsPage() {
  useDocumentTitle("Settings");
  const s = useAsync(() => api.settings(), []);
  const uni = useAsync(() => api.universe(), []);
  return (
    <>
      <div className="pagehead"><h1>Settings</h1></div>
      <p className="lede">Defaults used to pre-fill new backtests. Changing them does not alter saved runs.</p>
      <Section state={s} what="Settings">
        {(d) => (
          <>
            <DefaultsForm initial={d} tickers={uni.data?.map((u) => u.ticker) ?? []} onSaved={s.reload} />
            <Keys keys={d.keys ?? {}} />
          </>
        )}
      </Section>
    </>
  );
}

function DefaultsForm({ initial, tickers, onSaved }: { initial: Settings; tickers: string[]; onSaved: () => void }) {
  const [cap, setCap] = useState(String(initial.initial_capital));
  const [cost, setCost] = useState(String(initial.cost_bps));
  const [slip, setSlip] = useState(String(initial.slippage_bps));
  const [reb, setReb] = useState<Rebalance>(initial.rebalance);
  const [bm, setBm] = useState(initial.benchmark);
  const [ua, setUa] = useState(initial.sec_user_agent ?? "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error>();
  const [saved, setSaved] = useState(false);
  const [tried, setTried] = useState(false);

  const c = Number(cap), cb = Number(cost), sb = Number(slip);
  const e: Record<string, string> = {};
  if (!(cap.trim() !== "" && c >= 1000 && c <= 1e10)) e.cap = "Between 1,000 and 10,000,000,000";
  if (!(cost.trim() !== "" && cb >= 0 && cb <= 200)) e.cost = "Between 0 and 200";
  if (!(slip.trim() !== "" && sb >= 0 && sb <= 200)) e.slip = "Between 0 and 200";
  if (!bm.trim()) e.bm = "Required";
  const show = (k: string) => (tried ? e[k] : undefined);

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    setTried(true); setSaved(false); setErr(undefined);
    if (Object.keys(e).length) return;
    setBusy(true);
    try {
      await api.saveSettings({ initial_capital: c, cost_bps: cb, slippage_bps: sb, rebalance: reb, benchmark: bm.trim().toUpperCase(), sec_user_agent: ua });
      setSaved(true); onSaved();
    } catch (x) { setErr(x as Error); } finally { setBusy(false); }
  }

  return (
    <form onSubmit={submit} noValidate>
      <section className="panel" aria-labelledby="h-def">
        <header><h2 id="h-def">Defaults</h2></header>
        <div className="formgrid">
          <div className="field"><label htmlFor="s-cap">Initial capital ($)</label>
            <input id="s-cap" type="number" step="any" value={cap} onChange={(x) => setCap(x.target.value)} aria-invalid={!!show("cap")} />
            {show("cap") && <div className="ferr" role="alert">{e.cap}</div>}</div>
          <div className="field"><label htmlFor="s-cost">Commission (bps)<Help text="Basis points of traded notional. 0 to 200." label="Commission" /></label>
            <input id="s-cost" type="number" step="any" value={cost} onChange={(x) => setCost(x.target.value)} aria-invalid={!!show("cost")} />
            {show("cost") && <div className="ferr" role="alert">{e.cost}</div>}</div>
          <div className="field"><label htmlFor="s-slip">Slippage (bps)<Help text="Basis points of traded notional lost to spread and impact. 0 to 200." label="Slippage" /></label>
            <input id="s-slip" type="number" step="any" value={slip} onChange={(x) => setSlip(x.target.value)} aria-invalid={!!show("slip")} />
            {show("slip") && <div className="ferr" role="alert">{e.slip}</div>}</div>
          <div className="field"><label htmlFor="s-reb">Rebalance</label>
            <select id="s-reb" value={reb} onChange={(x) => setReb(x.target.value as Rebalance)}>
              <option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option>
            </select></div>
          <div className="field"><label htmlFor="s-bm">Benchmark ticker</label>
            {tickers.length > 0 ? (
              <select id="s-bm" value={bm} onChange={(x) => setBm(x.target.value)}>
                {!tickers.includes(bm) && <option value={bm}>{bm}</option>}
                {tickers.map((t) => <option key={t}>{t}</option>)}
              </select>
            ) : <input id="s-bm" type="text" value={bm} onChange={(x) => setBm(x.target.value)} aria-invalid={!!show("bm")} />}
            {show("bm") && <div className="ferr" role="alert">{e.bm}</div>}</div>
          <div className="field" style={{ gridColumn: "1 / -1" }}>
            <label htmlFor="s-ua">SEC user agent<Help text="SEC EDGAR asks every client to identify itself, for example 'Your Name your@email.com'. Used only for requests to sec.gov." label="SEC user agent" /></label>
            <input id="s-ua" type="text" value={ua} onChange={(x) => setUa(x.target.value)} autoComplete="off" />
          </div>
        </div>
        <div className="btnrow" style={{ marginTop: 14 }}>
          <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Saving…" : "Save defaults"}</button>
          <span role="status" aria-live="polite">
            {saved && <span className="pos">Saved.</span>}
            {err && <span className="neg" style={{ fontWeight: 600 }}>{err instanceof ApiError && err.network ? "Backend not reachable on 8101. Start it with ./run.sh." : err.message}</span>}
          </span>
        </div>
      </section>
    </form>
  );
}

function Keys({ keys }: { keys: Record<string, boolean> }) {
  const names = [...new Set([...Object.keys(KEYS), ...Object.keys(keys)])];
  return (
    <section className="panel" aria-labelledby="h-keys">
      <header><h2 id="h-keys">API keys</h2></header>
      <p className="muted" style={{ maxWidth: "80ch" }}>
        Keys are never shown or entered here. To turn a feature on, put the key in the <code>.env</code> file in the project folder
        (copy <code>.env.example</code> if it does not exist yet), then restart with <code>./run.sh</code>. The app works with no keys at all.
      </p>
      <div className="tablewrap" tabIndex={0} role="region" aria-label="API key status">
        <table className="grid">
          <caption className="sr-only">API key status and setup instructions</caption>
          <thead><tr><th>Service</th><th>Status</th><th>Variable in .env</th><th>What it enables</th><th>Where to get it</th></tr></thead>
          <tbody>
            {names.map((n) => {
              const k = KEYS[n];
              const on = keys[n];
              return (
                <tr key={n}>
                  <td>{k?.name ?? n}</td>
                  <td>{on === undefined ? "unknown" : on ? <span className="pos"><span aria-hidden="true">● </span>on</span> : <span className="muted"><span aria-hidden="true">○ </span>off</span>}</td>
                  <td>{k ? <code>{k.env}=your-key</code> : <span className="muted">see .env.example</span>}</td>
                  <td className="wrap">{k?.enables ?? "Not documented in this UI."}</td>
                  <td className="wrap">{k ? <>{k.where} <a href={k.url} target="_blank" rel="noopener noreferrer">Open<span className="sr-only"> (opens in a new tab)</span></a></> : ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
