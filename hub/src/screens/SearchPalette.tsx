import { errorText } from "../lib/status";
import { useEffect, useRef, useState } from "react";

import { api, type SearchHit } from "../lib/api";
import { hitHref, paletteRows, step } from "../lib/palette";

/**
 * Search as a pop-up over the page (the final variant): the rail's lens button or Ctrl K opens it, Esc or a click outside closes it.
 * Rows are sections by meaning, closest first; Enter or a click opens the reader on the fragment.
 */
export function SearchPalette({ onClose }: { onClose: () => void }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<SearchHit[] | null>(null);
  const [sel, setSel] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const field = useRef<HTMLInputElement>(null);

  useEffect(() => field.current?.focus(), []);

  useEffect(() => {
    if (!q.trim()) { setRows(null); return; }
    const t = setTimeout(() => {
      api.search(q).then((r) => { setRows(paletteRows(r.hits)); setSel(0); setErr(null); }, (e) => setErr(errorText(e)));
    }, 200);
    return () => clearTimeout(t);
  }, [q]);

  const open = (h: SearchHit) => { window.location.hash = hitHref(h); onClose(); };
  const key = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") { e.preventDefault(); onClose(); }
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); setSel((s) => step(s, e.key as "ArrowDown", rows?.length ?? 0)); }
    else if (e.key === "Enter" && rows?.[sel]) { e.preventDefault(); open(rows[sel]); }
  };

  return (
    <>
      <div className="p-catch" onClick={onClose} aria-hidden="true" />
      <div className="p-wrap">
        <div className="m-pal-under" aria-hidden="true" style={{ position: "absolute", inset: 18, borderRadius: 12 }} />
        <div role="dialog" aria-label="Find in the books" className="m-liq p-box" onKeyDown={key}>
          <label className="p-field">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" style={{ color: "var(--ink-soft)", flex: "none" }} strokeWidth="1.6" strokeLinecap="round" aria-hidden="true">
              <circle cx="11" cy="11" r="6.5" /><path d="M16 16l4 4" />
            </svg>
            <input ref={field} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find in your books by meaning"
              aria-label="Query" role="combobox" aria-expanded={!!rows?.length} aria-controls="p-rows"
              aria-activedescendant={rows?.length ? `p-row-${sel}` : undefined} />
            <span className="p-key">Esc</span>
          </label>
          {err && <p className="err caption" style={{ padding: "6px 14px" }}>{err}</p>}
          {rows && !rows.length && <p className="p-empty">Nothing found.</p>}
          <div id="p-rows" role="listbox" aria-label="Results">
            {rows?.map((h, i) => (
              <button key={h.chunk_id} id={`p-row-${i}`} role="option" aria-selected={i === sel}
                className={`p-row ${i === sel ? "is-on" : ""}`} onMouseEnter={() => setSel(i)} onClick={() => open(h)}>
                <span className="p-title">{h.section}</span>
                <span className="p-meta">{h.material} · p. {h.page}</span>
              </button>
            ))}
          </div>
        </div>
      </div>
    </>
  );
}

/** Opens and closes the pop-up with Ctrl K (or Cmd K) anywhere in the hub. */
export function useSearchKey(toggle: () => void) {
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); toggle(); }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [toggle]);
}
