/** Library export and import (owner, 2026-12-10): a cogito-library zip carries books, markup, vectors and state. */
export type ImportResult = { added: string[]; replaced: string[]; models: string[]; needs_embedding: boolean; embed_model: string };

export const EXPORT_URL = "/api/library/export";

/** One line for the shelf after an import. */
export function importSummary(r: ImportResult): string {
  if (!r.added.length && !r.replaced.length) return "No books in this file.";
  const parts = [];
  if (r.added.length) parts.push(`Imported: ${r.added.join(", ")}.`);
  if (r.replaced.length) parts.push(`Replaced: ${r.replaced.join(", ")}.`);
  if (r.needs_embedding) parts.push(`Markup is here; vectors for ${r.embed_model} are still missing: start its model server and import again.`);
  return parts.join(" ");
}
