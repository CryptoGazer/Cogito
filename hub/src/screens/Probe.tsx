import { useEffect, useRef, useState } from "react";

import { Thinking } from "../implace/implace";
import { api, type Params, type ProbeOut } from "../lib/api";
import { decisionWords, markTerms } from "../lib/text";
import { ScreenProbe } from "./ScreenProbe";

const SLIDERS = [
  { key: "z_min", label: "z_min", min: 0, max: 6, step: 0.1 },
  { key: "delta", label: "δ peak", min: 0, max: 4, step: 0.1 },
  { key: "lam", label: "λ history", min: 0, max: 2, step: 0.05 },
] as const;

const EXAMPLE = "Why does a car engine waste most of its fuel as heat? There is a hard limit on how much work any engine can get out of heat.";

const f = (x: number | null | undefined, n = 2) => (x == null ? "—" : x.toFixed(n));

export function Probe() {
  const [text, setText] = useState(EXAMPLE);
  const [topic, setTopic] = useState("");
  const [formulas, setFormulas] = useState("");
  const [useSaved, setUseSaved] = useState(true);
  const [base, setBase] = useState<Params | null>(null);
  const [over, setOver] = useState<Params>({});
  const [out, setOut] = useState<ProbeOut | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const seq = useRef(0);

  useEffect(() => {
    api.params().then(setBase, (e) => setErr(String(e)));
  }, []);

  const run = (o: Params = over) => {
    const n = ++seq.current;
    setBusy(true);
    setErr(null);
    api.probe({
      text, topic, formulas: formulas.split("\n").map((s) => s.trim()).filter(Boolean),
      active: useSaved ? null : [], params: Object.keys(o).length ? o : null,
    }).then((r) => { if (n === seq.current) setOut(r); }, (e) => setErr(String(e)))
      .finally(() => { if (n === seq.current) setBusy(false); });
  };

  // sliders recompute at once (a short debounce keeps the API calm while dragging)
  const timer = useRef<number | undefined>(undefined);
  const slide = (k: string, v: number) => {
    const o = { ...over, [k]: v };
    setOver(o);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => run(o), 120);
  };

  const d = out?.decision;
  const win = d?.section_id ?? null;
  return (
    <>
      <div className="b-head"><h1 className="b-h1">Probe</h1><span className="caption dim">the engine's test stand: a post in, the decision and why out</span></div>
      <div className="cols">
        <section className="panel g-matt">
          <label className="stack caption">post text
            <textarea className="field" value={text} onChange={(e) => setText(e.target.value)} />
          </label>
          <div className="row">
            <label className="stack caption" style={{ flex: 1 }}>topic (optional)
              <input className="field" value={topic} onChange={(e) => setTopic(e.target.value)} />
            </label>
            <label className="stack caption" style={{ flex: 1 }}>formulas, one per line (optional)
              <textarea className="field mono" style={{ minHeight: 38 }} value={formulas} onChange={(e) => setFormulas(e.target.value)} />
            </label>
          </div>
          <label className="row caption" style={{ gap: 6 }}>
            <input type="checkbox" checked={useSaved} onChange={(e) => setUseSaved(e.target.checked)} />
            use the saved “I'm here” sections (off: no progress, first section of each material at 1)
          </label>
          <div className="row">
            <button className="btn primary" onClick={() => run()} disabled={busy || !text.trim()}>Probe</button>
            {busy && <Thinking label="thinking" />}
            <span className="caption dim">a whole screen: drop a screenshot below</span>
          </div>
          {base && (
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {SLIDERS.map((s) => {
                const v = over[s.key] ?? base[s.key];
                return (
                  <label key={s.key} className="slider caption">
                    <span>{s.label}</span>
                    <input type="range" min={s.min} max={s.max} step={s.step} value={v} onChange={(e) => slide(s.key, Number(e.target.value))} />
                    <span className="mono">{v.toFixed(2)}</span>
                  </label>
                );
              })}
              <div className="row caption">
                <button className="btn" disabled={!Object.keys(over).length} onClick={() => { setOver({}); run({}); }}>reset</button>
                <button className="btn" disabled={!Object.keys(over).length}
                  onClick={() => api.setParams(over).then((p) => { setBase(p); setOver({}); }, (e) => setErr(String(e)))}>save as defaults</button>
                <span className="dim">sliders change this probe only until saved</span>
              </div>
            </div>
          )}
          {err && <p className="err caption">{err}</p>}
        </section>

        <section className="panel g-matt">
          {!d && <p className="dim body-sm">Paste a post and press Probe. The answer shows the decision, every rule and every section's numbers.</p>}
          {d && (
            <>
              <p className="verdict">{decisionWords(d, out.section)}</p>
              {out.section && (
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  <p className="caption dim">{out.section.material} · best fragment</p>
                  <p className="text-voice" style={{ fontSize: 14 }}>{out.section.chunk_text}</p>
                  <a className="btn" style={{ alignSelf: "flex-start" }}
                    href={`#reader/${out.section.material_id}/${out.section.page ?? 1}/${d.chunk_id ?? ""}`}>Open in reader</a>
                </div>
              )}
              <div>
                <p className="ui-label dim">RULES</p>
                {d.trace.rules.map((r) => (
                  <p key={r.name} className="row body-sm" style={{ gap: 8 }}>
                    <span className={`badge ${r.passed ? "ok" : "no"}`}>{r.passed ? "pass" : "fail"}</span>
                    <span>{r.name}</span>
                    <span className="caption dim">{r.detail}</span>
                  </p>
                ))}
                <p className="caption dim">median z {f(d.trace.median_z)} · peak {f(d.trace.peak)} · policy {d.policy}</p>
              </div>
              <div>
                <p className="ui-label dim">WHAT THE ENGINE READ · matched terms marked</p>
                <p className="text-voice">
                  {markTerms(d.trace.query_text, d.trace.term_hits).map((p, i) =>
                    p.hit ? <mark key={i} className="term" title={`${p.hit.term} → section ${p.hit.section_id}, weight ${p.hit.weight.toFixed(2)}`}>{p.text}</mark> : <span key={i}>{p.text}</span>,
                  )}
                </p>
              </div>
            </>
          )}
        </section>
      </div>
      {d && (
        <section className="panel g-matt">
          <p className="ui-label dim">SECTIONS · top {d.trace.top.length}</p>
          <table className="grid">
            <thead><tr><th>section</th><th>s (cos)</th><th>z</th><th>w</th><th>e</th><th>route</th><th>page</th></tr></thead>
            <tbody>
              {d.trace.top.map((s) => (
                <tr key={s.section_id} className={s.section_id === win ? "is-win" : ""}>
                  <td>{s.title}</td><td className="mono">{f(s.s, 3)}</td><td className="mono">{f(s.z)}</td>
                  <td className="mono">{f(s.w)}</td><td className="mono">{f(s.e)}</td><td>{s.route}</td><td>{s.page}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="caption dim">z: how far the section's similarity stands above its own background. w: weight from progress. e: evidence; the largest positive e wins.</p>
        </section>
      )}
      <ScreenProbe />
    </>
  );
}
