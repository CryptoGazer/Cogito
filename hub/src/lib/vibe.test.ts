import { describe, expect, it } from "vitest";

import { closestSubjects, type Similarity } from "./vibe";

const table: Similarity = {
  subjects: [{ id: 1, name: "Topology" }, { id: 2, name: "Analysis" }, { id: 3, name: "Go" }],
  vibe: [[1, 0.8, null], [0.8, 1, null], [null, null, 1]],
  topic: [[1, 0.6, 0.1], [0.6, 1, 0.2], [0.1, 0.2, 1]],
  combined: [[1, 0.7, 0.1], [0.7, 1, 0.2], [0.1, 0.2, 1]],
  vibe_weight: 0.5,
};

describe("closest subjects", () => {
  it("lists the others by combined closeness, nearest first, without the subject itself", () => {
    expect(closestSubjects(table, 1, 3).map((s) => s.name)).toEqual(["Analysis", "Go"]);
  });

  it("keeps the vibe and topic parts, null where a subject has no vibe yet", () => {
    expect(closestSubjects(table, 3, 1)).toEqual([{ id: 2, name: "Analysis", combined: 0.2, vibe: null, topic: 0.2 }]);
  });

  it("knows nothing of a subject the table does not have", () => {
    expect(closestSubjects(table, 9, 3)).toEqual([]);
  });
});
