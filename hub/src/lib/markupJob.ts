import type { MarkupJob } from "./api";

/** What an open section card reloads on: the job's progress, not each object the 750 ms poll returns
 * (code review: ~80 reloads a minute of a section with all its chunks while nothing changed). */
export const jobRevision = (job: MarkupJob | null): string =>
  job ? `${job.id}:${job.state}:${job.done}:${job.failed}` : "";
