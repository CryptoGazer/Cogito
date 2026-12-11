import { describe, expect, it } from "vitest";

import { markOnPage, nextRoute, shouldLand, type PageSearch } from "./readerNav";

describe("Going to a page of the open book (docs/bugs.md #52)", () => {
  it("every hash change is a new navigation, even back to a hash seen before", () => {
    let r = nextRoute({ hash: "#reader/2/1/", nav: 0 }, "#reader/2/4/");
    expect(r).toEqual({ hash: "#reader/2/4/", nav: 1 });
    r = nextRoute(r, "#reader/2/1/");
    r = nextRoute(r, "#reader/2/1/");   // the reader replaced the address with the page you flipped to, then a link back
    expect(r.nav).toBe(3);
  });

  it("the reader goes to the page once per navigation, as soon as the book has pages", () => {
    expect(shouldLand(null, 0, 0)).toBe(false);   // the book is still opening
    expect(shouldLand(null, 0, 7)).toBe(true);
    expect(shouldLand(0, 0, 7)).toBe(false);      // already there: flipping pages is not undone
    expect(shouldLand(0, 1, 7)).toBe(true);       // a new link in the same open book
  });
});

/** A stand-in for EmbedPDF's search: pages are searched in slices from `from`, hits stream in, cancel keeps them. */
class FakeSearch implements PageSearch {
  hits: { pageIndex: number }[] = [];
  searched: number[] = [];
  listeners: (() => void)[] = [];
  cancelled = false;
  constructor(private pages: number, private hitPages: number[], private slice = 2) {}
  onProgressChanged(fn: () => void) { this.listeners.push(fn); return () => { this.listeners = this.listeners.filter((f) => f !== fn); }; }
  cancel() { this.cancelled = true; }
  async search(_q: { text: string; regex?: boolean }, o?: { from?: number }) {
    const order = Array.from({ length: this.pages }, (_, i) => (i + (o?.from ?? 0)) % this.pages);
    for (let i = 0; i < order.length && !this.cancelled; i += this.slice) {
      for (const p of order.slice(i, i + this.slice)) {
        this.searched.push(p);
        if (this.hitPages.includes(p)) this.hits.push({ pageIndex: p });
      }
      this.listeners.forEach((f) => f());
    }
    return { status: this.cancelled ? "cancelled" : "complete", hitCount: this.hits.length } as const;
  }
  listHits(f?: { page?: number }) { return this.hits.filter((h) => f?.page == null || h.pageIndex === f.page); }
}

describe("Marking the fragment on its page (docs/bugs.md #30)", () => {
  it("searches from the fragment's page and stops there, not through the whole book", async () => {
    const s = new FakeSearch(350, [247, 300]);
    const hit = await markOnPage(s, { text: "entropy", regex: true }, 247);
    expect(hit).toEqual({ pageIndex: 247 });
    expect(s.searched.length).toBeLessThanOrEqual(2);
    expect(s.cancelled).toBe(true);
  });

  it("a fragment not on its page is no hit", async () => {
    const s = new FakeSearch(350, [10]);
    expect(await markOnPage(s, { text: "entropy", regex: true }, 247)).toBeNull();
    expect(s.searched.length).toBeLessThanOrEqual(2);
  });
});
