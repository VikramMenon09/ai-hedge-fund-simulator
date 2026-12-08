import { useId, useState } from "react";

/** Keyboard-accessible "?" toggle that reveals help text inline. */
export function Help({ text, label = "Help" }: { text: string; label?: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <span className="help">
      <button
        type="button"
        className="help-btn"
        title={text}
        aria-label={`${label}: ${text}`}
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((o) => !o)}
      >
        ?
      </button>
      {open && <span id={id} className="help-text" role="note">{text}</span>}
    </span>
  );
}
