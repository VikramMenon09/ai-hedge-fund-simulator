import type { Metrics } from "../api/types";
import { METRICS } from "../lib/metrics";
import { Signed } from "./Signed";

export function MetricStrip({ metrics, bench }: { metrics: Metrics; bench?: Metrics }) {
  return (
    <>
      <dl className="strip" aria-label="Performance metrics, strategy versus benchmark">
        {METRICS.map((m) => {
          const v = metrics[m.key] as number | null | undefined;
          const b = bench?.[m.key] as number | null | undefined;
          return (
            <div key={m.key} title={m.help}>
              <dt>{m.label}</dt>
              <dd>
                <span className="big">{m.signed ? <Signed v={v} text={m.fmt(v)} /> : m.fmt(v)}</span>
                {m.bench && bench && (
                  <span className="bm">bench <b>{m.signed ? <Signed v={b} text={m.fmt(b)} /> : m.fmt(b)}</b></span>
                )}
              </dd>
            </div>
          );
        })}
      </dl>
      {metrics.risk_free_note && <p className="chartnote">Risk-free note: {metrics.risk_free_note}</p>}
    </>
  );
}
