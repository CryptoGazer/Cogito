import { describe, expect, it } from "vitest";

import { BACKDROPS, BACKDROP_NOTE, backdropOf } from "./backdrop";

describe("the hub's background (Appearance, design 08 — UX 3)", () => {
  it("is the moving vapour unless another one was chosen", () => {
    expect(backdropOf(null)).toBe("animated");
    expect(backdropOf("nonsense")).toBe("animated");
    expect(backdropOf("static")).toBe("static");
  });

  it("offers the four of the design, in its order, each with its line", () => {
    expect(BACKDROPS).toEqual(["animated", "solid", "static", "dimmed"]);
    expect(BACKDROP_NOTE.static).toBe("A still frame of the original texture.");
    expect(BACKDROPS.every((b) => BACKDROP_NOTE[b].length > 0)).toBe(true);
  });
});
