import { describe, expect, it } from "vitest";

import { boxStyle, itemLine } from "./screen";

describe("boxStyle", () => {
  it("places a box in percent of the screenshot, so it follows the picture's size", () => {
    expect(boxStyle({ x: 960, y: 270, w: 480, h: 540 }, 1920, 1080)).toEqual({ left: "50%", top: "25%", width: "25%", height: "50%" });
  });
  it("hides an item without a box", () => {
    expect(boxStyle(null, 1920, 1080)).toBeNull();
  });
});

describe("itemLine", () => {
  it("says what the engine thought of an item", () => {
    expect(itemLine({ action: "show", reason: "ok", top: { title: "RSA", z: 3.456, e: 1.2 } })).toBe("show · RSA · z 3.46");
    expect(itemLine({ action: "wait", reason: "below_background", top: { title: "RSA", z: 0.5, e: 0 } })).toBe("wait · below_background · RSA · z 0.50");
    expect(itemLine({ action: "wait", reason: "no_text", top: null })).toBe("wait · no_text");
  });
});
