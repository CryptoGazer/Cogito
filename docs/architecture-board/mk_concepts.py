"""Build the concept pages of the board (glossary, stack, library, engine, hub, tests).

Usage: python mk_concepts.py            (all pages)
       python mk_concepts.py engine     (one page)

Content lives in concepts.py (plain Python data): each page has lanes of nodes, edges and
explanations. This file only draws: a diagram whose arrows are laid out in the browser,
and under it one drop-down per node (click a node to open its drop-down).

Text uses a small markdown: **bold**, `code`, "- " lists, "| a | b |" tables, blank line = paragraph.
"""
import html
import re
import sys

from concepts import PAGES
from tabs import nav

KINDS = {
    "in": "вход",
    "step": "шаг",
    "rule": "правило / проверка",
    "data": "данные",
    "out": "выход",
    "stub": "заглушка (ещё не настоящее)",
    "ui": "экран",
    "api": "адрес API",
}


def inline(t: str) -> str:
    t = html.escape(t, quote=False)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    return t


def md(text: str) -> str:
    out = []
    for block in re.split(r"\n\s*\n", text.strip("\n")):
        lines = [l.strip() for l in block.strip().splitlines()]
        if not lines:
            continue
        if all(l.startswith("- ") for l in lines):
            out.append("<ul>" + "".join(f"<li>{inline(l[2:])}</li>" for l in lines) + "</ul>")
        elif all(l.startswith("|") for l in lines):
            rows = [[c.strip() for c in l.strip("|").split("|")] for l in lines if not re.fullmatch(r"\|[\s:|-]+\|", l)]
            head = "".join(f"<th>{inline(c)}</th>" for c in rows[0])
            body = "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in rows[1:])
            out.append(f"<table><tr>{head}</tr>{body}</table>")
        else:
            out.append("<p>" + "<br>".join(inline(l) for l in lines) + "</p>")
    return "\n".join(out)


def details(item: dict, top: bool) -> str:
    kind = item.get("k", "")
    badge = '<span class="badge">stub</span>' if kind == "stub" else ""
    sub = f' <span class="sub">{inline(item["s"])}</span>' if item.get("s") else ""
    more = "".join(details({"id": f'{item["id"]}-{i}', "t": m[0], "body": m[1], "more": m[2] if len(m) > 2 else []}, False)
                   for i, m in enumerate(item.get("more", [])))
    cls = f"d-{kind}" if top else "inner"
    return (f'<details id="d-{item["id"]}" class="{cls}"><summary><b>{inline(item["t"])}</b>{badge}{sub}</summary>'
            f'<div class="body">{md(item.get("body", ""))}{more}</div></details>')


def pop_template(item: dict) -> str:
    """Hidden content of the pop-up shown next to a block when it is clicked (no scrolling)."""
    badge = '<span class="badge">stub</span>' if item.get("k") == "stub" else ""
    sub = f'<div class="sub">{inline(item["s"])}</div>' if item.get("s") else ""
    more = "".join(details({"id": f'p-{item["id"]}-{i}', "t": m[0], "body": m[1], "more": m[2] if len(m) > 2 else []}, False)
                   for i, m in enumerate(item.get("more", [])))
    return (f'<template id="x-{item["id"]}"><div class="ph"><b>{inline(item["t"])}</b>{badge}{sub}</div>'
            f'<div class="body">{md(item.get("body", ""))}{more}</div></template>')


