/** The eyes in Probe (M4, T4.5): a screenshot in, the posts on it with boxes and the engine's word on each. */
import type { Decision, ProbeOut } from "./api";

export type ScreenBox = { x: number; y: number; w: number; h: number };
export type ScreenItemOut = {
  topic: string; text_seen: string; formulas: string[]; kind: string; is_educational: boolean;
  box: ScreenBox | null; decision: Decision | null;
};
export type ScreenOut = {
  source: "vlm" | "ocr" | "none"; error: string | null; width: number; height: number; timings: Record<string, number>;
  items: ScreenItemOut[]; item: number | null; decision: Decision | null; section: ProbeOut["section"];
};

const pct = (n: number) => `${Math.round(n * 10000) / 100}%`;

/** A box in percent of the screenshot, so the overlay follows the picture at any size; null when there is none. */
export function boxStyle(box: ScreenBox | null, width: number, height: number) {
  if (!box || width <= 0 || height <= 0) return null;
  return { left: pct(box.x / width), top: pct(box.y / height), width: pct(box.w / width), height: pct(box.h / height) };
}

type Brief = { action: string; reason: string; top: { title: string; z: number | null; e: number | null } | null };

/** One line on what the engine thought of an item. */
export function itemLine(d: Brief): string {
  const parts = [d.action];
  if (d.reason !== "ok") parts.push(d.reason);
  if (d.top) parts.push(d.top.title, `z ${d.top.z == null ? "—" : d.top.z.toFixed(2)}`);
  return parts.join(" · ");
}

/** A Decision in the shape itemLine reads. */
export const brief = (d: Decision): Brief => ({ action: d.action, reason: d.reason, top: d.trace.top[0] ?? null });
