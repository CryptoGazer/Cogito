/** Going to a page of an open book and marking a fragment on it - the parts of the reader that are not EmbedPDF. */

/** The hash route with a navigation count: a link back to a hash seen before is still a new navigation (#52). */
export type Route = { hash: string; nav: number };

export function nextRoute(r: Route, hash: string): Route {
  return { hash, nav: r.nav + 1 };
}

/** Go to the address's page once per navigation, as soon as the book has pages; flipping pages is not undone. */
export function shouldLand(landedNav: number | null, nav: number, pageCount: number): boolean {
  return pageCount > 0 && landedNav !== nav;
}

/** What markOnPage needs of EmbedPDF's search capability. */
export interface PageSearch {
  search(query: { text: string; regex?: boolean }, options?: { from?: number }): Promise<unknown>;
  cancel(): void;
  onProgressChanged(listener: () => void): () => void;
  listHits(filter?: { page?: number }): readonly unknown[];
}

/** The fragment's first hit on its own page. The search starts at that page and stops after the first slice of
 *  pages - not a walk through the whole book: 1.5 s and +72 MB on 350 pages (#30). */
export async function markOnPage<H>(search: PageSearch, query: { text: string; regex?: boolean }, pageIndex: number): Promise<H | null> {
  const off = search.onProgressChanged(() => { off(); search.cancel(); });
  try {
    await search.search(query, { from: pageIndex });
  } finally {
    off();
  }
  return (search.listHits({ page: pageIndex })[0] as H | undefined) ?? null;
}
