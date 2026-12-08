// Formatting helpers. Every function returns an em dash for missing values
// so the UI never invents a number.
export const DASH = "—";
const MINUS = "−";

export const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

export function fmtNum(v: number | null | undefined, digits = 2): string {
  if (!isNum(v)) return DASH;
  const s = Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return (v < 0 && Number(s.replace(/,/g, "")) !== 0 ? MINUS : "") + s;
}
export function fmtSigned(v: number | null | undefined, digits = 2): string {
  if (!isNum(v)) return DASH;
  const body = fmtNum(Math.abs(v), digits);
  if (v === 0 || Number(body.replace(/,/g, "")) === 0) return body;
  return (v > 0 ? "+" : MINUS) + body;
}
/** value is a fraction (0.123 -> 12.30%) */
export function fmtPct(v: number | null | undefined, digits = 2, signed = false): string {
  if (!isNum(v)) return DASH;
  const s = signed ? fmtSigned(v * 100, digits) : fmtNum(v * 100, digits);
  return s === DASH ? s : s + "%";
}
export function fmtMoney(v: number | null | undefined, digits = 0): string {
  if (!isNum(v)) return DASH;
  return (v < 0 ? MINUS : "") + "$" + Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}
export function fmtInt(v: number | null | undefined): string {
  return isNum(v) ? fmtNum(v, 0) : DASH;
}
export function fmtCompact(v: number | null | undefined): string {
  if (!isNum(v)) return DASH;
  return new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 }).format(v);
}
export function fmtDateTime(s: string | null | undefined): string {
  if (!s) return DASH;
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return s;
  return d.toLocaleString("en-US", { year: "numeric", month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit" });
}
export const fmtDate = (s: string | null | undefined) => (s ? s.slice(0, 10) : DASH);

export function signClass(v: number | null | undefined): string {
  if (!isNum(v) || v === 0) return "";
  return v > 0 ? "pos" : "neg";
}
/** shape marker so sign never depends on colour alone */
export function signMark(v: number | null | undefined): string {
  if (!isNum(v) || v === 0) return "";
  return v > 0 ? "▲" : "▼";
}

export const toUnix = (d: string) => Date.parse(d.slice(0, 10) + "T00:00:00Z") / 1000;

export const titleCase = (s: string) => s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
