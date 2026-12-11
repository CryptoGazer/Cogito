import { useEffect, useRef, useState } from "react";

import { Thinking } from "../implace/implace";
import { api } from "../lib/api";
import { chunkLines } from "../lib/reader";

const LINE = 21; // px, fixed so the top line follows from scrollTop

/** The reader for Markdown, text and code: numbered lines, the fragment marked, "page" = line. */
export function TextBook({ material, line, chunk }: { material: number; line: number; chunk: number }) {
  const [lines, setLines] = useState<string[] | null>(null);
  const [mark, setMark] = useState<[number, number] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const report = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    let live = true;
    fetch(api.fileUrl(material)).then(async (r) => {
      if (!r.ok) throw new Error(`cannot open the file: ${r.status}`);
      const text = await r.text();
      if (live) setLines(text.replace(/\r\n?/g, "\n").split("\n"));
    }).catch((e) => live && setErr(String(e)));
    return () => { live = false; };
  }, [material]);

  useEffect(() => {
    if (!lines || !Number.isFinite(chunk)) { setMark(null); return; }
    let live = true;
    api.chunk(chunk).then((c) => live && setMark(chunkLines(lines, c.page, c.text)), () => {});
    return () => { live = false; };
  }, [lines, chunk]);

  useEffect(() => {  // land on the line in the address (or on the fragment)
    if (!lines || !box.current) return;
    const target = mark?.[0] ?? (Number.isFinite(line) ? line : 1);
    box.current.scrollTop = Math.max(0, (target - 4) * LINE);
  }, [lines, mark, line]);

  const onScroll = () => {  // A4: where you read, as for PDF pages
    if (!box.current) return;
    const top = Math.floor(box.current.scrollTop / LINE) + 1;
    if (report.current) clearTimeout(report.current);
    report.current = setTimeout(() => { api.reading(material, top).catch(() => {}); }, 1500);
  };

  if (err) return <p className="err caption">{err}</p>;
  if (!lines) return <Thinking label="opening" />;
  return (
    <div ref={box} onScroll={onScroll} className="b-page m-quiet"
      style={{ width: "100%", height: "calc(100vh - 230px)", minHeight: 420, overflow: "auto",
        fontFamily: "var(--mono)", fontSize: 13.5 }}>
      {lines.map((text, i) => {
        const n = i + 1;
        const on = mark != null && n >= mark[0] && n <= mark[1];
        return (
          <div key={n} style={{ display: "flex", height: LINE, lineHeight: `${LINE}px`, whiteSpace: "pre",
            background: on ? "rgb(232 212 138 / 0.22)" : undefined }}>
            <span className="dim" style={{ width: 52, flex: "none", textAlign: "right", paddingRight: 14, userSelect: "none" }}>{n}</span>
            <span style={{ color: "var(--ink)" }}>{text || " "}</span>
          </div>
        );
      })}
    </div>
  );
}
