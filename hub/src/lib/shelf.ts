/** Small pure helpers for the hub's shelf, tabs and search (variant B design). */

export const TABS_KEY = "most.reader.tabs";
export const PLACE_KEY = "most.reader.place"; // { [materialId]: { page, pages } }
const MAX_TABS = 6;

export type Place = { page: number; pages: number };

export function openTab(tabs: number[], id: number): number[] {
  if (tabs.includes(id)) return tabs;
  return [...tabs, id].slice(-MAX_TABS);
}

export function closeTab(tabs: number[], id: number): number[] {
  return tabs.filter((t) => t !== id);
}

/** Share of the book reached, 0..1; 0 when the book was never opened. */
export function progressOf(place: Place | undefined): number {
  if (!place || place.pages <= 0) return 0;
  return Math.min(1, Math.max(0, place.page / place.pages));
}

const STOP = new Set("the a an and or of to in on at is are was were be it its this that with for from by as".split(" "));

function queryWords(query: string): string[] {
  return query.toLowerCase().split(/[^\p{L}\p{N}]+/u).filter((w) => w.length > 2 && !STOP.has(w));
}

/** The snippet split into parts, the query's words bold. */
export function boldParts(text: string, query: string): { text: string; bold: boolean }[] {
  const words = queryWords(query);
  if (!words.length) return [{ text, bold: false }];
  const re = new RegExp(`(${words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "giu");
  return text.split(re).filter((p) => p !== "").map((p) => ({ text: p, bold: words.includes(p.toLowerCase()) }));
}

const PLAIN = /^[A-Za-z][A-Za-z0-9]*[.,;:!?]?$/;   // a word the page's text layer reads the same way
const bare = (w: string) => w.replace(/[.,;:!?]+$/, "");

/** Up to four phrases from a fragment's text to find it on its page: runs of 4+ plain words, 24–90 characters
 * (a whole plain sentence, a longer one cut to its first words). */
export function highlightPhrases(text: string): string[] {
  // Only runs of plain words: a formula, a split umlaut («gew¨ahlt») or a ligature («ﬁ») in the library's text reads
  // differently in the PDF's text layer, and one of them in a phrase means no hit (#70).
  const out: string[] = [];
  for (const sentence of text.replace(/\s+/g, " ").split(/(?<=[.!?])\s+/)) {
    let run: string[] = [];
    let afterOther = false;
    const flush = (atOther: boolean) => {
      let r = run;
      if (afterOther) while (r.length && bare(r[0]).length < 2) r = r.slice(1);   // «⃗k k konstruieren»: k is the formula's
      if (atOther) while (r.length && bare(r[r.length - 1]).length < 2) r = r.slice(0, -1);
      let s = r.join(" ").replace(/[.!?]+$/, "");
      if (s.length > 90) {
        s = s.slice(0, 90);
        s = s.slice(0, s.lastIndexOf(" ") > 24 ? s.lastIndexOf(" ") : 90);
      }
      if (r.length >= 4 && s.length >= 24 && out.length < 4) out.push(s);
    };
    for (const t of sentence.trim().split(" ")) {
      if (PLAIN.test(t)) { run.push(t); continue; }
      if (run.length) flush(true);
      run = [];
      afterOther = true;
    }
    if (run.length) flush(false);
    if (out.length === 4) break;
  }
  return out;
}

/** The phrases as one search pattern: anything that is not a letter may stand between the words; null: nothing to mark. */
export function highlightPattern(text: string): string | null {
  const phrases = highlightPhrases(text);
  if (!phrases.length) return null;
  return phrases.map((p) => p.split(" ").map(bare).filter(Boolean).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("\\W+")).join("|");
}

export const ZOOM_KEY = "most.reader.zoom"; // { [materialId]: { level, mode } }
export type Zoom = { level: number; mode: string };
export type ZoomOpen = { mode: "fit-width" | "fit-page" } | { level: number };

/** Remember the zoom a book was left at: a hand-set level, or the fit mode it was in. */
export function rememberZoom(all: Record<string, Zoom>, material: number, level: number, mode: string): Record<string, Zoom> {
  return { ...all, [material]: { level, mode } };
}

/** How to zoom a book when it opens: as it was left, else fitted to the width (design: the PDF gets the room). */
export function zoomOnOpen(all: Record<string, Zoom>, material: number): ZoomOpen {
  const z = all[material];
  if (!z || typeof z !== "object") return { mode: "fit-width" };
  if (z.mode === "fit-width" || z.mode === "fit-page") return { mode: z.mode };
  return Number.isFinite(z.level) && z.level > 0 ? { level: z.level } : { mode: "fit-width" };
}
