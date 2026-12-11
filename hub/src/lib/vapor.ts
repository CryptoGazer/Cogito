/** The background vapour from a recording (owner, 2026-12-10): a seamless 30 s loop of Dampf's own fields,
 * coloured and grained in a small shader. `?vapor=live` in the address brings back the live shader. */
export type VaporMode = "video" | "live";

export function vaporMode(search: string): VaporMode {
  return new URLSearchParams(search).get("vapor") === "live" ? "live" : "video";
}

/** The recording is 2:1. The live shader scales its clouds by the screen's height, so a screen of aspect `a` shows
 * the left a/2 of the recording's width; wider than 2:1 shows all of it, stretched. */
export const FIELD_ASPECT = 2;

export function fieldScaleX(aspect: number): number {
  return Math.min(1, aspect / FIELD_ASPECT);
}
