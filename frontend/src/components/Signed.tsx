import { signClass, signMark } from "../lib/format";

/** Value with sign colour AND a shape marker, so sign never relies on colour. */
export function Signed({ v, text }: { v: number | null | undefined; text: string }) {
  const mark = signMark(v);
  return (
    <span className={signClass(v)}>
      {mark && <span className={`sign ${mark === "\u25B2" ? "up" : "down"}`} aria-hidden="true" />}
      {text}
    </span>
  );
}
