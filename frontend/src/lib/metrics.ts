import type { Metrics } from "../api/types";
import { fmtInt, fmtMoney, fmtNum, fmtPct, fmtSigned, isNum } from "./format";

export interface MetricDef {
  key: keyof Metrics;
  label: string;
  fmt: (v: number | null | undefined) => string;
  /** colour/shape by sign */
  signed?: boolean;
  /** also present in benchmark_metrics per the contract */
  bench?: boolean;
  help: string;
}

export const METRICS: MetricDef[] = [
  { key: "total_return", label: "Total return", fmt: (v) => fmtPct(v, 2, true), signed: true, bench: true, help: "Final equity over initial capital, minus 1." },
  { key: "cagr", label: "CAGR", fmt: (v) => fmtPct(v, 2, true), signed: true, bench: true, help: "Compound annual growth rate, using actual calendar days / 365.25." },
  { key: "volatility", label: "Volatility", fmt: (v) => fmtPct(v, 2), bench: true, help: "Annualised standard deviation of daily returns." },
  { key: "sharpe", label: "Sharpe", fmt: (v) => fmtSigned(v, 2), signed: true, bench: true, help: "Mean excess daily return over its standard deviation, annualised by sqrt(252). Risk-free rate from FRED DGS3MO when available." },
  { key: "sortino", label: "Sortino", fmt: (v) => fmtSigned(v, 2), signed: true, help: "Like Sharpe but penalises only downside deviation." },
  { key: "max_drawdown", label: "Max drawdown", fmt: (v) => fmtPct(v, 2, true), signed: true, bench: true, help: "Worst peak-to-trough fall of equity." },
  { key: "turnover", label: "Turnover", fmt: (v) => fmtPct(v, 0), help: "One-way traded notional over average equity, annualised." },
  { key: "trades", label: "Trades", fmt: (v) => fmtInt(v), help: "Number of executed trades." },
  { key: "total_costs", label: "Costs paid", fmt: (v) => fmtMoney(v, 0), help: "Commission plus slippage paid over the whole run." },
  { key: "alpha", label: "Alpha", fmt: (v) => fmtPct(v, 2, true), signed: true, help: "Return unexplained by the benchmark (vs the benchmark)." },
  { key: "beta", label: "Beta", fmt: (v) => fmtNum(v, 2), help: "Sensitivity to the benchmark's daily returns." },
  { key: "final_equity", label: "Final equity", fmt: (v) => fmtMoney(v, 0), help: "Portfolio value on the last date." },
];

export const hasMetric = (m: Metrics | undefined, k: keyof Metrics) => !!m && isNum(m[k] as number);
