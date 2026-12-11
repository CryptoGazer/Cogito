import type { SearchHit } from "./api";

/** The search pop-up's selection after an arrow key: down and up, wrapping around. */
export function step(sel: number, key: "ArrowDown" | "ArrowUp", n: number): number {
  if (n <= 0) return 0;
  return (sel + (key === "ArrowDown" ? 1 : -1) + n) % n;
}

/** One row per section of a book (its best fragment), closest first, at most `max` rows. */
export function paletteRows(hits: SearchHit[], max = 6): SearchHit[] {
  const seen = new Set<string>();
  const rows: SearchHit[] = [];
  for (const h of [...hits].sort((a, b) => b.score - a.score)) {
    const key = `${h.material_id}\u0000${h.section}`;
    if (seen.has(key)) continue;
    seen.add(key);
    rows.push(h);
    if (rows.length >= max) break;
  }
  return rows;
}

/** A row opens the reader on the fragment's page with the fragment marked. */
export function hitHref(h: SearchHit): string {
  return `#reader/${h.material_id}/${h.page}/${h.chunk_id}`;
}
