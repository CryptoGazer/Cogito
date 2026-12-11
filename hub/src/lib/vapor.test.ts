import { describe, expect, it } from "vitest";

import { FIELD_ASPECT, fieldScaleX, vaporMode } from "./vapor";

describe("vapour from a recording (owner, 2026-12-10)", () => {
  it("plays the recording unless the address asks for the live shader", () => {
    expect(vaporMode("")).toBe("video");
    expect(vaporMode("?vapor=video")).toBe("video");
    expect(vaporMode("?vapor=live")).toBe("live");
    expect(vaporMode("?x=1&vapor=live")).toBe("live");
  });
  it("takes the share of the recording's width that the live shader would show at this screen's aspect", () => {
    expect(FIELD_ASPECT).toBe(2);
    expect(fieldScaleX(1.6)).toBeCloseTo(0.8);   // 1440 x 900
    expect(fieldScaleX(16 / 9)).toBeCloseTo(0.8889);
    expect(fieldScaleX(2.4)).toBe(1);            // wider than recorded: the whole width, stretched
  });
});
