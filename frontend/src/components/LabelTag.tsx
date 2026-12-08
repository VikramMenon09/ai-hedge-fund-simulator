import type { DataLabel, Source } from "../api/types";
import { fmtDateTime } from "../lib/format";

interface Props {
  label?: DataLabel | string | null;
  source?: Source | null;
  /** extra tooltip lines, e.g. a data hash */
  note?: string;
}

const isYahoo = (s?: Source | null) => !!s && /yahoo/i.test(`${s.name ?? ""} ${s.url ?? ""}`);

export function LabelTag({ label, source, note }: Props) {
  if (!label) return null;
  const tip = [
    `Label: ${label}`,
    source ? `Source: ${source.name}` : "Source: not provided by API",
    source?.url ? `URL: ${source.url}` : null,
    source?.retrieved_at ? `Retrieved: ${fmtDateTime(source.retrieved_at)}` : null,
    note ?? null,
  ].filter(Boolean).join("\n");
  return (
    <span className="tags">
      <span className={`tag tag-${label}`} tabIndex={0} title={tip} aria-label={tip.replace(/\n/g, ". ")}>
        {label}
      </span>
      {isYahoo(source) && (
        <span className="tag tag-warn" tabIndex={0} title="Yahoo Finance chart endpoint: unofficial and undocumented. It may change or break without notice.">
          unofficial source
        </span>
      )}
    </span>
  );
}
