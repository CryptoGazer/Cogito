import { describe, expect, it } from "vitest";

import { importSummary } from "./bundle";

describe("importSummary", () => {
  it("names what came in and what was replaced", () => {
    expect(importSummary({ added: ["Physics"], replaced: ["OpenStax CS"], models: ["m"], needs_embedding: false, embed_model: "m" }))
      .toBe("Imported: Physics. Replaced: OpenStax CS.");
  });
  it("says when this machine still has to embed the books", () => {
    expect(importSummary({ added: ["A"], replaced: [], models: ["qwen"], needs_embedding: true, embed_model: "gemma" }))
      .toBe("Imported: A. Markup is here; vectors for gemma are still missing: start its model server and import again.");
  });
  it("says so when the file held no books", () => {
    expect(importSummary({ added: [], replaced: [], models: [], needs_embedding: false, embed_model: "m" })).toBe("No books in this file.");
  });
});