POP_CSS = """
.pop{position:absolute;z-index:50;display:none;width:min(600px,92vw);max-height:72vh;overflow:auto;background:#fff;
  border:1.5px solid var(--ink);border-radius:12px;box-shadow:0 12px 40px rgba(0,0,0,.18);padding:12px 16px 14px;
  font-family:inherit;font-size:15px;line-height:1.55;color:var(--ink);text-align:left}
.pop .ph{padding-right:28px;margin-bottom:4px;font-size:17px}.pop .ph .sub{font-size:14px;color:var(--muted);margin-top:2px}
.pop .px{position:absolute;top:8px;right:10px;border:0;background:none;font-size:22px;line-height:1;cursor:pointer;color:var(--muted)}
.pop .body{padding:0}.pop .body p{margin:8px 0}.pop .body ul{margin:6px 0;padding-left:22px}
.pop .body table{border-collapse:collapse;margin:8px 0;font-size:14px}
.pop .body th,.pop .body td{text-align:left;padding:5px 10px;border-bottom:1px solid var(--line);vertical-align:top}
.pop code{font-family:ui-monospace,Consolas,monospace;font-size:13px;background:#f1efe9;padding:1px 4px;border-radius:4px}
.pop details{background:#fcfbf8;border:1px solid var(--line);border-radius:10px;margin:8px 0}
.pop details>summary{cursor:pointer;padding:8px 12px;font-size:15px}.pop details>summary .sub{color:var(--muted);font-size:13px;margin-left:6px}
.pop details .body{padding:2px 14px 10px 22px}
.sel{outline:2.5px solid var(--ink)!important;outline-offset:2px}
.xrow{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:16px 0 0}.xl{color:var(--muted);font-size:14px;margin-right:4px}
.xbtn{font:inherit;font-size:14px;padding:6px 12px;border:1.5px solid var(--line);background:#fff;border-radius:999px;cursor:pointer}
.xbtn:hover{border-color:var(--ink)}
"""

POP_JS = """
const pop = document.createElement("div"); pop.className = "pop"; document.body.appendChild(pop);
let popFor = null;
function closePop() { pop.style.display = "none"; if (popFor) popFor.classList.remove("sel"); popFor = null; }
function openPop(n) {
  const t = document.getElementById("x-" + n.dataset.id); if (!t) return;
  if (popFor === n) { closePop(); return; }
  closePop(); popFor = n; n.classList.add("sel");
  pop.innerHTML = '<button class="px" title="закрыть (Esc)">×</button>' + t.innerHTML;
  pop.style.display = "block"; pop.scrollTop = 0;
  const r = n.getBoundingClientRect(), W = pop.offsetWidth, H = pop.offsetHeight, gap = 12;
  let x = r.right + gap; if (x + W > innerWidth - 8) x = r.left - gap - W; if (x < 8) x = Math.min(innerWidth - W - 8, Math.max(8, r.left));
  let y = r.top; if (y + H > innerHeight - 8) y = innerHeight - H - 8; if (y < 8) y = 8;
  pop.style.left = (x + scrollX) + "px"; pop.style.top = (y + scrollY) + "px";
}
document.addEventListener("click", e => {
  if (e.target.closest(".pop .px")) { closePop(); return; }
  if (e.target.closest(".pop")) return;
  const n = e.target.closest("[data-id]");
  if (n && document.getElementById("x-" + n.dataset.id)) { openPop(n); return; }
  closePop();
});
document.addEventListener("keydown", e => { if (e.key === "Escape") closePop(); });
"""


def extras(items: list) -> str:
    """Explanations without a block on the diagram: buttons under it that open the same pop-up."""
    if not items:
        return ""
    btns = "".join(f'<button class="xbtn" data-id="{i["id"]}">{inline(i["t"])}</button>' for i in items)
    return f'<div class="xrow"><span class="xl">Ещё:</span>{btns}</div>'


def node(n: dict | None) -> str:
    if n is None:
        return '<div class="spacer"></div>'
    badge = '<span class="badge">stub</span>' if n.get("k") == "stub" else ""
    sub = f'<span class="ns">{inline(n["s"])}</span>' if n.get("s") else ""
    return f'<button class="node k-{n.get("k", "step")}" data-id="{n["id"]}"><span class="nt">{inline(n["t"])}{badge}</span>{sub}</button>'


