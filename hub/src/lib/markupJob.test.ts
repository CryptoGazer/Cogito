import { describe, expect, it } from "vitest";
import { jobRevision } from "./markupJob";
import type { MarkupJob } from "./api";

const job = (over: Partial<MarkupJob> = {}): MarkupJob =>
  ({ id: 7, state: "working", done: 3, failed: 0, total: 40, error: null, ...over });

describe("jobRevision", () => {
  it("stays the same while the progress does, whatever object the poll returns", () => {
    expect(jobRevision(job())).toBe(jobRevision(job()));
  });
  it("changes when a section is done or fails, or the state changes", () => {
    expect(jobRevision(job({ done: 4 }))).not.toBe(jobRevision(job()));
    expect(jobRevision(job({ failed: 1 }))).not.toBe(jobRevision(job()));
    expect(jobRevision(job({ state: "done" }))).not.toBe(jobRevision(job()));
    expect(jobRevision(job({ id: 8 }))).not.toBe(jobRevision(job()));
  });
  it("is empty without a job", () => {
    expect(jobRevision(null)).toBe("");
  });
});
