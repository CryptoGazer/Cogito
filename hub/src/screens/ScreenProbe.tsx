import { useEffect, useRef, useState } from "react";

import { Thinking } from "../implace/implace";
import { api } from "../lib/api";
import { boxStyle, brief, itemLine, type ScreenOut } from "../lib/screen";
import { decisionWords } from "../lib/text";

/**
 * The eyes on the test stand (M4, T4.5): drop or paste a screenshot; the posts the VLM (or OCR) found are drawn
 * over it, each with what the engine thought, and the screen's decision. The picture is only shown from memory
 * (an object URL) and sent as the request body; nothing is saved.
 */
export function ScreenProbe() {
  const [url, setUrl] = useState<string | null>(null);
  const [out, setOut] = useState<ScreenOut | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [ocrOnly, setOcrOnly] = useState(false);
  const [hover, setHover] = useState<number | null>(null);
  const pick = useRef<HTMLInputElement>(null);
  const last = useRef<Blob | null>(null);

  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);

  const send = (pic: Blob | null | undefined, only = ocrOnly) => {
    if (!pic || !pic.type.startsWith("image/")) { if (pic) setErr("That is not a picture."); return; }
    last.current = pic;
    setUrl((old) => { if (old) URL.revokeObjectURL(old); return URL.createObjectURL(pic); });
    setBusy(true); setErr(null); setOut(null);
    api.probeScreen(pic, only).then(setOut, (e) => setErr(String(e))).finally(() => setBusy(false));
  };

  useEffect(() => {  // Ctrl V anywhere on Probe: the screenshot from the clipboard
    const onPaste = (e: ClipboardEvent) => {
      const file = [...(e.clipboardData?.files ?? [])].find((f) => f.type.startsWith("image/"));
      if (file) { e.preventDefault(); send(file); }
    };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  });

  const d = out?.decision ?? null;
  return (
    <section className="panel g-matt" onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => { e.preventDefault(); send(e.dataTransfer.files[0]); }}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <p className="ui-label dim">SCREENSHOT · the eyes</p>
        <div className="row" style={{ gap: 12 }}>
          <label className="caption dim row"><input type="checkbox" checked={ocrOnly}
            onChange={(e) => { setOcrOnly(e.target.checked); if (last.current) send(last.current, e.target.checked); }} /> OCR only</label>
          <button className="btn" onClick={() => pick.current?.click()}>Choose a screenshot</button>
          <input ref={pick} type="file" accept="image/*" hidden onChange={(e) => { send(e.target.files?.[0]); e.target.value = ""; }} />
        </div>
      </div>
      {!url && <p className="dim body-sm">Drop a screenshot here or press Ctrl V. The posts found on it are outlined, each with the engine's verdict.</p>}
      {err && <p className="err caption">{err}</p>}
      {busy && <Thinking label="looking" />}
      {out && (
        <p className="caption dim">
          {out.source === "none" ? "nothing read" : `read by ${out.source === "vlm" ? "the VLM" : "OCR"}`}
          {out.error ? ` · ${out.error}` : ""} · {out.items.length} posts ·{" "}
          {Object.entries(out.timings).map(([k, v]) => `${k} ${Math.round(v * 1000)} ms`).join(" · ")}
        </p>
      )}
      {url && (
        <div style={{ position: "relative", alignSelf: "flex-start", maxWidth: "100%" }}>
          <img src={url} alt="screenshot" style={{ display: "block", maxWidth: "100%", borderRadius: 8 }} />
          {out?.items.map((it, i) => {
            const st = boxStyle(it.box, out.width, out.height);
            if (!st) return null;
            const won = i === out.item && it.decision?.action === "show";
            return (
              <div key={i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}
                title={`${it.text_seen}\n${it.decision ? itemLine(brief(it.decision)) : ""}`}
                style={{ position: "absolute", ...st, borderRadius: 6,
                  outline: `${won || hover === i ? 3 : 1.5}px solid ${won ? "var(--ok)" : "rgb(var(--fg-rgb) / 0.75)"}`,
                  background: hover === i ? "rgb(var(--fg-rgb) / 0.08)" : "transparent" }}>
                <span className="caption" style={{ position: "absolute", left: -2, top: -22, padding: "0 6px", borderRadius: 6,
                  background: "rgb(var(--bg-rgb) / 0.85)", color: "var(--strong)" }}>{i + 1}</span>
              </div>
            );
          })}
        </div>
      )}
      {out && out.items.length > 0 && (
        <table className="grid">
          <thead><tr><th>#</th><th>post</th><th>kind</th><th>verdict</th></tr></thead>
          <tbody>
            {out.items.map((it, i) => (
              <tr key={i} className={i === out.item ? "is-win" : ""} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
                <td>{i + 1}</td>
                <td>{it.topic && <b>{it.topic}: </b>}{it.text_seen}{it.formulas.length > 0 && <span className="mono"> [{it.formulas.join("; ")}]</span>}</td>
                <td>{it.kind}</td>
                <td className="caption">{it.decision ? itemLine(brief(it.decision)) : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {d && <p className="verdict">{decisionWords(d, out?.section ?? null)}</p>}
    </section>
  );
}
