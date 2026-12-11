"""Build an HTML board from a JSON description.

Usage: python gen.py board.json [out.html]
The JSON is either a list of {"id", "data"} elements (board.json) or
{"meta": {"W", "H", "OX", "OY", "title"}, "els": [...]} (pipeline.json).
"""
import json, html, os, re, sys

from explain import EXPLAIN
from mk_concepts import POP_CSS, POP_JS, pop_template

src = sys.argv[1]
dst = sys.argv[2] if len(sys.argv) > 2 else "index.html"
raw = json.load(open(src, encoding="utf-8"))
meta = raw.get("meta", {}) if isinstance(raw, dict) else {}
board = raw["els"] if isinstance(raw, dict) else raw
els = {e["id"]: e["data"] for e in board}
OX, OY = meta.get("OX", 460), meta.get("OY", 330)   # shift: the board starts at negative x/y
W, H = meta.get("W", 2472), meta.get("H", 2230)
TITLE = meta.get("title", "Cogito — архитектура")
DD = EXPLAIN.get(os.path.basename(dst), [])
DD_IDS = {n["id"] for n in DD}
missing = DD_IDS - set(els)
assert not missing, f"explain.py names unknown board elements: {sorted(missing)}"
COL = {"gray": "var(--gray)", "orange": "var(--risk)", "white": "#fff", "ink": "var(--ink)"}

def md(t):
    t = html.escape(t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    return t.replace("\n", "<br>")

def box(d):
    return d["x"] + OX, d["y"] + OY, d.get("w", 0), d.get("h", 0)

num = lambda k: int(re.sub(r"\D", "", k) or 0)
order = sorted(els, key=lambda k: (els[k]["type"] != "container", num(k)))
out = []
for k in order:
    d = els[k]; t = d["type"]
    if t == "container":
        x, y, w, h = box(d)
        out.append(f'<section class="sec" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px"><h2>{md(d["text"])}</h2></section>')
    elif t == "text":
        x, y = d["x"] + OX, d["y"] + OY
        wrap = f'width:{d["wrap"]}px;' if "wrap" in d else "white-space:nowrap;"
        dd = f' has-dd" data-id="{k}' if k in DD_IDS else ""
        out.append(f'<div class="txt {d.get("size","body")}{dd}" style="left:{x}px;top:{y}px;{wrap}">{md(d["text"])}</div>')
    elif t == "shape":
        x, y, w, h = box(d)
        kind = d.get("kind", "rounded")
        fill = COL.get(d.get("color"), "var(--gray)")
        st = f'left:{x}px;top:{y}px;width:{w}px;height:{h}px;--fill:{fill};'
        if d.get("color") == "ink": st += "color:#fff;"
        if d.get("textAlign") == "left": st += "text-align:left;justify-content:flex-start;"
        bg = '<svg class="dia" viewBox="0 0 100 100" preserveAspectRatio="none"><polygon points="50,0 100,50 50,100 0,50"/></svg>' if kind == "diamond" else ""
        dd = f' has-dd" data-id="{k}' if k in DD_IDS else ""
        out.append(f'<div class="node {kind} {d.get("size","body")}{dd}" style="{st}">{bg}<span>{md(d.get("text",""))}</span></div>')
    elif t == "table":
        x, y = d["x"] + OX, d["y"] + OY
        cols = sorted(d["cols"], key=lambda c: d["cols"][c]["at"])
        rows = sorted(d["rows"].values(), key=lambda r: r["at"])
        cg = "".join(f'<col style="width:{d["cols"][c]["w"]}px">' for c in cols)
        body = ""
        for i, r in enumerate(rows):
            tag = "th" if i == 0 else "td"
            body += "<tr>" + "".join(f"<{tag}>{md(r.get(c,''))}</{tag}>" for c in cols) + "</tr>"
        out.append(f'<table class="tbl" style="left:{x}px;top:{y}px"><colgroup>{cg}</colgroup>{body}</table>')

def side(d, s):
    x, y, w, h = box(d)
    return {"left": (x, y + h / 2), "right": (x + w, y + h / 2), "top": (x + w / 2, y), "bottom": (x + w / 2, y + h)}[s]

lines, labels = [], []
for k in order:
    d = els[k]
    if d["type"] != "arrow": continue
    x1, y1 = side(els[d["from"]], d["fromSide"]); x2, y2 = side(els[d["to"]], d["toSide"])
    ms = ' marker-start="url(#hs)"' if d.get("head") == "both" else ""
    dash = ' stroke-dasharray="6 5"' if d.get("dash") else ""
    lines.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" marker-end="url(#he)"{ms}{dash}/>')
    if d.get("label"):
        labels.append(f'<div class="lbl" style="left:{(x1+x2)/2}px;top:{(y1+y2)/2}px">{md(d["label"])}</div>')

svg = (f'<svg class="wires" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
       '<defs><marker id="he" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9" orient="auto"><path d="M0,0 L10,5 L0,10 z"/></marker>'
       '<marker id="hs" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="9" markerHeight="9" orient="auto"><path d="M10,0 L0,5 L10,10 z"/></marker></defs>'
       + "".join(lines) + "</svg>")
css = open("style.css", encoding="utf-8").read()
# drop-down styles from the concept pages (only the rules that do not touch the board's own .node)
css += "\n" + "\n".join(l for l in open("concepts.css", encoding="utf-8").read().splitlines()
                       if l.startswith((".dd", ".tools", ".badge", "@keyframes")))
css += """
.has-dd{cursor:pointer}.node.has-dd:hover,.txt.has-dd:hover{outline:2px solid var(--ink);outline-offset:2px;border-radius:8px}
.ddwrap{max-width:1280px;margin:40px auto 140px;padding:0 32px;font-family:inherit}
.ddwrap h2{font-size:28px;margin:0 0 6px}.ddwrap .hint{color:var(--muted);font-size:15px;margin:0 0 10px}
.hintbar{position:fixed;top:12px;left:20px;z-index:5;font-size:13px;background:#fff;padding:4px 10px;border-radius:6px;border:1px solid var(--line);color:var(--muted)}
"""
from tabs import nav as _nav
nav = _nav(dst)
dd_html = ""
if DD:
    dd_html = ('<div class="hintbar">клик по блоку — объяснение рядом с ним (Esc — закрыть)</div>'
               + "".join(pop_template(n) for n in DD)
               + '<script>' + POP_JS + '</script>')
    css += POP_CSS
page = f'''<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><title>{html.escape(TITLE)}</title>
<style>
{css}
</style></head>
<body>{nav}<div class="board" style="width:{W}px;height:{H}px">
{chr(10).join(out)}
{svg}
{chr(10).join(labels)}
</div>
{dd_html}
</body></html>'''
open(dst, "w", encoding="utf-8").write(page)
print("wrote", dst)
