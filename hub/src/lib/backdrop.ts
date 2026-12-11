/** The hub's background under the glass (Appearance, design "08 — UX 3"); the choice is remembered. */
export type Backdrop = "animated" | "solid" | "static" | "dimmed";

export const BACKDROP_KEY = "most.hub.backdrop";
export const BACKDROPS: Backdrop[] = ["animated", "solid", "static", "dimmed"];

export const BACKDROP_NOTE: Record<Backdrop, string> = {
  animated: "Full-motion texture.",
  solid: "A plain background with no texture.",
  static: "A still frame of the original texture.",
  dimmed: "Subtler texture for a calmer background.",
};

export function backdropOf(stored: string | null): Backdrop {
  return (BACKDROPS as string[]).includes(stored ?? "") ? (stored as Backdrop) : "animated";
}
