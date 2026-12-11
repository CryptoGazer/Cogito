import { describe, expect, it } from "vitest";
import { decisionWords, markTerms, matchLines, normalize, REASON_WORDS } from "./text";

describe("markTerms", () => {
  it("splits text into plain and marked parts by hit offsets", () => {
    const parts = markTerms("the heat engine works", [{ term: "heat engine", section_id: 1, weight: 0.8, start: 4, end: 15 }]);
    expect(parts).toEqual([
      { text: "the ", hit: null },
      { text: "heat engine", hit: { term: "heat engine", section_id: 1, weight: 0.8, start: 4, end: 15 } },
      { text: " works", hit: null },
    ]);
  });
  it("keeps the whole text when there are no hits", () => {
    expect(markTerms("abc", [])).toEqual([{ text: "abc", hit: null }]);
  });
  it("ignores overlapping and out-of-range hits and unsorted input", () => {
    const h = (start: number, end: number) => ({ term: "x", section_id: 1, weight: 1, start, end });
    const parts = markTerms("abcdefgh", [h(4, 6), h(0, 2), h(1, 3), h(7, 99)]);
    expect(parts.map((p) => [p.text, !!p.hit])).toEqual([["ab", true], ["cd", false], ["ef", true], ["gh", false]]);
  });
});

describe("normalize", () => {
  it("lowercases, joins hyphenated breaks and collapses spaces", () => {
    expect(normalize("Ther-\nmo  Dynamics\n")).toBe("thermo dynamics");
  });
});

describe("matchLines", () => {
  const chunk = "The Carnot cycle is the most efficient heat engine cycle allowed by physical laws.";
  it("marks PDF lines that appear inside the chunk", () => {
    expect(matchLines(["The Carnot cycle is the most", "efficient heat engine cycle", "Chapter 4 Summary"], chunk)).toEqual([true, true, false]);
  });
  it("does not mark short lines that match by accident", () => {
    expect(matchLines(["the", "cycle", "4"], chunk)).toEqual([false, false, false]);
  });
  it("marks nothing for an empty chunk", () => {
    expect(matchLines(["The Carnot cycle is the most"], "")).toEqual([false]);
  });
});

describe("decisionWords", () => {
  it("names the section and page for show", () => {
    expect(decisionWords({ action: "show", reason: "ok" }, { title: "Heat engines", page: 12 })).toBe("Show: Heat engines, p. 12");
  });
  it("names the reason in words for wait", () => {
    expect(decisionWords({ action: "wait", reason: "no_peak" }, null)).toBe(`Wait: ${REASON_WORDS.no_peak}`);
  });
  it("has words for every engine reason", () => {
    for (const r of ["ok", "no_text", "no_library", "model_error", "below_background", "no_peak", "short_text", "weak_term_only", "all_closed"])
      expect(REASON_WORDS[r]).toBeTruthy();
  });
});

import { groupLines } from "./text";

describe("groupLines", () => {
  const it_ = (str: string, x: number, y: number, w: number, h = 10) => ({ str, x, y, w, h });
  it("joins pieces on one baseline left to right, and boxes them", () => {
    const lines = groupLines([it_("engine", 60, 100, 40), it_("The heat", 0, 100.5, 50), it_("Next line", 0, 120, 60)]);
    expect(lines.map((l) => l.text)).toEqual(["The heat engine", "Next line"]);
    expect(lines[0]).toMatchObject({ x: 0, y: 100, w: 100, h: 10 });
  });
  it("skips empty pieces", () => {
    expect(groupLines([it_("  ", 0, 0, 5), it_("word", 0, 0, 20)]).map((l) => l.text)).toEqual(["word"]);
  });
});
