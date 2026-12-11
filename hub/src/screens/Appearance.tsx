import { useEffect } from "react";

import { BACKDROPS, BACKDROP_NOTE, type Backdrop } from "../lib/backdrop";
import { Icon } from "../lib/icons";
import type { Theme } from "../lib/theme";

type Props = { theme: Theme; backdrop: Backdrop; onTheme: (t: Theme) => void; onBackdrop: (b: Backdrop) => void; onReset: () => void; onClose: () => void };

const label = (s: string) => s[0].toUpperCase() + s.slice(1);

/** Appearance (design "08 — UX 3"): the app theme and the background; changes show at once, as you read. */
export function Appearance({ theme, backdrop, onTheme, onBackdrop, onReset, onClose }: Props) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);
  return (
    <section className="ap-panel" role="dialog" aria-label="Appearance">
      <header className="ap-head">
        <h2>Appearance</h2>
        <button className="b-iconbtn" aria-label="Close" onClick={onClose}><Icon name="close" size={16} /></button>
      </header>
      <div className="ap-group">
        <h3>App theme</h3>
        <p>Applies across Cogito.</p>
        <div className="ap-grid" role="radiogroup" aria-label="App theme">
          {(["light", "night"] as Theme[]).map((t) => (
            <button key={t} role="radio" aria-checked={theme === t} className="ap-opt" onClick={() => onTheme(t)}>{label(t)}</button>
          ))}
        </div>
      </div>
      <div className="ap-group">
        <h3>Background</h3>
        <p>Preview changes as you read.</p>
        <div className="ap-grid" role="radiogroup" aria-label="Background">
          {BACKDROPS.map((b) => (
            <button key={b} role="radio" aria-checked={backdrop === b} className="ap-opt" onClick={() => onBackdrop(b)}>{label(b)}</button>
          ))}
        </div>
        <p className="ap-note">{BACKDROP_NOTE[backdrop]}</p>
      </div>
      <footer className="ap-foot">
        <button className="b-chip" onClick={onReset}>Reset defaults</button>
        <button className="ap-done" onClick={onClose}>Done</button>
      </footer>
    </section>
  );
}
