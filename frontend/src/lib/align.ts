import { toUnix } from "./format";

/** Aligns several (dates, values) series onto the union of their dates; gaps become null. */
export function alignSeries(inputs: { dates: string[]; values: number[] }[]): { x: number[]; values: (number | null)[][] } {
  const set = new Set<number>();
  const maps = inputs.map((s) => {
    const m = new Map<number, number>();
    s.dates.forEach((d, i) => { const u = toUnix(d); set.add(u); m.set(u, s.values[i]); });
    return m;
  });
  const x = [...set].sort((a, b) => a - b);
  return { x, values: maps.map((m) => x.map((u) => (m.has(u) ? (m.get(u) as number) : null))) };
}
