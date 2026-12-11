/** The reader's look (docs/2-decisions.md, «Ридер»): the page lies on the glass and follows the hub's theme — one switch
 * (owner, 2026-12-10). At night it is inverted with its hues turned back, so black text and pencil sketches become light. */
import type { SectionRow } from "./api";
import type { Theme } from "./theme";

/**
 * Night: the page is inverted (hue-rotate keeps red red), then `#night-page` (NIGHT_ALPHA) makes the black paper
 * transparent, so the text lies straight on the glass column like the text of the final mockup, with no page box.
 */
export const NIGHT_FILTER = "invert(1) hue-rotate(180deg) url(#night-page)";

/**
 * The colour matrix of `#night-page`: the alpha is the pixel's brightness (black paper -> 0, white text -> 1); grey
 * becomes one soft white (0.86, near the mockup's reading text) and a coloured pixel keeps its difference from grey.
 */
export const NIGHT_ALPHA =
  "0.7874 -0.7152 -0.0722 0 0.86  -0.2126 0.2848 -0.0722 0 0.86  -0.2126 -0.7152 0.9278 0 0.86  0.2126 0.7152 0.0722 0 0";

/**
 * The colour matrix of `#day-page` (light theme): the alpha is the pixel's own alpha minus its brightness (white paper -> 0, black ink -> 1; the empty margin around the page stays transparent);
 * grey becomes one soft black (0.14, near the light theme's reading text), a coloured pixel keeps its difference from grey.
 */
export const DAY_ALPHA =
  "0.7874 -0.7152 -0.0722 0 0.14  -0.2126 0.2848 -0.0722 0 0.14  -0.2126 -0.7152 0.9278 0 0.14  -0.2126 -0.7152 -0.0722 1 0";

/** The page's CSS filter: always on the glass — inverted with the black paper transparent at night, the white paper transparent by day. */
export function pageFilter(theme: Theme): string {
  return theme === "night" ? NIGHT_FILTER : "url(#day-page)";
}

/** The deepest section that holds the page (its title heads the reader), or null. */
export function sectionAt(sections: SectionRow[], page: number): SectionRow | null {
  let best: SectionRow | null = null;
  for (const s of sections) {
    if (s.page_from <= page && page <= s.page_to && (!best || s.level > best.level)) best = s;
  }
  return best;
}

/** What the hub can add to the Library (the server: most.library.textfiles). docx/epub are not supported. */
export const UPLOAD_EXTENSIONS = [
  ".pdf", ".md", ".markdown", ".txt", ".text", ".rst",
  ".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".go", ".rs",
  ".java", ".kt", ".swift", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".rb", ".php", ".scala", ".r", ".jl", ".m",
  ".sql", ".sh", ".lua", ".hs", ".ml", ".ex", ".dart",
];
export const UPLOAD_ACCEPT = UPLOAD_EXTENSIONS.join(",");

export function canUpload(name: string): boolean {
  const dot = name.lastIndexOf(".");
  return dot > 0 && UPLOAD_EXTENSIONS.includes(name.slice(dot).toLowerCase());
}

const squash = (s: string) => s.replace(/\s+/g, " ").trim();

/** Lines [from, to] of a fragment in a text material: a fragment starts on its line (its "page") and runs
 *  while the following lines are part of its text (fragments are whitespace-joined words). */
export function chunkLines(lines: string[], start: number, text: string): [number, number] {
  const from = Math.min(Math.max(1, start), lines.length);
  const body = squash(text);
  let to = from;
  for (let i = from + 1; i <= lines.length; i++) {
    const line = squash(lines[i - 1]);
    if (!line) continue;
    if (!body.includes(line)) break;
    to = i;
  }
  return [from, to];
}
