import { describe, expect, it } from "vitest";

import { THEME_KEY, nextTheme, themeOf } from "./theme";

describe("hub theme", () => {
  it("is light unless night was chosen", () => {
    expect(themeOf(null)).toBe("light");
    expect(themeOf("garbage")).toBe("light");
    expect(themeOf("light")).toBe("light");
    expect(themeOf("night")).toBe("night");
  });
  it("switches between light and night", () => {
    expect(nextTheme("light")).toBe("night");
    expect(nextTheme("night")).toBe("light");
  });
  it("is stored under its own key", () => {
    expect(THEME_KEY).toBe("most.hub.theme");
  });
});
