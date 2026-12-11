/** The hub's theme (owner, 2026-12-10): light by default, night on request; the choice is remembered. */
export type Theme = "light" | "night";

export const THEME_KEY = "most.hub.theme";

export function themeOf(stored: string | null): Theme {
  return stored === "night" ? "night" : "light";
}

export function nextTheme(t: Theme): Theme {
  return t === "light" ? "night" : "light";
}
