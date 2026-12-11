import { useEffect, useMemo, useState } from "react";

import { Thinking } from "../implace/implace";
import { api, type Library as Lib } from "../lib/api";
import { layout, neighbours, type GEdge, type GNode, type GraphData } from "../lib/graph";

const W = 760, H = 520;
const KINDS = [
  ["embed", "Similar", "rgb(var(--fg-rgb) / 0.28)", ""],
  ["prereq", "Needs first", "var(--ok)", ""],
  ["same_method", "Same method", "var(--needle)", "5 4"],
] as const;
const style = (kind: string) => KINDS.find(([k]) => k === kind) ?? KINDS[0];

/** The section graph of the Library: similar sections, prerequisites and shared methods. */
export function Graph() {
  const [lib, setLib] = useState<Lib | null>(null);
  const [material, setMaterial] = useState<number | null>(null);
  const [related, setRelated] = useState(true);
  const [data, setData] = useState<GraphData | null>(null);
  const [kinds, setKinds] = useState<Set<string>>(new Set(KINDS.map(([k]) => k)));
  const [selected, setSelected] = useState<number | null>(null);
  const [summary, setSummary] = useState<string | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.library().then((l) => {
      setLib(l);
      setMaterial((m) => m ?? l.subjects.flatMap((s) => s.materials)[0]?.id ?? null);
    }, (e) => setError(String(e)));
  }, []);
  useEffect(() => {
    if (material == null) return;
    let active = true;
    setData(null); setSelected(null);
    setError("");
    api.graph(material, related).then((graph) => { if (active) setData(graph); },
      (e) => { if (active) setError(String(e)); });
    return () => { active = false; };
  }, [material, related]);
  useEffect(() => {
    setSummary(null);
    if (selected == null) return;
    let live = true;
    api.section(selected).then((s) => live && setSummary(s.markup.summary), () => {});
    return () => { live = false; };
  }, [selected]);

  const books = lib?.subjects.flatMap((s) => s.materials) ?? [];
  const byId = useMemo(() => new Map((data?.nodes ?? []).map((n) => [n.id, n])), [data]);
  const node = selected == null ? null : byId.get(selected) ?? null;
  const relatedBooks = books.filter((b) => b.id !== material && data?.nodes.some((n) => n.material_id === b.id));
  const toggle = (k: string) => setKinds((prev) => {
    const next = new Set(prev);
    if (next.has(k)) next.delete(k); else next.add(k);
    return next;
  });

  return (
    <>
      <div className="b-head">
        <h1 className="b-h1">Graph</h1>
        {data && <span className="caption dim">{data.nodes.length} sections · {data.edges.length} links</span>}
      </div>
      {error && <p className="err caption">{error}</p>}
      <div className="b-chips">
        {books.map((b) => (
          <button key={b.id} className="b-chip" aria-pressed={material === b.id}
            onClick={() => setMaterial(b.id)}>{b.title}</button>
        ))}
      </div>
      <div className="b-chips">
        {books.length > 1 && <button className="b-chip" aria-pressed={related} onClick={() => setRelated(!related)}>Across books</button>}
        {KINDS.map(([k, label, color, dash]) => (
          <button key={k} className="b-chip" aria-pressed={kinds.has(k)} onClick={() => toggle(k)}>
            <svg width="22" height="8" aria-hidden="true"><line x1="1" y1="4" x2="21" y2="4" stroke={color} strokeWidth="2" strokeDasharray={dash} /></svg> {label}
          </button>
        ))}
      </div>
      {relatedBooks.length > 0 && <div className="b-chips">
        <span className="caption dim">Related books</span>
        {relatedBooks.map((b) => <button key={b.id} className="b-chip" onClick={() => setMaterial(b.id)}>{b.title}</button>)}
      </div>}
      {!books.length && lib && <p className="caption dim">No books yet: add a PDF in the Library.</p>}
      {material != null && !data && !error && <Thinking label="loading" />}
      {data && (
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", alignItems: "flex-start" }}>
          <GraphView data={data} kinds={kinds} selected={selected} onSelect={setSelected} material={material} />
          {node && <SectionLinks node={node} edges={data.edges} byId={byId} summary={summary} onSelect={setSelected} />}
        </div>
      )}
      <p className="caption dim">Similar: close in meaning (by embeddings). Needs first / Same method: from markup. Filled dot: marked up. Faint dot: service section, never matched.</p>
    </>
  );
}

