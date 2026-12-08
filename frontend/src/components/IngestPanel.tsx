import type { IngestStatus } from "../api/types";
import { fmtDateTime, fmtInt } from "../lib/format";
import { DataTable } from "./DataTable";

export function IngestProgress({ status }: { status: IngestStatus }) {
  const steps = status.steps ?? [];
  const done = steps.length ? steps.filter((s) => s.status !== "pending").length : status.progress?.done ?? 0;
  const errors = steps.filter((s) => s.status === "error").length;
  const total = steps.length || status.progress?.total || 0;
  const pct = total ? Math.round((done / total) * 100) : 0;
  return (
    <div style={{ marginBottom: 16 }}>
      <p role="status" aria-live="polite">
        {status.running
          ? <><span className="spinner" aria-hidden="true" /> Ingestion running: {done} of {total} steps finished.</>
          : status.finished_at
            ? <>Last ingestion finished {fmtDateTime(status.finished_at)}: {done} steps{errors ? `, ${errors} with errors` : ", no errors"}.</>
            : <>No ingestion has run yet.</>}
        {status.started_at && <span className="muted"> Started {fmtDateTime(status.started_at)}.</span>}
      </p>
      {total > 0 && (
        <>
          <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-label="Ingestion progress">
            <i style={{ width: `${pct}%` }} />
          </div>
          {steps.length > 0 && <DataTable
            caption="Ingestion steps"
            rows={steps}
            rowKey={(s, i) => `${s.source}-${s.target}-${i}`}
            pageSize={12}
            cols={[
              { key: "source", header: "Source", render: (s) => s.source },
              { key: "target", header: "Target", render: (s) => s.target },
              { key: "status", header: "Status", render: (s) => <span className={`steps`}><span className={s.status} /> {s.status}</span> },
              { key: "rows", header: "Rows", align: "right", render: (s) => fmtInt(s.rows) },
              { key: "msg", header: "Message", render: (s) => <span className="wraptext">{s.message || ""}</span> },
            ]}
          />}
        </>
      )}
    </div>
  );
}