def flow_html(p: dict) -> tuple[str, list]:
    """A straight top-to-bottom flow: inputs on the left, steps and their results down the middle, a worked
    example on the right. Every block opens its explanation in a pop-up. Returns (html, nodes used)."""
    pool = {n["id"]: n for l in p.get("lanes", []) for n in l["nodes"] if n}
    pool.update({n["id"]: n for n in p.get("flow_nodes", [])})
    used, rows = [], []

    def take(i):
        n = pool[i]
        if n not in used:
            used.append(n)
        return n

    def card(n, num=""):
        typ = f'<span class="ft">{inline(n["type"])}</span>' if n.get("type") else ""
        sub = f'<span class="ns">{inline(n["s"])}</span>' if n.get("s") else ""
        badge = '<span class="badge">stub</span>' if n.get("k") == "stub" else ""
        return (f'<button class="node fnode k-{n.get("k", "step")}" data-id="{n["id"]}">'
                f'<span class="nt">{num}{inline(n["t"])}{badge}</span>{typ}{sub}</button>')

    for k, r in enumerate(p["flow"]):
        ins = "".join(card(take(i)) for i in r.get("in", []))
        arrow = '<span class="fa">→</span>' if ins else ""
        num = f'<span class="fnum">{k + 1}</span>'
        rows.append(f'<div class="fr"><div class="fin">{ins}</div><div class="fh">{arrow}</div>'
                    f'<div class="fsp">{card(take(r["step"]), num)}</div><div class="fex"></div></div>')
        if r.get("out"):
            o = take(r["out"])
            ex = f'<div class="exc">{md(o["ex"])}</div>' if o.get("ex") else ""
            rows.append(f'<div class="fr"><div class="fin"></div><div class="fh"></div>'
                        f'<div class="fsp"><span class="fd">↓</span>{card(o)}{'<span class="fd">↓</span>' if k < len(p["flow"]) - 1 else ""}</div>'
                        f'<div class="fex">{ex}</div></div>')
        elif k < len(p["flow"]) - 1:
            rows.append('<div class="fr"><div class="fin"></div><div class="fh"></div><div class="fsp"><span class="fd">↓</span></div><div class="fex"></div></div>')
    return '<div class="flow">' + "".join(rows) + "</div>", used


FLOW_CSS = """
.flow{background:#fff;border:1.5px solid var(--line);border-radius:14px;padding:22px 24px}
.fr{display:grid;grid-template-columns:270px 34px 400px minmax(0,1fr);gap:0 14px;align-items:center}
.fin{display:flex;flex-direction:column;gap:8px}.fh{text-align:center}.fa{font-size:26px;color:#8d8a83}
.fsp{display:flex;flex-direction:column;align-items:center;position:relative}
.fd{font-size:22px;line-height:1;color:#8d8a83;padding:4px 0}
.fnum{display:inline-flex;width:20px;height:20px;margin-right:8px;border-radius:50%;background:var(--ink);color:#fff;font-size:11px;font-weight:700;align-items:center;justify-content:center;vertical-align:1px}
.node.fnode{width:100%;min-height:0}
.node.fnode .ft{font-size:13px;color:var(--ink);font-family:ui-monospace,Consolas,monospace;background:rgba(255,255,255,.65);border-radius:4px;padding:1px 5px;align-self:flex-start}
.fex .exc{font-size:13px;line-height:1.45;color:var(--ink)}
.fex .exc p{margin:0 0 4px}.fex .exc table{border-collapse:collapse}
.fex .exc th,.fex .exc td{text-align:left;padding:2px 10px 2px 0;border-bottom:1px solid var(--line);font-variant-numeric:tabular-nums}
.fex .exc code{font-family:ui-monospace,Consolas,monospace;font-size:12px;background:#f1efe9;padding:0 3px;border-radius:3px}
"""


def page(p: dict) -> str:
    lanes = "".join(
        f'<div class="lane"><div class="lt">{inline(l["title"]).replace(chr(10), "<br>")}</div><div class="ln">{"".join(node(n) for n in l["nodes"])}</div></div>'
        for l in p["lanes"])
    edges = []
    for l in p["lanes"]:
        if l.get("chain", True):
            ids = [n["id"] for n in l["nodes"] if n]
            edges += [[a, b, ""] for a, b in zip(ids, ids[1:])]
    edges += [list(e) + [""] * (3 - len(e)) for e in p.get("edges", [])]
    known = {n["id"] for l in p["lanes"] for n in l["nodes"] if n}
    for a, b, _ in edges:
        assert a in known and b in known, f'{p["slug"]}: edge {a} -> {b} names an unknown node'
    flow, flow_nodes = flow_html(p) if p.get("flow") else ("", [])
    if flow:
        edges = []
    used = sorted({n.get("k", "step") for n in (flow_nodes or [n for l in p["lanes"] for n in l["nodes"] if n])})
    labels = {**KINDS, **p.get("kinds", {})}
    legend = "".join(f'<span class="lg"><i class="sw k-{k}"></i>{labels[k]}</span>' for k in used)
    items = (flow_nodes or [n for l in p["lanes"] for n in l["nodes"] if n]) + p.get("extra", [])
    import json
    return f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><title>Cogito — {html.escape(p["tab"])}</title>
