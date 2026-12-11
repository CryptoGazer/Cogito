/** How close subjects are (GET /api/subjects/similarity, library/vibe.py): by how they are studied (vibe), by what
 * they are about (topic) and both, mixed by vibe_weight from config.toml. Null where a side has no vector yet. */
export type Similarity = {
  subjects: { id: number; name: string }[];
  vibe: (number | null)[][];
  topic: (number | null)[][];
  combined: (number | null)[][];
  vibe_weight: number;
};

export type Close = { id: number; name: string; combined: number; vibe: number | null; topic: number | null };

/** The `n` other subjects closest to subject `id`, nearest first. */
export function closestSubjects(t: Similarity, id: number, n: number): Close[] {
  const i = t.subjects.findIndex((s) => s.id === id);
  if (i < 0) return [];
  return t.subjects
    .map((s, j) => ({ id: s.id, name: s.name, combined: t.combined[i][j], vibe: t.vibe[i][j], topic: t.topic[i][j] }))
    .filter((s, j): s is Close => j !== i && s.combined != null)
    .sort((a, b) => b.combined - a.combined)
    .slice(0, n);
}
