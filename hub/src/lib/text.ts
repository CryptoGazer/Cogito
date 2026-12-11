/** Pure text helpers of the hub (tested in text.test.ts). */

export type TermHit = { term: string; section_id: number; weight: number; start: number; end: number };
export type Part = { text: string; hit: TermHit | null };

/** Split `text` by term hits (offsets into `text`); overlapping and out-of-range hits are dropped. */
export function markTerms(text: string, hits: TermHit[]): Part[] {
  const parts: Part[] = [];
  let at = 0;
  for (const h of [...hits].sort((a, b) => a.start - b.start)) {
    if (h.start < at || h.end > text.length || h.end <= h.start) continue;
    if (h.start > at) parts.push({ text: text.slice(at, h.start), hit: null });
    parts.push({ text: text.slice(h.start, h.end), hit: h });
    at = h.end;
  }
  if (at < text.length || parts.length === 0) parts.push({ text: text.slice(at), hit: null });
  return parts;
}

/** Lowercase, join words broken by a hyphen at a line end, collapse whitespace. */
export function normalize(s: string): string {
  return s.replace(/-\s*\n\s*/g, "").toLowerCase().replace(/\s+/g, " ").trim();
}

/** Which PDF text lines belong to the chunk: lines of 12+ characters found inside it. */
export function matchLines(lines: string[], chunk: string): boolean[] {
  const c = normalize(chunk);
  return lines.map((l) => {
    const n = normalize(l);
    return c.length > 0 && n.length >= 12 && c.includes(n);
  });
}

export const REASON_WORDS: Record<string, string> = {
  ok: "a section passed",
  no_text: "the post has no text",
  no_library: "the library is empty",
  model_error: "the embedding model did not answer",
  below_background: "no section rose above its background",
  no_peak: "no clear peak over the other sections",
  short_text: "the text is too short to judge",
  weak_term_only: "only a weak term matched",
  all_closed: "every section is closed",
};

export function decisionWords(d: { action: string; reason: string }, section: { title: string; page: number | null } | null): string {
  if (d.action === "show" && section) return `Show: ${section.title}${section.page != null ? `, p. ${section.page}` : ""}`;
  return `Wait: ${REASON_WORDS[d.reason] ?? d.reason}`;
}

export type Piece = { str: string; x: number; y: number; w: number; h: number };
export type Line = { text: string; x: number; y: number; w: number; h: number };

/** Group positioned text pieces (screen coordinates, y = top) into lines: same top within half a height. */
export function groupLines(pieces: Piece[]): Line[] {
  const rows: Piece[][] = [];
  for (const p of pieces.filter((q) => q.str.trim())) {
    const row = rows.find((r) => Math.abs(r[0].y - p.y) < Math.max(r[0].h, p.h) / 2);
    if (row) row.push(p);
    else rows.push([p]);
  }
  return rows
    .map((r) => {
      r.sort((a, b) => a.x - b.x);
      const x = Math.min(...r.map((p) => p.x));
      const right = Math.max(...r.map((p) => p.x + p.w));
      return { text: r.map((p) => p.str.trim()).join(" "), x, y: Math.min(...r.map((p) => p.y)), w: right - x, h: Math.max(...r.map((p) => p.h)) };
    })
    .sort((a, b) => a.y - b.y);
}