<link rel="stylesheet" href="style.css"><link rel="stylesheet" href="concepts.css"><style>{POP_CSS}{FLOW_CSS}</style></head>
<body class="cp">{nav(p["slug"] + ".html")}
<main>
<h1>{inline(p["title"])}</h1>
<div class="lead">{md(p["lead"])}</div>
<div class="legend">{legend}<span class="lg hint">клик по блоку — объяснение рядом с ним (Esc — закрыть)</span></div>
{flow or f'<div class="diagram" id="dia">{lanes}<svg class="edges" id="edges"></svg></div>'}
{extras(p.get("extra", []))}
{"".join(pop_template(i) for i in items)}
<p class="src">Источник: <code>concepts.py</code> → <code>python mk_concepts.py</code>. Держится в одном состоянии с кодом и <code>docs/3-architecture.md</code>.</p>
</main>
<script>
const EDGES = {json.dumps(edges, ensure_ascii=False)};
const dia = document.getElementById("dia"), svg = document.getElementById("edges");
function box(id) {{
  const el = dia.querySelector(`[data-id="${{id}}"]`), d = dia.getBoundingClientRect(), r = el.getBoundingClientRect();
  return {{x: r.left - d.left, y: r.top - d.top, w: r.width, h: r.height}};
}}
function draw() {{
  if (!dia) return;
  svg.setAttribute("width", dia.scrollWidth); svg.setAttribute("height", dia.scrollHeight);
  let s = '<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M0,0 L10,5 L0,10 z"/></marker></defs>';
  for (const [a, b, label] of EDGES) {{
    const p = box(a), q = box(b);
    let x1, y1, x2, y2, path;
    const sameRow = Math.abs(p.y - q.y) < 8;
    if (sameRow && q.x > p.x && q.x - (p.x + p.w) < 80) {{
      x1 = p.x + p.w; y1 = p.y + p.h / 2; x2 = q.x; y2 = q.y + q.h / 2;
      path = `M${{x1}},${{y1}} L${{x2}},${{y2}}`;
    }} else if (sameRow) {{
      x1 = p.x + p.w / 2; y1 = Math.max(p.y + p.h, q.y + q.h); x2 = q.x + q.w / 2; y2 = y1;
      y1 = p.y + p.h; y2 = q.y + q.h;
      const low = Math.max(y1, y2) + 16;
      path = `M${{x1}},${{y1}} C${{x1}},${{low}} ${{x2}},${{low}} ${{x2}},${{y2}}`;
      y1 = y2 = low;
    }} else {{
      const down = q.y > p.y;
      x1 = p.x + p.w / 2; y1 = down ? p.y + p.h : p.y; x2 = q.x + q.w / 2; y2 = down ? q.y : q.y + q.h;
      const k = Math.max(30, Math.abs(y2 - y1) / 2) * (down ? 1 : -1);
      path = `M${{x1}},${{y1}} C${{x1}},${{y1 + k}} ${{x2}},${{y2 - k}} ${{x2}},${{y2}}`;
    }}
    s += `<path d="${{path}}" marker-end="url(#ah)"/>`;
    if (label) s += `<text x="${{(x1 + x2) / 2}}" y="${{(y1 + y2) / 2 - 4}}">${{label}}</text>`;
  }}
  svg.innerHTML = s;
}}
{POP_JS}
window.addEventListener("resize", draw); document.fonts.ready.then(draw); draw();
</script>
</body></html>
"""


if __name__ == "__main__":
    want = set(sys.argv[1:])
    for p in PAGES:
        if want and p["slug"] not in want:
            continue
        open(f'{p["slug"]}.html', "w", encoding="utf-8").write(page(p))
        print("wrote", f'{p["slug"]}.html')
