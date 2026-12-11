import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { GraphData } from "../lib/graph";
import { GraphView, SectionLinks } from "./Graph";

const data: GraphData = {
  nodes: [
    { id: 1, title: "Determinants", material_id: 1, material: "LA", ord: 0, level: 1, page_from: 1, chunks: 2, service: false, markup: true },
    { id: 2, title: "Eigenvalues", material_id: 1, material: "LA", ord: 1, level: 1, page_from: 2, chunks: 3, service: false, markup: false },
    { id: 3, title: "Index", material_id: 1, material: "LA", ord: 2, level: 1, page_from: 9, chunks: 0, service: true, markup: false },
  ],
  edges: [{ a: 2, b: 1, kind: "prereq", weight: 1 }, { a: 1, b: 2, kind: "embed", weight: 0.6 }],
};

describe("Graph", () => {
  it("draws every section with its title and only the edge kinds that are switched on", () => {
    const all = renderToStaticMarkup(<GraphView data={data} kinds={new Set(["embed", "prereq", "same_method"])} selected={null} onSelect={() => {}} />);
    expect(all).toContain("<title>Determinants</title>");
    expect(all).toContain("<title>Index · service</title>");
    expect(all.match(/data-kind="prereq"/g)).toHaveLength(1);
    expect(all.match(/data-kind="embed"/g)).toHaveLength(1);

    const prereqOnly = renderToStaticMarkup(<GraphView data={data} kinds={new Set(["prereq"])} selected={null} onSelect={() => {}} />);
    expect(prereqOnly).not.toContain('data-kind="embed"');
  });

  it("lists what a section needs first and what is similar, with links to the reader", () => {
    const byId = new Map(data.nodes.map((n) => [n.id, n]));
    const html = renderToStaticMarkup(<SectionLinks node={data.nodes[1]} edges={data.edges} byId={byId} summary="How to find eigenvalues." onSelect={() => {}} />);
    expect(html).toContain("NEEDS FIRST · 1");
    expect(html).toContain("Determinants");
    expect(html).toContain("How to find eigenvalues.");
    expect(html).toContain('href="#reader/1/2/"');
  });

  it("identifies which other book contains a related section", () => {
    const external = { ...data.nodes[0], id: 8, material_id: 2, material: "Worked Examples" };
    const byId = new Map([...data.nodes, external].map((n) => [n.id, n]));
    const edges = [{ a: external.id, b: 2, kind: "embed", weight: 0.8 }];
    const html = renderToStaticMarkup(<SectionLinks node={data.nodes[1]} edges={edges} byId={byId} summary={null} onSelect={() => {}} />);
    expect(html).toMatch(/Determinants[^<]*Worked Examples/);
  });
});
