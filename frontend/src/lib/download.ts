import { exportUrl } from "../api/client";

/** Fetches the export endpoint and saves the response as a file. */
export async function downloadExport(id: string | number, kind: "equity" | "trades" | "json"): Promise<void> {
  let res: Response;
  try {
    res = await fetch(exportUrl(id, kind));
  } catch {
    throw new Error("Backend not reachable, export failed.");
  }
  if (!res.ok) {
    let msg = `Export failed (HTTP ${res.status})`;
    try { const j = await res.json(); if (j?.detail) msg = String(j.detail); } catch { /* ignore */ }
    throw new Error(msg);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = kind === "json" ? `backtest-${id}.json` : `backtest-${id}-${kind}.csv`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
