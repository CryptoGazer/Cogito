import { describe, expect, it } from "vitest";

import { layout, neighbours, type GEdge, type GNode } from "./graph";

const node = (id: number, ord = id): GNode => ({
  id, title: `S${id}`, material_id: 1, material: "Book", ord, level: 1, page_from: id, chunks: 3, service: false, markup: false,
});
const nodes = [1, 2, 3, 4, 5, 6].map((i) => node(i));
const edges: GEdge[] = [
  { a: 1, b: 2, kind: "embed", weight: 0.8 }, { a: 2, b: 3, kind: "embed", weight: 0.7 },
  { a: 4, b: 5, kind: "embed", weight: 0.9 }, { a: 5, b: 6, kind: "same_method", weight: 1 },
  { a: 3, b: 1, kind: "prereq", weight: 1 },
];
const dist = (p: Map<number, { x: number; y: number }>, a: number, b: number) =>
  Math.hypot(p.get(a)!.x - p.get(b)!.x, p.get(a)!.y - p.get(b)!.y);

describe("graph layout", () => {
  it("is the same every time and stays inside the frame", () => {
    const a = layout(nodes, edges, 600, 400);
    const b = layout(nodes, edges, 600, 400);
    expect([...a.entries()]).toEqual([...b.entries()]);
    for (const { x, y } of a.values()) {
      expect(x).toBeGreaterThanOrEqual(20); expect(x).toBeLessThanOrEqual(580);
      expect(y).toBeGreaterThanOrEqual(20); expect(y).toBeLessThanOrEqual(380);
    }
  });

  it("puts linked sections closer than unlinked ones", () => {
    const p = layout(nodes, edges, 600, 400);
    const linked = edges.map((e) => dist(p, e.a, e.b));
    const unlinked = [[1, 5], [2, 6], [3, 4], [1, 6]].map(([a, b]) => dist(p, a, b));
    const mean = (v: number[]) => v.reduce((s, x) => s + x, 0) / v.length;
    expect(mean(linked)).toBeLessThan(mean(unlinked));
  });

  it("handles no nodes and one node", () => {
    expect(layout([], [], 600, 400).size).toBe(0);
    const one = layout([node(9)], [], 600, 400).get(9)!;
    expect(Number.isFinite(one.x) && Number.isFinite(one.y)).toBe(true);
  });
});

describe("neighbours", () => {
  it("reads prerequisites in both directions and keeps the kinds apart", () => {
    const byId = new Map(nodes.map((n) => [n.id, n]));
    const n3 = neighbours(3, edges, byId);
    expect(n3.needs.map((n) => n.id)).toEqual([1]);
    expect(n3.similar.map((n) => n.id)).toEqual([2]);
    expect(neighbours(1, edges, byId).neededBy.map((n) => n.id)).toEqual([3]);
    expect(neighbours(6, edges, byId).sameMethod.map((n) => n.id)).toEqual([5]);
  });
});
