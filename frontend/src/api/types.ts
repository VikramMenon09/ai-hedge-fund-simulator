// Types follow ARCHITECTURE.md "API contract". Fields the contract leaves
// loose are typed as optional / nullable so the UI never assumes them.

export type DataLabel =
  | "live"
  | "historical"
  | "cached"
  | "delayed"
  | "synthetic"
  | "estimated"
  | "unavailable";

export interface Source {
  name: string;
  url?: string | null;
  retrieved_at?: string | null;
}

export interface Health {
  status: string;
  version?: string;
  db?: string;
  data?: {
    tickers_with_prices?: number;
    last_price_date?: string | null;
    fundamentals_tickers?: number;
    macro_series?: number;
  };
  keys?: Record<string, boolean>;
}

export interface UniverseRow {
  ticker: string;
  name?: string | null;
  cik?: string | number | null;
  sector?: string | null;
  is_benchmark?: boolean;
  first_date?: string | null;
  last_date?: string | null;
  bars?: number | null;
  label?: DataLabel;
  source?: Source | null;
}

export interface IngestStep {
  source: string;
  target: string;
  status: "ok" | "error" | "pending";
  rows?: number | null;
  message?: string | null;
}

export interface IngestStatus {
  running: boolean;
  job_id?: string | number | null;
  started_at?: string | null;
  finished_at?: string | null;
  steps?: IngestStep[];
  progress?: { done: number; total: number };
  quality?: Record<string, unknown> | null;
}

export interface PriceRow {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  adj_close: number;
  volume: number;
}
export interface PricesResponse {
  ticker: string;
  label?: DataLabel;
  source?: Source | null;
  rows: PriceRow[];
}

export interface Fact {
  metric: string;
  period_end: string;
  fiscal_year?: number | null;
  fiscal_period?: string | null;
  form?: string | null;
  filed: string;
  value: number;
  unit?: string | null;
  accession?: string | null;
  url?: string | null;
}
export interface FundamentalsResponse {
  ticker: string;
  cik?: string | number | null;
  label?: DataLabel;
  source?: Source | null;
  facts: Fact[];
}

export interface MacroSummary {
  id: string;
  title: string;
  units?: string | null;
  first_date?: string | null;
  last_date?: string | null;
  last_value?: number | null;
  label?: DataLabel;
  source?: Source | null;
}
export interface MacroResponse {
  id: string;
  title?: string;
  label?: DataLabel;
  source?: Source | null;
  rows: { date: string; value: number | null }[];
}

export interface StrategyParam {
  name: string;
  type: "int" | "float";
  default: number;
  min?: number | null;
  max?: number | null;
  help?: string | null;
}
export interface Strategy {
  id: string;
  name: string;
  kind: "rule" | "model";
  description: string;
  uses: ("prices" | "fundamentals" | "macro")[];
  params: StrategyParam[];
}

export type Rebalance = "daily" | "weekly" | "monthly";

export interface BacktestRequest {
  name?: string;
  strategy: string;
  params: Record<string, number>;
  tickers: string[];
  start: string;
  end: string;
  initial_capital: number;
  cost_bps: number;
  slippage_bps: number;
  rebalance: Rebalance;
  benchmark: string;
}

export interface Metrics {
  total_return?: number | null;
  cagr?: number | null;
  volatility?: number | null;
  sharpe?: number | null;
  sortino?: number | null;
  max_drawdown?: number | null;
  max_drawdown_date?: string | null;
  turnover?: number | null;
  trades?: number | null;
  total_costs?: number | null;
  alpha?: number | null;
  beta?: number | null;
  final_equity?: number | null;
  risk_free_note?: string | null;
}

export interface Trade {
  date: string;
  ticker: string;
  side: string;
  shares: number;
  price: number;
  notional: number;
  cost: number;
}
export interface Position {
  ticker: string;
  shares: number;
  price: number;
  value: number;
  weight: number;
}

export interface BacktestResult {
  id: number | string;
  name?: string | null;
  created_at?: string;
  config: BacktestRequest;
  data_hash?: string;
  label?: DataLabel;
  sources?: Source[];
  dates: string[];
  equity: number[];
  benchmark_equity: number[];
  cash?: number[];
  drawdown: number[];
  metrics: Metrics;
  benchmark_metrics?: Metrics;
  weights: { date: string; weights: Record<string, number> }[];
  trades: Trade[];
  positions: Position[];
  model?: {
    ic_by_month: { date: string; ic: number | null }[];
    mean_ic?: number | null;
    n_train_months?: number | null;
  } | null;
  warnings?: string[];
  notes?: string[];
  disclaimer?: string;
}

export interface RunSummary {
  id: number | string;
  name?: string | null;
  strategy: string;
  created_at: string;
  start: string;
  end: string;
  metrics: Metrics;
  benchmark_metrics?: Metrics;
}

export interface Decision {
  ticker: string;
  action: "buy" | "sell" | "hold" | "skip";
  weight_before?: number | null;
  weight_after?: number | null;
  reason: string;
  signals?: Record<string, number | string | null>;
  sources?: { name: string; url?: string | null; detail?: string | null }[];
}
export interface Explanation {
  date: string;
  executed_on?: string | null;
  strategy?: string;
  summary?: string;
  decisions: Decision[];
  narration?: { text: string; model?: string; label?: DataLabel } | null;
  disclaimer?: string;
}

export interface Settings {
  initial_capital: number;
  cost_bps: number;
  slippage_bps: number;
  rebalance: Rebalance;
  benchmark: string;
  sec_user_agent?: string;
  keys?: Record<string, boolean>;
}

export interface SourceStatus {
  name: string;
  kind?: string;
  status: string;
  label?: DataLabel;
  last_success?: string | null;
  last_error?: string | null;
  url?: string | null;
  note?: string | null;
}