export function GraphView({ data, kinds, selected, onSelect, material }: {
  data: GraphData; kinds: Set<string>; selected: number | null; onSelect: (id: number | null) => void;
  material?: number | null;
}) {
  const pos = useMemo(() => layout(data.nodes, data.edges, W, H), [data]);
  const edges = data.edges.filter((e) => kinds.has(e.kind));
  const near = new Set(selected == null ? [] : edges.flatMap((e) => (e.a === selected ? [e.b] : e.b === selected ? [e.a] : [])));
  const labels = data.nodes.length <= 40;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Section graph" onClick={() => onSelect(null)} className="m-quiet"
      style={{ width: "100%", maxWidth: W, height: "auto", flex: "1 1 520px" }}>
      <defs>
        <marker id="g-arrow" viewBox="0 0 10 10" refX="16" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M0 0L10 5L0 10z" fill="var(--ok)" />
        </marker>
      </defs>
      {edges.map((e) => {
        const a = pos.get(e.a), b = pos.get(e.b);
        if (!a || !b) return null;
        const [, , color, dash] = style(e.kind);
        const on = selected != null && (e.a === selected || e.b === selected);
        return <line key={`${e.kind}-${e.a}-${e.b}`} data-kind={e.kind} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={color}
          strokeWidth={on ? 2.4 : 1.2} strokeDasharray={dash} opacity={selected == null || on ? 1 : 0.25}
          markerEnd={e.kind === "prereq" ? "url(#g-arrow)" : undefined} />;
      })}
      {data.nodes.map((n) => {
        const p = pos.get(n.id)!;
        const on = n.id === selected || near.has(n.id);
        const external = material != null && n.material_id !== material;
        return (
          <g key={n.id} transform={`translate(${p.x} ${p.y})`} style={{ cursor: "pointer" }}
            onClick={(ev) => { ev.stopPropagation(); onSelect(n.id); }}>
            <title>{`${n.title}${external ? ` · ${n.material}` : ""}${n.service ? " · service" : ""}`}</title>
            <circle r={n.id === selected ? 8 : 5.5} fill={n.markup ? "var(--ink)" : "transparent"} stroke="var(--ink)"
              strokeWidth="1.4" strokeDasharray={external ? "2 2" : undefined} opacity={n.service ? 0.3 : selected == null || on ? 1 : 0.45} />
            {(labels || on) && <text x="9" y="4" fontSize="11" fill="var(--ink)" opacity={n.service ? 0.4 : 0.85}>{n.title.slice(0, 40)}</text>}
          </g>
        );
      })}
    </svg>
  );
}

export function SectionLinks({ node, edges, byId, summary, onSelect }: {
  node: GNode; edges: GEdge[]; byId: Map<number, GNode>; summary: string | null; onSelect: (id: number) => void;
}) {
  const nb = neighbours(node.id, edges, byId);
  const list = (label: string, items: GNode[]) => items.length > 0 && (
    <div>
      <p className="ui-label dim">{label.toUpperCase()} · {items.length}</p>
      {items.map((n) => <button key={n.id} className="b-chip" onClick={() => onSelect(n.id)}>
        {n.title}{n.material_id !== node.material_id ? ` · ${n.material}` : ""}
      </button>)}
    </div>
  );
  return (
    <aside className="m-quiet panel" style={{ flex: "1 1 220px", display: "flex", flexDirection: "column", gap: 10 }}>
      <b>{node.title}</b>
      <span className="caption dim">
        {node.material} · p. {node.page_from} · {node.service ? "service section" : `${node.chunks} fragments`}
        {node.markup ? " · marked up" : ""}
      </span>
      {summary && <p className="body-sm">{summary}</p>}
      <a className="caption" href={`#reader/${node.material_id}/${node.page_from}/`}>Open in the reader</a>
      {list("Needs first", nb.needs)}
      {list("Needed by", nb.neededBy)}
      {list("Same method", nb.sameMethod)}
      {list("Similar", nb.similar)}
    </aside>
  );
}
