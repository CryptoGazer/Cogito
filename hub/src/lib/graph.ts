/** The Library's section graph (GET /api/graph): a deterministic force layout and neighbour lists.
 *  Edge kinds: embed = similar text (undirected), prereq = a needs b first, same_method = solved the same way. */
export type GNode = {
  id: number; title: string; material_id: number; material: string; ord: number; level: number;
  page_from: number; chunks: number; service: boolean; markup: boolean;
};
export type GEdge = { a: number; b: number; kind: string; weight: number };
export type GraphData = { nodes: GNode[]; edges: GEdge[] };
export type Point = { x: number; y: number };

const MARGIN = 20;

function rng(seed: number) {  // mulberry32: the same picture on every render
  return () => {
    seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Fruchterman–Reingold from a circle in book order; O(n²) per step, fine for a few hundred sections. */
export function layout(nodes: { id: number }[], edges: { a: number; b: number }[], width: number, height: number,
  steps = 300, seed = 7): Map<number, Point> {
  const n = nodes.length;
  const out = new Map<number, Point>();
  if (!n) return out;
  const rand = rng(seed);
  const cx = width / 2, cy = height / 2, r = Math.min(width, height) / 2 - MARGIN;
  const x = new Float64Array(n), y = new Float64Array(n);
  nodes.forEach((_, i) => {
    const a = (2 * Math.PI * i) / n;
    x[i] = cx + r * Math.cos(a) + (rand() - 0.5) * 4;
    y[i] = cy + r * Math.sin(a) + (rand() - 0.5) * 4;
  });
  const index = new Map(nodes.map((nd, i) => [nd.id, i]));
  const links = edges.map((e) => [index.get(e.a), index.get(e.b)]).filter(
    (p): p is [number, number] => p[0] !== undefined && p[1] !== undefined && p[0] !== p[1]);
  const k = Math.sqrt(((width - 2 * MARGIN) * (height - 2 * MARGIN)) / n);
  const dx = new Float64Array(n), dy = new Float64Array(n);
  let temp = width / 10;
  for (let s = 0; s < steps; s++) {
    dx.fill(0); dy.fill(0);
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        const ex = x[i] - x[j], ey = y[i] - y[j];
        const d = Math.max(0.01, Math.hypot(ex, ey));
        const f = (k * k) / d;
        dx[i] += (ex / d) * f; dy[i] += (ey / d) * f;
        dx[j] -= (ex / d) * f; dy[j] -= (ey / d) * f;
      }
    }
    for (const [i, j] of links) {
      const ex = x[i] - x[j], ey = y[i] - y[j];
      const d = Math.max(0.01, Math.hypot(ex, ey));
      const f = (d * d) / k;
      dx[i] -= (ex / d) * f; dy[i] -= (ey / d) * f;
      dx[j] += (ex / d) * f; dy[j] += (ey / d) * f;
    }
    for (let i = 0; i < n; i++) {
      // a weak pull to the centre keeps separate components on the screen
      dx[i] -= (x[i] - cx) * 0.01 * k; dy[i] -= (y[i] - cy) * 0.01 * k;
      const d = Math.max(0.01, Math.hypot(dx[i], dy[i]));
      x[i] = Math.min(width - MARGIN, Math.max(MARGIN, x[i] + (dx[i] / d) * Math.min(d, temp)));
      y[i] = Math.min(height - MARGIN, Math.max(MARGIN, y[i] + (dy[i] / d) * Math.min(d, temp)));
    }
    temp = Math.max(0.5, temp * 0.97);
  }
  nodes.forEach((nd, i) => out.set(nd.id, { x: x[i], y: y[i] }));
  return out;
}

export type Neighbours = { needs: GNode[]; neededBy: GNode[]; sameMethod: GNode[]; similar: GNode[] };

export function neighbours(id: number, edges: GEdge[], byId: Map<number, GNode>): Neighbours {
  const out: Neighbours = { needs: [], neededBy: [], sameMethod: [], similar: [] };
  const add = (list: GNode[], other: number) => {
    const nd = byId.get(other);
    if (nd && !list.includes(nd)) list.push(nd);
  };
  for (const e of edges) {
    if (e.a !== id && e.b !== id) continue;
    const other = e.a === id ? e.b : e.a;
    if (e.kind === "prereq") add(e.a === id ? out.needs : out.neededBy, other);
    else if (e.kind === "same_method") add(out.sameMethod, other);
    else add(out.similar, other);
  }
  return out;
}
