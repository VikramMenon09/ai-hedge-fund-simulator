import type {
  BacktestRequest, BacktestResult, Explanation, FundamentalsResponse, Health,
  IngestStatus, MacroResponse, MacroSummary, PricesResponse, RunSummary,
  Settings, SourceStatus, Strategy, UniverseRow,
} from "./types";

export const API_BASE: string =
  (import.meta.env.VITE_API_BASE as string | undefined) || "http://127.0.0.1:8101";

export const USE_FIXTURES = import.meta.env.VITE_USE_FIXTURES === "1";

export class ApiError extends Error {
  status: number;
  /** true when the server could not be reached at all */
  network: boolean;
  /** field-level problems parsed from a 422 */
  fields: { loc: string; msg: string }[];
  constructor(status: number, message: string, network = false, fields: { loc: string; msg: string }[] = []) {
    super(message);
    this.status = status;
    this.network = network;
    this.fields = fields;
  }
}

function parseDetail(detail: unknown): { message: string; fields: { loc: string; msg: string }[] } {
  if (typeof detail === "string") return { message: detail, fields: [] };
  if (Array.isArray(detail)) {
    const fields = detail.map((d) => {
      const o = d as { loc?: unknown[]; msg?: string };
      const loc = Array.isArray(o.loc) ? o.loc.filter((p) => p !== "body").join(".") : "";
      return { loc, msg: o.msg ?? JSON.stringify(d) };
    });
    return { message: fields.map((f) => (f.loc ? `${f.loc}: ${f.msg}` : f.msg)).join("; "), fields };
  }
  return { message: detail ? JSON.stringify(detail) : "Request failed", fields: [] };
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (USE_FIXTURES) {
    const { fixtureRequest } = await import("../__fixtures__/index");
    return fixtureRequest(path, init) as T;
  }
  let res: Response;
  try {
    res = await fetch(API_BASE + path, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError(0, `Backend not reachable at ${API_BASE}`, true);
  }
  if (!res.ok) {
    let body: unknown = null;
    try { body = await res.json(); } catch { /* not json */ }
    const detail = (body as { detail?: unknown } | null)?.detail;
    const { message, fields } = parseDetail(detail ?? `HTTP ${res.status}`);
    throw new ApiError(res.status, message, false, fields);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

const qs = (o: Record<string, string | undefined>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(o)) if (v) p.set(k, v);
  const s = p.toString();
  return s ? "?" + s : "";
};
const post = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

export const api = {
  health: () => request<Health>("/api/health"),
  universe: () => request<UniverseRow[]>("/api/universe"),
  addTicker: (ticker: string) => request<unknown>("/api/universe", post({ ticker })),
  ingest: (tickers?: string[], what?: string[]) =>
    request<{ job_id: string | number }>("/api/ingest", post({ ...(tickers ? { tickers } : {}), ...(what ? { what } : {}) })),
  ingestStatus: () => request<IngestStatus>("/api/ingest/status"),
  prices: (t: string) => request<PricesResponse>(`/api/prices/${encodeURIComponent(t)}`),
  fundamentals: (t: string) => request<FundamentalsResponse>(`/api/fundamentals/${encodeURIComponent(t)}`),
  macroList: () => request<MacroSummary[]>("/api/macro"),
  macro: (id: string) => request<MacroResponse>(`/api/macro/${encodeURIComponent(id)}`),
  strategies: () => request<Strategy[]>("/api/strategies"),
  runBacktest: (b: BacktestRequest) => request<BacktestResult>("/api/backtests", post(b)),
  runs: (q?: string) => request<RunSummary[]>("/api/backtests" + qs({ q })),
  run: (id: string) => request<BacktestResult>(`/api/backtests/${encodeURIComponent(id)}`),
  deleteRun: (id: string | number) =>
    request<{ deleted: boolean }>(`/api/backtests/${encodeURIComponent(String(id))}`, { method: "DELETE" }),
  explain: (id: string, date?: string) =>
    request<Explanation>(`/api/backtests/${encodeURIComponent(id)}/explain` + qs({ date })),
  settings: () => request<Settings>("/api/settings"),
  saveSettings: (s: Omit<Settings, "keys">) => request<Settings>("/api/settings", { method: "PUT", body: JSON.stringify(s) }),
  sources: () => request<SourceStatus[]>("/api/sources"),
};

export function exportUrl(id: string | number, kind: "equity" | "trades" | "json"): string {
  return `${API_BASE}/api/backtests/${encodeURIComponent(String(id))}/export?kind=${kind}`;
}
