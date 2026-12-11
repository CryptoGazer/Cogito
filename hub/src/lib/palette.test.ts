import { describe, expect, it } from "vitest";

import type { SearchHit } from "./api";
import { hitHref, paletteRows, step } from "./palette";

const hit = (chunk_id: number, material_id: number, section: string, score: number, page = 1): SearchHit => ({
  chunk_id, material_id, section, score, page, material: `Book ${material_id}`, subject: "Physics", snippet: "",
});

describe("step", () => {
  it("moves down and up and wraps around", () => {
    expect(step(0, "ArrowDown", 3)).toBe(1);
    expect(step(2, "ArrowDown", 3)).toBe(0);
    expect(step(0, "ArrowUp", 3)).toBe(2);
  });
  it("stays at 0 when there are no rows", () => {
    expect(step(0, "ArrowDown", 0)).toBe(0);
  });
});

describe("paletteRows", () => {
  it("keeps one row per section of a book: the best fragment, in score order", () => {
    const rows = paletteRows([hit(1, 1, "Heat Engines", 0.9), hit(2, 1, "Heat Engines", 0.8), hit(3, 1, "Entropy", 0.7), hit(4, 2, "Heat Engines", 0.6)]);
    expect(rows.map((r) => r.chunk_id)).toEqual([1, 3, 4]);
  });
  it("shows at most `max` rows", () => {
    const many = Array.from({ length: 9 }, (_, i) => hit(i, 1, `S${i}`, 1 - i / 10));
    expect(paletteRows(many, 6)).toHaveLength(6);
  });
});

describe("hitHref", () => {
  it("opens the reader on the fragment's page with the fragment marked", () => {
    expect(hitHref(hit(7, 3, "Waves", 0.5, 12))).toBe("#reader/3/12/7");
  });
});
