import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { SectionRow } from "../lib/api";
import { SectionTree } from "./Library";

const row = (id: number, title: string, status: string): SectionRow =>
  ({ id, title, level: 1, page_from: id, page_to: id, status, source: "toc", chunks: 3, kind: null, service: false } as unknown as SectionRow);

describe("Chapter list", () => {
  it("has a Done checkbox per chapter, checked only for the chapters marked done (owner, 2026-12-11)", () => {
    const html = renderToStaticMarkup(<SectionTree sections={[row(1, "Intro", "open"), row(2, "RSA", "done"), row(3, "DH", "open")]}
      open={null} onOpen={() => {}} onDone={() => {}} />);
    const boxes = html.match(/<input[^>]*type="checkbox"[^>]*>/g) ?? [];
    expect(boxes).toHaveLength(3);
    expect(boxes.map((b) => b.includes('checked=""'))).toEqual([false, true, false]);
    expect(boxes.every((b) => b.includes('title="Done"'))).toBe(true);
    expect(html).not.toContain("I&#x27;m here");
    expect(html).not.toContain("I'm here");
  });

  it("says which chapter the markup found to be an overview: searched, no hooks (#72), unless set to content", () => {
    const ov = { ...row(1, "Introduction", "open"), overview: true } as SectionRow;
    const content = { ...row(2, "Übersicht", "open"), overview: true, kind: "content" } as SectionRow;
    const html = renderToStaticMarkup(<SectionTree sections={[ov, content, row(3, "RSA", "open")]}
      open={null} onOpen={() => {}} onDone={() => {}} />);
    expect(html.match(/overview · no hooks/g) ?? []).toHaveLength(1);
  });
});
