import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { IngestStatus } from "../api/types";

/** Ingestion status; polls every 2 s while a job is running. */
export function useIngest(onFinished?: () => void) {
  const [status, setStatus] = useState<IngestStatus>();
  const [error, setError] = useState<Error>();
  const [starting, setStarting] = useState(false);
  const wasRunning = useRef(false);
  const cb = useRef(onFinished);
  cb.current = onFinished;

  const refresh = useCallback(async () => {
    try {
      const s = await api.ingestStatus();
      setStatus(s);
      setError(undefined);
      if (wasRunning.current && !s.running) cb.current?.();
      wasRunning.current = s.running;
    } catch (e) {
      setError(e as Error);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  useEffect(() => {
    if (!status?.running) return;
    const h = setTimeout(() => void refresh(), 2000);
    return () => clearTimeout(h);
  }, [status, refresh]);

  const start = useCallback(async (tickers?: string[], what?: string[]) => {
    setStarting(true);
    try {
      await api.ingest(tickers, what);
      wasRunning.current = true;
      await refresh();
    } catch (e) {
      setError(e as Error);
    } finally {
      setStarting(false);
    }
  }, [refresh]);

  return { status, error, starting, start, refresh };
}
