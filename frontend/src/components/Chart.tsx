import { useEffect, useMemo, useRef } from "react";
import uPlot from "uplot";
import { useMedia } from "../lib/hooks";

export interface ChartSeries {
  label: string;
  values: (number | null)[];
  /** CSS custom property name without the leading dashes, e.g. "c-accent" */
  color?: string;
  dash?: number[];
  fill?: boolean;
  /** hex alpha suffix for fills, default "55" */
  fillAlpha?: string;
  width?: number;
  stepped?: boolean;
  bars?: boolean;
}

interface Props {
  x: number[];
  series: ChartSeries[];
  height?: number;
  logY?: boolean;
  yFmt?: (v: number) => string;
  ariaLabel: string;
  showLegend?: boolean;
  /** x values are unix seconds (default true) */
  time?: boolean;
}

const cssVar = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim() || "currentColor";
const isoDate = (v: number) => new Date(v * 1000).toISOString().slice(0, 10);

export function Chart({ x, series, height = 280, logY = false, yFmt, ariaLabel, showLegend = true, time = true }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const reduced = useMedia("(prefers-reduced-motion: reduce)");
  void reduced; // uPlot has no animation; kept so the dependency is explicit.

  const data = useMemo(() => [x, ...series.map((s) => s.values)] as uPlot.AlignedData, [x, series]);

  useEffect(() => {
    const el = host.current;
    if (!el || x.length === 0) return;
    const text = cssVar("chart-axis");
    const grid = cssVar("chart-grid");
    const fmt = yFmt ?? ((v: number) => String(v));
    const font = `12px ${cssVar("font-sans")}`;
    const opts: uPlot.Options = {
      width: el.clientWidth || 600,
      height,
      legend: { show: showLegend },
      cursor: { drag: { x: true, y: false, setScale: true }, points: { size: 6 } },
      scales: { x: { time }, y: logY ? { distr: 3, log: 10 } : { auto: true } },
      axes: [
        { stroke: text, grid: { stroke: grid, width: 1 }, ticks: { stroke: grid }, font, size: 48 },
        {
          stroke: text, grid: { stroke: grid, width: 1 }, ticks: { stroke: grid }, font,
          size: 62, values: (_u, vals) => vals.map((v) => fmt(v)),
        },
      ],
      series: [
        { label: "Date", value: (_u, v) => (v == null ? "—" : time ? isoDate(v) : String(v)) },
        ...series.map((s): uPlot.Series => {
          const color = s.color && !s.color.startsWith("c-") ? s.color : cssVar(s.color ?? "c-accent");
          const o: uPlot.Series = {
            label: s.label,
            stroke: color,
            width: s.width ?? 1.5,
            dash: s.dash,
            spanGaps: true,
            points: { show: false },
            value: (_u, v) => (v == null ? "—" : fmt(v)),
          };
          if (s.fill) o.fill = color.startsWith("#") ? color + (s.fillAlpha ?? "55") : color;
          if (s.stepped) o.paths = uPlot.paths.stepped!({ align: 1 });
          if (s.bars) {
            o.paths = uPlot.paths.bars!({ size: [0.6, 60] });
            o.fill = color + "99";
            o.points = { show: false };
          }
          return o;
        }),
      ],
    };
    const u = new uPlot(opts, data, el);
    const ro = new ResizeObserver(() => u.setSize({ width: el.clientWidth, height }));
    ro.observe(el);
    // axis text is measured, so redraw once web fonts have loaded
    let gone = false;
    void document.fonts?.ready.then(() => { if (!gone) u.redraw(true, true); });
    return () => { gone = true; ro.disconnect(); u.destroy(); };
  }, [data, x.length, series, height, logY, yFmt, showLegend, time]);

  if (x.length === 0) return <p className="muted">No points to chart.</p>;
  return <div ref={host} className="chart" role="img" aria-label={ariaLabel} />;
}
