import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api/client";

export interface AsyncState<T> {
  data: T | undefined;
  error: ApiError | Error | undefined;
  loading: boolean;
  reload: () => void;
}

/** Runs `fn` on mount and whenever `deps` change; ignores stale responses. */
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[]): AsyncState<T> {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<ApiError | Error>();
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const seq = useRef(0);
  useEffect(() => {
    const my = ++seq.current;
    setLoading(true);
    setError(undefined);
    fn()
      .then((d) => { if (my === seq.current) { setData(d); setLoading(false); } })
      .catch((e) => { if (my === seq.current) { setError(e as Error); setLoading(false); } });
    return () => { seq.current++; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data, error, loading, reload };
}

export function useDocumentTitle(t: string) {
  useEffect(() => { document.title = t + " · AI Hedge Fund Simulator"; }, [t]);
}

export function useDebounced<T>(v: T, ms = 250): T {
  const [d, setD] = useState(v);
  useEffect(() => { const h = setTimeout(() => setD(v), ms); return () => clearTimeout(h); }, [v, ms]);
  return d;
}

/** Live match of a media query (used to rebuild charts on light/dark change). */
export function useMedia(query: string): boolean {
  const [m, setM] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const h = () => setM(mq.matches);
    mq.addEventListener("change", h);
    return () => mq.removeEventListener("change", h);
  }, [query]);
  return m;
}

let nameCache: Record<string, string> | undefined;
/** Strategy id -> display name from /api/strategies (falls back to the id). */
export function useStrategyNames(): (id: string) => string {
  const [names, setNames] = useState<Record<string, string> | undefined>(nameCache);
  useEffect(() => {
    if (nameCache) return;
    api.strategies().then((l) => { nameCache = Object.fromEntries(l.map((x) => [x.id, x.name])); setNames(nameCache); }).catch(() => undefined);
  }, []);
  return (id: string) => names?.[id] ?? id.replace(/_/g, " ");
}
