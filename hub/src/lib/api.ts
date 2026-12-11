import { apiMessage, type Status } from "./status";
import type { Similarity } from "./vibe";
/** Typed calls to the local API (src/most/api/app.py). */
import type { ImportResult } from "./bundle";
import type { ScreenOut } from "./screen";
import type { TermHit } from "./text";
import type { SectionMarkupData } from "../screens/LibraryMarkup";
import type { SectionKind } from "../screens/SectionKind";
import type { GraphData } from "./graph";

export type Caps = Record<string, string>;
export type SectionRow = { id: number; title: string; level: number; page_from: number; page_to: number; status: string; source: string; chunks: number; kind: SectionKind; service: boolean; overview?: boolean };
export type MaterialRow = { id: number; title: string; kind: string; status: string; error: string | null; file: string; markup_job_id: number | null; sections: SectionRow[] };
export type MarkupJob = { id: number; state: "queued" | "working" | "done" | "cancelled"; done: number; failed: number; total: number; error: string | null };
export type SubjectMarkup = { id: number; vibe: string; plan_text: string; vibe_text: string; vibe_source: "" | "model" | "user";
  questions: { id: number; question: string; answer: string | null }[] };
export type Library = { subjects: { id: number; name: string; materials: MaterialRow[] }[] };
export type Job = { id: string; state: "running" | "done" | "error"; step: string; done: number; total: number; error: string | null; material_id: number | null; file: string };
export type SectionDetail = {
  id: number; title: string; material_id: number; page_from: number; page_to: number; source: string; status: string;
  chunks: { id: number; page: number; text: string; tokens: number }[];
  terms: { term: string; weight: number; source: string }[];
  mu: number | null; sigma: number | null;
  kind: SectionKind; service: boolean;
  markup: SectionMarkupData;
};
export type SearchHit = { chunk_id: number; score: number; page: number; section: string; material_id: number; material: string; subject: string; snippet: string };
export type Chunk = { id: number; page: number; text: string; material_id: number; section_id: number; title: string };
export type Params = Record<string, number>;
export type Score = { section_id: number; title: string; s: number | null; z: number | null; w: number; e: number | null; best_chunk_id: number; page: number; route: string };
export type Rule = { name: string; passed: boolean; detail: string };
export type Decision = {
  action: "show" | "wait"; reason: string; section_id: number | null; chunk_id: number | null; policy: string; prob: number;
  trace: { query_text: string; term_hits: TermHit[]; top: Score[]; median_z: number | null; peak: number | null; rules: Rule[]; params: Params };
};
export type ProbeOut = { decision: Decision; section: { id: number; title: string; material_id: number; material: string; page: number | null; chunk_text: string } | null };

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  if (!r.ok) throw new Error(apiMessage(r.status, await r.text()));  // the API's own sentence, not a raw status
  return r.json() as Promise<T>;
}
const json = (method: string, body: unknown): RequestInit => ({ method, headers: { "content-type": "application/json" }, body: JSON.stringify(body) });

export const api = {
  caps: () => call<Caps>("/api/capabilities"),
  status: () => call<Status>("/api/status"),
  library: () => call<Library>("/api/library"),
  upload: (file: File, subject: string, homework = false) => {
    const f = new FormData();
    f.append("file", file);
    f.append("subject", subject);
    f.append("homework", String(homework));
    return call<{ job_id: string }>("/api/materials", { method: "POST", body: f });
  },
  importLibrary: (file: File) => {
    const f = new FormData();
    f.append("file", file);
    return call<ImportResult>("/api/library/import", { method: "POST", body: f });
  },
  job: (id: string) => call<Job>(`/api/jobs/${id}`),
  section: (id: number) => call<SectionDetail>(`/api/sections/${id}`),
  graph: (material?: number, related = false) =>
    call<GraphData>(material == null ? "/api/graph" : `/api/graph?material=${material}&related=${related}`),
  reading: (material_id: number, page: number) => call<{ section_id: number | null }>("/api/reading", json("PUT", { material_id, page })),
  setSectionKind: (id: number, kind: SectionKind) =>
    call<{ id: number; kind: SectionKind; service: boolean; refreshed: boolean }>(`/api/sections/${id}`, json("PATCH", { kind })),
  markupJob: (id: number) => call<MarkupJob>(`/api/markup/jobs/${id}`),
  startMarkup: (material: number, force: boolean) => call<{ job_id: number }>(`/api/materials/${material}/markup`, json("POST", { force })),
  retryMarkup: (id: number) => call<{ job_id: number }>(`/api/markup/jobs/${id}/retry`, { method: "POST" }),
  cancelMarkup: (id: number) => call<MarkupJob>(`/api/markup/jobs/${id}/cancel`, { method: "POST" }),
  refreshMarkup: () => call<{ refreshed: boolean }>("/api/library/refresh", { method: "POST" }),
  editTerm: (id: number, term: string, weight: number) => call(`/api/terms/${id}`, json("PATCH", { term, weight })),
  editTask: (id: number, done: boolean) => call(`/api/tasks/${id}`, json("PATCH", { status: done ? "done" : "todo" })),
  markSection: (id: number, done: boolean) => call(`/api/sections/${id}/status`, json("PATCH", { status: done ? "done" : "open" })),
  taskTheory: (id: number) => call<{ hits: SearchHit[] }>(`/api/tasks/${id}/theory`),
  subjectMarkup: (id: number) => call<SubjectMarkup>(`/api/subjects/${id}/markup`),
  editSubject: (id: number, body: { vibe?: string; plan_text?: string; vibe_text?: string }) => call<SubjectMarkup>(`/api/subjects/${id}/markup`, json("PATCH", body)),
  describeSubject: (id: number) => call<SubjectMarkup>(`/api/subjects/${id}/vibe`, { method: "POST" }),
  similarity: () => call<Similarity>("/api/subjects/similarity"),
  generateSubject: (id: number) => call<SubjectMarkup>(`/api/subjects/${id}/markup`, { method: "POST" }),
  answerQuestion: (id: number, answer: string) => call(`/api/markup/questions/${id}`, json("PATCH", { answer })),
  chunk: (id: number) => call<Chunk>(`/api/chunks/${id}`),
  active: () => call<{ ids: number[] }>("/api/state/active"),
  setActive: (ids: number[]) => call<{ ids: number[] }>("/api/state/active", json("PUT", { ids })),
  params: () => call<Params>("/api/params"),
  setParams: (p: Params) => call<Params>("/api/params", json("PUT", p)),
  probe: (body: { text: string; topic: string; formulas: string[]; active: number[] | null; params: Params | null }) =>
    call<ProbeOut>("/api/probe", json("POST", body)),
  /** The screenshot goes as the raw body: it stays in memory on the server (no multipart temp file). */
  probeScreen: (picture: Blob, ocrOnly = false) =>
    call<ScreenOut>(`/api/probe/screen${ocrOnly ? "?ocr_only=true" : ""}`,
      { method: "POST", body: picture, headers: { "content-type": picture.type || "image/png" } }),
  search: (q: string, subject?: string) =>
    call<{ query: string; hits: SearchHit[] }>(`/api/search?${new URLSearchParams(subject ? { q, subject } : { q })}`),
  fileUrl: (materialId: number) => `/api/materials/${materialId}/file`,
};
