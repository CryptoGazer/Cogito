import { describe, expect, it } from "vitest";

import { boldParts, closeTab, highlightPattern, highlightPhrases, openTab, progressOf, rememberZoom, zoomOnOpen } from "./shelf";

describe("open book tabs", () => {
  it("adds a book once, newest last", () => {
    expect(openTab([], 3)).toEqual([3]);
    expect(openTab([1, 3], 3)).toEqual([1, 3]);
    expect(openTab([1, 3], 5)).toEqual([1, 3, 5]);
  });

  it("keeps at most six tabs, dropping the oldest", () => {
    expect(openTab([1, 2, 3, 4, 5, 6], 7)).toEqual([2, 3, 4, 5, 6, 7]);
  });

  it("closing a tab removes only it", () => {
    expect(closeTab([1, 3, 5], 3)).toEqual([1, 5]);
    expect(closeTab([1], 9)).toEqual([1]);
  });
});

describe("reading progress", () => {
  it("is the share of pages reached, 0 when unknown", () => {
    expect(progressOf(undefined)).toBe(0);
    expect(progressOf({ page: 1, pages: 0 })).toBe(0);
    expect(progressOf({ page: 50, pages: 200 })).toBeCloseTo(0.25);
    expect(progressOf({ page: 300, pages: 200 })).toBe(1);
  });
});

describe("query words in a snippet", () => {
  it("marks every query word, case-insensitive, keeping the text", () => {
    const parts = boldParts("…the Carnot cycle sets the limit of carnot engines…", "carnot limit");
    expect(parts.map((p) => p.text).join("")).toBe("…the Carnot cycle sets the limit of carnot engines…");
    expect(parts.filter((p) => p.bold).map((p) => p.text)).toEqual(["Carnot", "limit", "carnot"]);
  });

  it("ignores short and stop words", () => {
    expect(boldParts("the cat is here", "the is").every((p) => !p.bold)).toBe(true);
  });
});

describe("phrases to find a fragment on its page", () => {
  it("takes sentences long enough to be unique, at most four", () => {
    const text = "Short. A heat engine takes heat from a hot reservoir and turns part into work. " +
      "The Carnot cycle is the most efficient cycle allowed. Its efficiency depends only on two temperatures. " +
      "No real engine reaches the Carnot efficiency because of friction. Extra sentence here that is long enough too.";
    const p = highlightPhrases(text);
    expect(p.length).toBeLessThanOrEqual(4);
    expect(p[0]).toBe("A heat engine takes heat from a hot reservoir and turns part into work");
    expect(p.every((x) => x.length >= 24 && x.length <= 90)).toBe(true);
  });

  it("leaves out formulas, split umlauts and ligatures: the page's text layer reads them differently (#70)", () => {
    // a LaTeX script as the library extracts it (made-up text in its style): «gew¨ahlt», «ﬁ», vectors with combining arrows
    const text = "wir kartesische Basisvektoren⃗ e1 =⃗b1 b1⃗ e2 = ∓⃗b2 b2⃗ e3 =⃗k k konstruieren, wobei das Vorzeichen ∓so gew¨ahlt wird. " +
      "Danach folgt ein ganz normaler Satz ohne Formeln und ohne Sonderzeichen. ∂ ∂θ(Fθ sin θ) + ﬁktive Ladung q.";
    expect(highlightPhrases(text)).toEqual(["konstruieren, wobei das Vorzeichen", "Danach folgt ein ganz normaler Satz ohne Formeln und ohne Sonderzeichen"]);
  });

  it("a fragment of formulas only has nothing to mark", () => {
    expect(highlightPhrases("∂ ∂θ(Fθ sin θ) + 1 r2 sin ϑ ∂ ∂ϑ = ⃗B · d⃗F")).toEqual([]);
    expect(highlightPattern("∂ ∂θ(Fθ sin θ) + 1 r2 sin ϑ")).toBeNull();
  });

  it("the search pattern lets anything that is not a letter stand between the words", () => {
    expect(highlightPattern("Danach folgt ein ganz normaler Satz. Noch ein zweiter Satz ohne Formeln hier."))
      .toBe("Danach\\W+folgt\\W+ein\\W+ganz\\W+normaler\\W+Satz|Noch\\W+ein\\W+zweiter\\W+Satz\\W+ohne\\W+Formeln\\W+hier");
  });

  it("cuts a long sentence to its first words", () => {
    const long = Array.from({ length: 40 }, (_, i) => `word${i}`).join(" ") + ".";
    const [p] = highlightPhrases(long);
    expect(p.startsWith("word0 word1")).toBe(true);
    expect(p.length).toBeLessThanOrEqual(90);
  });
});

describe("the zoom each book was left at", () => {
  it("a book never zoomed opens fitted to the width", () => {
    expect(zoomOnOpen({}, 4)).toEqual({ mode: "fit-width" });
  });

  it("a zoom set by hand comes back as that level", () => {
    const all = rememberZoom({}, 4, 1.75, "custom");
    expect(zoomOnOpen(all, 4)).toEqual({ level: 1.75 });
    expect(zoomOnOpen(all, 5)).toEqual({ mode: "fit-width" });
  });

  it("a fit mode comes back as the mode, so it fits the window it opens in", () => {
    expect(zoomOnOpen(rememberZoom({}, 4, 0.8, "fit-page"), 4)).toEqual({ mode: "fit-page" });
  });

  it("garbage in storage falls back to fitting the width", () => {
    expect(zoomOnOpen({ 4: { level: -1, mode: "custom" } } as never, 4)).toEqual({ mode: "fit-width" });
    expect(zoomOnOpen({ 4: "x" } as never, 4)).toEqual({ mode: "fit-width" });
  });
});
