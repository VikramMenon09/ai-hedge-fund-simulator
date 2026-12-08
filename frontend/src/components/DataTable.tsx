import { useMemo, useState, type ReactNode } from "react";

export interface Col<T> {
  key: string;
  header: string;
  align?: "right" | "left";
  render: (r: T) => ReactNode;
  /** provide to make the column sortable */
  sort?: (r: T) => number | string | null | undefined;
  title?: string;
}

interface Props<T> {
  rows: T[];
  cols: Col<T>[];
  rowKey: (r: T, i: number) => string;
  caption: string;
  defaultSort?: { key: string; dir: "asc" | "desc" };
  pageSize?: number;
  empty?: ReactNode;
  rowClass?: (r: T) => string | undefined;
}

export function DataTable<T>({ rows, cols, rowKey, caption, defaultSort, pageSize, empty, rowClass }: Props<T>) {
  const [sort, setSort] = useState(defaultSort);
  const [page, setPage] = useState(0);

  const sorted = useMemo(() => {
    if (!sort) return rows;
    const col = cols.find((c) => c.key === sort.key);
    if (!col?.sort) return rows;
    const get = col.sort;
    const dir = sort.dir === "asc" ? 1 : -1;
    return [...rows].sort((a, b) => {
      const va = get(a), vb = get(b);
      if (va == null && vb == null) return 0;
      if (va == null) return 1;
      if (vb == null) return -1;
      if (typeof va === "number" && typeof vb === "number") return (va - vb) * dir;
      return String(va).localeCompare(String(vb)) * dir;
    });
  }, [rows, cols, sort]);

  const pages = pageSize ? Math.max(1, Math.ceil(sorted.length / pageSize)) : 1;
  const cur = Math.min(page, pages - 1);
  const view = pageSize ? sorted.slice(cur * pageSize, (cur + 1) * pageSize) : sorted;

  if (rows.length === 0) return <>{empty ?? <p className="muted">Nothing to show.</p>}</>;

  return (
    <>
      <div className="tablewrap" tabIndex={0} role="region" aria-label={caption}>
        <table className="grid">
          <caption className="sr-only">{caption}</caption>
          <thead>
            <tr>
              {cols.map((c) => {
                const active = sort?.key === c.key;
                return (
                  <th
                    key={c.key}
                    scope="col"
                    className={c.align === "right" ? "num" : undefined}
                    aria-sort={active ? (sort!.dir === "asc" ? "ascending" : "descending") : c.sort ? "none" : undefined}
                    title={c.title}
                  >
                    {c.sort ? (
                      <button
                        type="button"
                        className="thbtn"
                        onClick={() => { setSort(active && sort!.dir === "desc" ? { key: c.key, dir: "asc" } : { key: c.key, dir: "desc" }); setPage(0); }}
                      >
                        {c.header}
                        <span aria-hidden="true" className="sortmark">{active ? (sort!.dir === "asc" ? "▴" : "▾") : ""}</span>
                      </button>
                    ) : c.header}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {view.map((r, i) => (
              <tr key={rowKey(r, i + cur * (pageSize ?? 0))} className={rowClass?.(r)}>
                {cols.map((c) => (
                  <td key={c.key} className={c.align === "right" ? "num" : undefined}>{c.render(r)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pageSize && pages > 1 && (
        <div className="pager">
          <button type="button" className="btn btn-sm" disabled={cur === 0} onClick={() => setPage(cur - 1)}>Previous</button>
          <span className="muted" aria-live="polite">Page {cur + 1} of {pages} · {sorted.length} rows</span>
          <button type="button" className="btn btn-sm" disabled={cur >= pages - 1} onClick={() => setPage(cur + 1)}>Next</button>
        </div>
      )}
    </>
  );
}
