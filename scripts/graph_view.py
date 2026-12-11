"""Draw the Library section graph as one self-contained HTML page (no network, no dependencies).

    uv run python scripts/graph_view.py --db ~/most-data-dev/most.db --out ~/most-data-dev/graph.html
    open ~/most-data-dev/graph.html

Nodes are sections (size = number of chunks, colour = chapter or material, ring = markup done,
grey = service section without chunks). Edges: embed (similar meaning, grey), prereq (needed for,
orange arrow), same_method (blue). Run it before and after markup + refresh_library to compare.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import time
from pathlib import Path

CHAPTER = re.compile(r"^\s*(?:chapter\s+)?(\d+)[.\s]", re.IGNORECASE)


def graph_data(db_path: Path) -> dict:
    db = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    nodes = []
    for sid, title, material, markup, summary, chunks in db.execute(
            "select s.id, s.title, m.title, s.markup, s.summary, "
            "(select count(*) from chunk c where c.section_id = s.id) "
            "from section s join material m on m.id = s.material_id order by s.material_id, s.ord"):
        m = CHAPTER.match(title)
        nodes.append({"id": sid, "title": title, "material": material, "markup": markup,
                      "summary": summary or "", "chunks": chunks,
                      "group": f"{material} · ch {m[1]}" if m else material})
    edges = [{"a": a, "b": b, "kind": kind, "w": round(w, 3)}
             for a, b, kind, w in db.execute("select a, b, kind, weight from edge_sim")]
    return {"nodes": nodes, "edges": edges, "made": time.strftime("%Y-%m-%d %H:%M"), "db": str(db_path)}


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Library graph</title>
<style>
  body { margin: 0; background: #0f1115; color: #d8dbe2; font: 13px/1.4 -apple-system, system-ui, sans-serif; }
  #bar { position: fixed; top: 0; left: 0; right: 0; padding: 8px 12px; background: #161a21ee;
         display: flex; gap: 16px; align-items: center; flex-wrap: wrap; border-bottom: 1px solid #262b35; z-index: 2; }
  #bar b { color: #fff; } label { cursor: pointer; user-select: none; }
  #info { position: fixed; right: 12px; top: 56px; width: 340px; max-height: 80vh; overflow: auto;
          background: #161a21f2; border: 1px solid #262b35; border-radius: 8px; padding: 10px 12px; display: none; z-index: 2; }
  #info h3 { margin: 0 0 6px; font-size: 14px; color: #fff; } #info li { margin: 2px 0; }
  .k-embed { color: #8a93a6; } .k-prereq { color: #f0a040; } .k-same_method { color: #5fa8ff; }
  svg { display: block; width: 100vw; height: 100vh; cursor: grab; }
</style></head><body>
<div id="bar">
  <span><b>Library graph</b> · <span id="counts"></span> · <span id="made"></span></span>
  <label><input type="checkbox" class="kind" value="embed" checked> <span class="k-embed">embed</span></label>
  <label><input type="checkbox" class="kind" value="prereq" checked> <span class="k-prereq">prereq →</span></label>
  <label><input type="checkbox" class="kind" value="same_method" checked> <span class="k-same_method">same_method</span></label>
  <label>min weight <input id="minw" type="range" min="0" max="1" step="0.01" value="0"> <span id="minwv">0.00</span></label>
  <label><input type="checkbox" id="labels"> all labels</label>
  <input id="find" placeholder="find section…" style="background:#0f1115;color:#d8dbe2;border:1px solid #333;border-radius:4px;padding:3px 6px">
</div>
<div id="info"></div>
<svg id="svg"><defs><marker id="arrow" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="6" markerHeight="6" orient="auto">
  <path d="M0,0 L10,5 L0,10 z" fill="#f0a040"/></marker></defs><g id="view"><g id="E"></g><g id="N"></g></g></svg>
<script>
const D = __DATA__;
const NS = "http://www.w3.org/2000/svg", svg = document.getElementById("svg"), view = document.getElementById("view");
const W = innerWidth, H = innerHeight;
const groups = [...new Set(D.nodes.map(n => n.group))];
const color = g => `hsl(${(groups.indexOf(g) * 137.5) % 360} 65% 60%)`;
const byId = new Map(D.nodes.map((n, i) => [n.id, Object.assign(n, {
  x: W / 2 + Math.cos(i) * 250 * Math.random(), y: H / 2 + Math.sin(i) * 250 * Math.random(), vx: 0, vy: 0})]));
const E = D.edges.filter(e => byId.has(e.a) && byId.has(e.b));
document.getElementById("made").textContent = D.made;
const kinds = {}; E.forEach(e => kinds[e.kind] = (kinds[e.kind] || 0) + 1);
document.getElementById("counts").textContent = `${D.nodes.length} sections, ` +
  Object.entries(kinds).map(([k, v]) => `${v} ${k}`).join(", ") +
  `, ${D.nodes.filter(n => n.markup === "done").length} marked up`;

// force layout: repulsion between all nodes, springs along edges, gravity to the centre
for (let it = 0; it < 400; it++) {
  const t = 1 - it / 400;
  for (const a of D.nodes) for (const b of D.nodes) if (a !== b) {
    let dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy + 0.01;
    const f = 900 / d2; a.vx += dx * f; a.vy += dy * f;
  }
  for (const e of E) {
    const a = byId.get(e.a), b = byId.get(e.b), dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) + 0.01;
    const f = (d - 60) * 0.02 * (e.kind === "embed" ? e.w : 1);
    a.vx += dx / d * f; a.vy += dy / d * f; b.vx -= dx / d * f; b.vy -= dy / d * f;
  }
  for (const n of D.nodes) {
    n.vx += (W / 2 - n.x) * 0.002; n.vy += (H / 2 - n.y) * 0.002;
    n.x += Math.max(-20, Math.min(20, n.vx)) * t; n.y += Math.max(-20, Math.min(20, n.vy)) * t; n.vx *= 0.5; n.vy *= 0.5;
  }
}

const el = (tag, attrs, parent) => { const x = document.createElementNS(NS, tag);
  for (const k in attrs) x.setAttribute(k, attrs[k]); parent.appendChild(x); return x; };
const edgeEls = E.map(e => {
  const a = byId.get(e.a), b = byId.get(e.b);
  const stroke = e.kind === "prereq" ? "#f0a040" : e.kind === "same_method" ? "#5fa8ff" : "#59606e";
  e.el = el("line", {x1: a.x, y1: a.y, x2: b.x, y2: b.y, stroke, "stroke-width": e.kind === "embed" ? 0.4 + 2 * e.w : 1.6,
    "stroke-opacity": e.kind === "embed" ? 0.25 + 0.5 * e.w : 0.9, ...(e.kind === "prereq" ? {"marker-end": "url(#arrow)"} : {})},
    document.getElementById("E"));
  return e;
});
const N = document.getElementById("N");
for (const n of D.nodes) {
  const r = n.chunks ? 3 + Math.sqrt(n.chunks) * 1.6 : 3;
  n.g = el("g", {transform: `translate(${n.x},${n.y})`, style: "cursor:pointer"}, N);
  n.c = el("circle", {r, fill: n.chunks ? color(n.group) : "#3a3f4a", stroke: n.markup === "done" ? "#fff" : "none",
    "stroke-width": 2}, n.g);
  n.t = el("text", {x: r + 3, y: 4, fill: "#c9ccd4", "font-size": 10, display: "none"}, n.g);
  n.t.textContent = n.title;
  n.g.addEventListener("mouseenter", () => n.t.setAttribute("display", "inline"));
  n.g.addEventListener("mouseleave", () => { if (!document.getElementById("labels").checked && sel !== n) n.t.setAttribute("display", "none"); });
  n.g.addEventListener("click", ev => { ev.stopPropagation(); select(n); });
}

let sel = null;
function visible(e) {
  const on = [...document.querySelectorAll(".kind")].filter(c => c.checked).map(c => c.value);
  return on.includes(e.kind) && (e.kind !== "embed" || e.w >= +document.getElementById("minw").value);
}
function redraw() {
  const near = new Set();
  for (const e of edgeEls) {
    const v = visible(e), hit = sel && (e.a === sel.id || e.b === sel.id);
    e.el.setAttribute("display", v ? "inline" : "none");
    e.el.style.opacity = sel ? (hit ? 1 : 0.06) : "";
    if (v && hit) { near.add(e.a); near.add(e.b); }
  }
  for (const n of D.nodes) n.g.style.opacity = sel && !near.has(n.id) && n !== sel ? 0.2 : 1;
}
function select(n) {
  sel = n; redraw();
  const info = document.getElementById("info"); info.style.display = "block";
  const rel = edgeEls.filter(e => visible(e) && (e.a === n.id || e.b === n.id))
    .map(e => ({e, o: byId.get(e.a === n.id ? e.b : e.a), out: e.a === n.id}))
    .sort((x, y) => y.e.w - x.e.w);
  const esc = s => s.replace(/[&<>]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;"}[c]));
  info.innerHTML = `<h3>${esc(n.title)}</h3><div>${esc(n.material)} · ${n.chunks} chunks · markup: ${n.markup}</div>` +
    (n.summary ? `<p><i>${esc(n.summary)}</i></p>` : "") +
    `<ul>${rel.map(r => `<li class="k-${r.e.kind}">${r.e.kind === "prereq" ? (r.out ? "needs → " : "needed by ← ") : ""}` +
      `${esc(r.o.title)} <span style="color:#777">${r.e.kind === "embed" ? r.e.w.toFixed(2) : r.e.kind}</span></li>`).join("")}</ul>`;
}
svg.addEventListener("click", () => { sel = null; document.getElementById("info").style.display = "none"; redraw(); });
document.querySelectorAll(".kind").forEach(c => c.addEventListener("change", redraw));
document.getElementById("minw").addEventListener("input", e => { document.getElementById("minwv").textContent = (+e.target.value).toFixed(2); redraw(); });
document.getElementById("labels").addEventListener("change", e => D.nodes.forEach(n => n.t.setAttribute("display", e.target.checked ? "inline" : "none")));
document.getElementById("find").addEventListener("change", e => {
  const q = e.target.value.toLowerCase(), n = D.nodes.find(n => n.title.toLowerCase().includes(q)); if (n) select(n); });

// pan and zoom
let k = 1, tx = 0, ty = 0, drag = null;
const apply = () => view.setAttribute("transform", `translate(${tx},${ty}) scale(${k})`);
svg.addEventListener("wheel", e => { e.preventDefault(); const f = e.deltaY < 0 ? 1.1 : 1 / 1.1;
  tx = e.clientX - (e.clientX - tx) * f; ty = e.clientY - (e.clientY - ty) * f; k *= f; apply(); }, {passive: false});
svg.addEventListener("mousedown", e => drag = {x: e.clientX - tx, y: e.clientY - ty});
addEventListener("mousemove", e => { if (drag) { tx = e.clientX - drag.x; ty = e.clientY - drag.y; apply(); } });
addEventListener("mouseup", () => drag = null);
redraw();
</script></body></html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", type=Path, required=True, help="Library SQLite database (opened read-only)")
    ap.add_argument("--out", type=Path, required=True, help="HTML file to write")
    args = ap.parse_args()
    data = json.dumps(graph_data(args.db), ensure_ascii=False).replace("</", "<\\/")
    args.out.write_text(PAGE.replace("__DATA__", data), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
