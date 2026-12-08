import type { ReactNode } from "react";
import { ApiError } from "../api/client";

export function Loading({ what = "Loading" }: { what?: string }) {
  return (
    <div className="state" role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" /> {what}…
    </div>
  );
}

export function ErrorState({ error, onRetry, what }: { error: unknown; onRetry?: () => void; what?: string }) {
  const e = error as ApiError;
  if (e instanceof ApiError && e.network) {
    return (
      <div className="state state-error" role="alert">
        <strong>Backend not reachable on 8101.</strong>
        <p>Start it from the project folder with <code>./run.sh</code>, then retry.</p>
        {onRetry && <button type="button" className="btn" onClick={onRetry}>Retry</button>}
      </div>
    );
  }
  return (
    <div className="state state-error" role="alert">
      <strong>{what ? `${what} failed.` : "Request failed."}</strong>
      <p>{(error as Error)?.message || "Unknown error"}</p>
      {onRetry && <button type="button" className="btn" onClick={onRetry}>Retry</button>}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="state state-empty">{children}</div>;
}

/** Wraps a section: loading → error → children(data). */
export function Section<T>({
  state, what, children,
}: {
  state: { data: T | undefined; error: unknown; loading: boolean; reload: () => void };
  what: string;
  children: (d: T) => ReactNode;
}) {
  if (state.error) return <ErrorState error={state.error} onRetry={state.reload} what={what} />;
  if (state.loading && state.data === undefined) return <Loading what={`Loading ${what.toLowerCase()}`} />;
  if (state.data === undefined) return null;
  return <>{children(state.data)}</>;
}
