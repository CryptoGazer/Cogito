import { useCallback, useEffect, useRef, useState } from "react";

import { Thinking } from "../implace/implace";
import { api, type Job, type Library as Lib, type MarkupJob, type MaterialRow, type SectionDetail, type SearchHit, type SectionRow, type SubjectMarkup } from "../lib/api";
import { closestSubjects, type Close } from "../lib/vibe";
import { jobRevision } from "../lib/markupJob";
import { errorText, serverNote, type Status } from "../lib/status";

/** What the markup and vibe servers allow right now (GET /api/status), with the sentence why not. */
type Markup = { can: boolean; configured: boolean; note: string | null; describe: boolean; describeNote: string | null };
import { EXPORT_URL, importSummary } from "../lib/bundle";
import { UPLOAD_ACCEPT, canUpload } from "../lib/reader";
import { PLACE_KEY, progressOf, type Place } from "../lib/shelf";
import { LibraryMarkupPreview } from "./LibraryMarkupPreview";
import { MarkupProgress, SectionMarkupPanel } from "./LibraryMarkup";
import { SectionKindControl } from "./SectionKind";

const STEP_WORDS: Record<string, string> = {
  queued: "queued", structure: "reading the structure", chunk: "cutting into fragments", terms: "reading the book's terms",
  embed: "embedding fragments", library: "building background and terms", ready: "ready",
};

type Book = MaterialRow & { subject: string; subjectId: number };

function places(): Record<string, Place> {
  try { return JSON.parse(localStorage.getItem(PLACE_KEY) ?? "{}"); } catch { return {}; }
}

/** Library (final variant, quiet glass): drop a PDF, a shelf of books with reading progress; each book's sections are the engine stand. */
export function Library() {
  const [lib, setLib] = useState<Lib | null>(null);
  const [filter, setFilter] = useState<string>("all");
  const [openBook, setOpenBook] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const markup: Markup = {
    can: !!status?.setup.ok, configured: !!status?.setup.configured, note: serverNote(status?.setup, "Markup model"),
    describe: !!status?.vibe.ok, describeNote: serverNote(status?.vibe, "The vibe's model"),
  };
  const canMarkup = markup.can;

  const load = useCallback(() => {
    api.library().then(setLib, (e) => setErr(String(e)));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {  // what the model servers really do, again every 15 s: a stopped server never shows as running
    const read = () => api.status().then(setStatus, () => setStatus(null));
    read();
    const t = setInterval(read, 15000);
    return () => clearInterval(t);
  }, []);

  const at = places();
  const books: Book[] = lib?.subjects.flatMap((s) => s.materials.map((m) => ({ ...m, subject: s.name, subjectId: s.id }))) ?? [];
  const shown = books.filter((b) => filter === "all" || (filter === "new" ? !at[b.id] : b.subject === filter));
  const subjects = [...new Set(books.map((b) => b.subject))];
  const book = books.find((b) => b.id === openBook) ?? null;

  return (
    <>
      <div className="b-head">
        <h1 className="b-h1">Library</h1>
        <Carry onDone={load} />
      </div>
      <Drop subjects={subjects} onDone={load} />
      {err && <p className="err caption">{err}</p>}
      <div className="b-chips">
        {[["all", "All"], ...subjects.map((s) => [s, s]), ["new", "Not started"]].map(([k, label]) => (
          <button key={k} className="b-chip" aria-pressed={filter === k} onClick={() => setFilter(k)}>{label}</button>
        ))}
      </div>
      {!lib && <Thinking label="loading" />}
      {lib && books.length === 0 && <p className="dim serif" style={{ fontSize: 17 }}>The shelf is empty.</p>}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(160px, 1fr))", gap: 16 }}>
        {shown.map((b) => {
          const p = progressOf(at[b.id]);
          const ready = b.status === "ready";
          return (
            <div key={b.id} className="m-quiet m-book"
              style={{ position: "relative", aspectRatio: "3 / 4", padding: 16, display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
              <span style={{ fontSize: 12, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--ink-muted)" }}>{b.subject}</span>
              <a href={`#reader/${b.id}/${at[b.id]?.page ?? 1}/`} aria-label={`Open ${b.title}`}
                style={{ position: "absolute", inset: 0, borderRadius: 14 }} />
              <span style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <span style={{ fontSize: 20, fontWeight: 500, lineHeight: 1.2, color: "var(--ink)", overflowWrap: "anywhere" }}>{b.title}</span>
                {!ready ? <span className={b.error ? "err caption" : "caption dim"}>{b.error ?? b.status}</span>
                  : p > 0 ? (
                    <span style={{ display: "block", height: 3, borderRadius: 2, background: "rgb(var(--fg-rgb) / 0.14)" }}>
                      <span style={{ display: "block", width: `${Math.max(3, p * 100)}%`, height: 3, borderRadius: 2, background: "var(--ink)" }} />
                    </span>
                  ) : <span className="caption dim">Not started</span>}
                <button className="caption" onClick={() => setOpenBook(openBook === b.id ? null : b.id)}
                  style={{ position: "relative", alignSelf: "flex-start", background: "none", border: 0, padding: 0, color: "var(--ink-soft)", cursor: "pointer", textDecoration: "underline", textUnderlineOffset: 3 }}>
                  {b.sections.length} sections
                </button>
              </span>
            </div>
          );
        })}
      </div>
      {book && <Sections key={book.id} book={book} markup={markup} onChanged={load} />}
      {import.meta.env.DEV && !canMarkup && <LibraryMarkupPreview />}
    </>
  );
}

/** Export the whole library as a cogito-library zip, or import one (the same book is replaced). */
function Carry({ onDone }: { onDone: () => void }) {
  const pick = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ text: string; err: boolean } | null>(null);
  const take = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true); setNote(null);
    try { setNote({ text: importSummary(await api.importLibrary(file)), err: false }); onDone(); }
    catch (e) { setNote({ text: String(e), err: true }); }
    finally { setBusy(false); }
  };
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 6 }}>
      <div className="b-chips">
        <a className="b-chip" href={EXPORT_URL} download style={{ display: "inline-flex", alignItems: "center", textDecoration: "none" }}
          title="Download the library: books, markup, vectors and reading state">Export</a>
        <button type="button" className="b-chip" disabled={busy} onClick={() => pick.current?.click()}
          title="Add a library exported elsewhere; the same book is replaced">{busy ? "Importing…" : "Import"}</button>
        <input ref={pick} type="file" accept=".zip,application/zip" hidden onChange={(e) => { take(e.target.files?.[0]); e.target.value = ""; }} />
      </div>
      {note && <span className={`caption ${note.err ? "err" : "dim"}`} style={{ maxWidth: 360, textAlign: "right" }}>{note.text}</span>}
    </div>
  );
}

/**
 * The drop zone: only «Drop a PDF here». Drag a PDF in, or click to choose one. The book goes to the first subject
 * (Physics on an empty shelf). A status line shows only while a file is being taken in, or when it failed.
 */
function Drop({ subjects, onDone }: { subjects: string[]; onDone: () => void }) {
  const [over, setOver] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [homework, setHomework] = useState(false);  // a sheet of tasks: the markup finds its tasks (R5)
  const pick = useRef<HTMLInputElement>(null);
  const subj = subjects[0] || "Physics";

  useEffect(() => {
    if (!job || job.state !== "running") return;
    const t = setTimeout(() => api.job(job.id).then((j) => { setJob(j); if (j.state !== "running") onDone(); }, (e) => setErr(String(e))), 500);
    return () => clearTimeout(t);
  }, [job, onDone]);

  const send = async (file: File | undefined) => {
    if (!file) return;
    setErr(null);
    if (!canUpload(file.name)) { setErr("PDF with a text layer, Markdown, text or code files. A folder: `most ingest <folder>`."); return; }
    try {
      const { job_id } = await api.upload(file, subj, homework);
      const current = await api.job(job_id);
      setJob(current);
      if (current.state !== "running") onDone();
    } catch (e) { setErr(errorText(e)); }
  };

  const busy = job?.state === "running";
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
    <button type="button" className={`m-quiet m-drop ${over ? "is-over" : ""}`} disabled={busy}
      onClick={() => pick.current?.click()}
      onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); send(e.dataTransfer.files[0]); }}>
      <span style={{ fontSize: 20, fontWeight: 500 }}>Drop a PDF here</span>
      {busy && <span className="caption dim">{job.file} · {STEP_WORDS[job.step] ?? job.step}{job.total ? ` ${job.done}/${job.total}` : ""}</span>}
      {job?.state === "error" && <span className="err caption">{job.error}</span>}
      {err && <span className="err caption">{err}</span>}
      <input ref={pick} type="file" accept={UPLOAD_ACCEPT} hidden onChange={(e) => { send(e.target.files?.[0]); e.target.value = ""; }} />
    </button>
    <label className="caption dim row" style={{ gap: 6 }}>
      <input type="checkbox" checked={homework} disabled={busy} onChange={(e) => setHomework(e.target.checked)} />
      Homework sheet: find its tasks
    </label>
    </div>
  );
}

/** One book's sections — the engine stand: Done marks, background μ/σ, terms, fragments. */
function Sections({ book, markup, onChanged }: { book: Book; markup: Markup; onChanged: () => void }) {
  const [open, setOpen] = useState<number | null>(book.sections[0]?.id ?? null);
  const [selectedJob, setSelectedJob] = useState<number | null>(null);
  const [job, setJob] = useState<MarkupJob | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const jobId = selectedJob ?? book.markup_job_id;
  useEffect(() => {
    if (jobId == null) return;
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = () => api.markupJob(jobId).then((value) => {
      if (!live) return;
      setJob(value);
      if (value.state === "queued" || value.state === "working") timer = setTimeout(poll, 750);
    }, (e) => { if (live) setError(String(e)); });
    void poll();
    return () => { live = false; clearTimeout(timer); };
  }, [jobId]);
  const running = job?.state === "queued" || job?.state === "working";
  const launch = async (retry = false) => {
    setBusy(true);
    setError("");
    try {
      const next = retry && job ? await api.retryMarkup(job.id) : await api.startMarkup(book.id, job?.state === "done");
      setSelectedJob(next.job_id);
    } catch (e) { setError(String(e)); }
    finally { setBusy(false); }
  };
  return (
    <section className="m-quiet panel">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2 className="heading">{book.title}</h2>
        <a className="caption" href={`#reader/${book.id}/1/`}>open in the reader</a>
      </div>
      <div className="row">
        {markup.can
          ? <button className="b-chip" disabled={busy || running || book.status !== "ready"} onClick={() => void launch()}>{job?.state === "done" ? "Re-run markup" : "Run markup"}</button>
          : markup.configured
            ? <button className="b-chip" disabled title={markup.note ?? ""}>{job?.state === "done" ? "Re-run markup" : "Run markup"}</button>
            : <span className="badge stub">markup stub</span>}
        {markup.can && job?.state === "done" && job.failed > 0 && <button className="b-chip" disabled={busy} onClick={() => void launch(true)}>Retry failed</button>}
        {running && job && <button className="b-chip" onClick={() => api.cancelMarkup(job.id).then(setJob, (e) => setError(String(e)))}>Cancel markup</button>}
        {job?.state === "done" && job.done > 0 && <button className="b-chip" onClick={() =>
          api.refreshMarkup().then((r) => setError(r.refreshed ? "" : "Embedding server is unavailable."), (e) => setError(String(e)))}>
          Refresh Library index
        </button>}
      </div>
      {job && <MarkupProgress done={job.done} failed={job.failed} total={job.total} />}
      {job?.state === "cancelled" && <p className="caption dim">Markup cancelled.</p>}
      {(error || job?.error) && <p className="err caption">{error || job?.error}</p>}
      {markup.note && !running && <p className="caption err">{markup.note}</p>}
      <SubjectSettings id={book.subjectId} markup={markup} />
      <SectionTree sections={book.sections} open={open} onOpen={setOpen}
        onDone={(id, done) => api.markSection(id, done).then(onChanged, (e) => setError(String(e)))} />
      {open != null && <SectionDetailView key={open} id={open} revision={jobRevision(job)} onChanged={onChanged} />}
    </section>
  );
}

/** The chapter list. ☑ Done: each chapter by itself, in any order, no cascade; a done chapter is never offered (owner, 2026-12-11). */
export function SectionTree({ sections, open, onOpen, onDone }: {
  sections: SectionRow[]; open: number | null; onOpen: (id: number) => void; onDone: (id: number, done: boolean) => void;
}) {
  return (
    <>
      <div className="tree">
        {sections.map((x) => (
          <div key={x.id} className={`sec ${open === x.id ? "is-on" : ""}`} onClick={() => onOpen(x.id)}
            style={{ paddingLeft: 6 + 14 * Math.max(0, x.level - 1), borderRadius: 8 }}>
            <input type="checkbox" title="Done" aria-label={`${x.title}: done`} checked={x.status === "done"}
              onClick={(e) => e.stopPropagation()} onChange={(e) => onDone(x.id, e.currentTarget.checked)} />
            <span className={`body-sm ${x.service || x.status === "done" ? "dim" : ""}`}>{x.title}</span>
            <span className="caption dim">p. {x.page_from}–{x.page_to} · {x.service ? "service" : x.chunks}
              {x.overview && x.kind !== "content" && !x.service ? " · overview · no hooks" : ""}</span>
          </div>
        ))}
      </div>
      <p className="caption dim">☑ = Done: the chapter is never offered again. Each chapter is marked by itself, in any order.</p>
    </>
  );
}

function SubjectSettings({ id, markup }: { id: number; markup: Markup }) {
  const [data, setData] = useState<SubjectMarkup | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const run = (action: Promise<SubjectMarkup>) => {
    setPending(true);
    setError("");
    void action.then(setData, (e) => setError(String(e))).finally(() => setPending(false));
  };
  return (
    <details onToggle={(e) => { if (e.currentTarget.open && !data && !pending) run(api.subjectMarkup(id)); }}>
      <summary className="caption">Study plan and questions</summary>
      {data && <>
        <form key={data.plan_text} className="row" onSubmit={(e) => {
          e.preventDefault();
          run(api.editSubject(id, { plan_text: String(new FormData(e.currentTarget).get("plan")) }));
        }}>
          <label>Study plan <input className="field" name="plan" defaultValue={data.plan_text} /></label>
          <button className="b-chip" disabled={pending}>Save plan</button>
        </form>
        <label>Study load <select value={data.vibe} disabled={pending} onChange={(e) => run(api.editSubject(id, { vibe: e.target.value }))}>
          <option value="" disabled>Choose…</option><option value="light">Light</option><option value="heavy">Heavy</option>
        </select></label>
        {markup.configured && <button className="b-chip" disabled={pending || !markup.can || !data.plan_text.trim()} title={markup.note ?? ""} onClick={() => run(api.generateSubject(id))}>Generate questions</button>}
        <form key={`style-${data.vibe_text}`} onSubmit={(e) => {
          e.preventDefault();
          run(api.editSubject(id, { vibe_text: String(new FormData(e.currentTarget).get("style")) }));
        }}>
          <label>How it is studied <span className="caption dim">{data.vibe_source === "user" ? "written by you" : data.vibe_source === "model" ? "written by the model" : "not described yet"}</span>
            <textarea className="field" name="style" rows={3} defaultValue={data.vibe_text} /></label>
          <div className="row">
            <button className="b-chip" disabled={pending}>Save description</button>
            {markup.configured && <button type="button" className="b-chip" disabled={pending || !markup.describe} title={markup.describeNote ?? ""} onClick={() => run(api.describeSubject(id))}>Describe from the materials</button>}
          </div>
          {markup.configured && markup.describeNote && <p className="caption dim">{markup.describeNote}</p>}
        </form>
        <ClosestSubjects id={id} revision={data.vibe_text} />
        {data.questions.map((q) => <form key={q.id} className="row" onSubmit={(e) => {
          e.preventDefault();
          const answer = String(new FormData(e.currentTarget).get("answer"));
          run(api.answerQuestion(q.id, answer).then(() => api.subjectMarkup(id)));
        }}>
          <label>{q.question} <input className="field" name="answer" defaultValue={q.answer ?? ""} required /></label>
          <button className="b-chip" disabled={pending}>Save answer</button>
        </form>)}
      </>}
      {error && <p className="err caption">{error}</p>}
    </details>
  );
}

function ClosestSubjects({ id, revision }: { id: number; revision: string }) {
  const [close, setClose] = useState<Close[] | null>(null);
  useEffect(() => {
    let live = true;
    api.similarity().then((t) => { if (live) setClose(closestSubjects(t, id, 3)); }, () => { if (live) setClose([]); });
    return () => { live = false; };
  }, [id, revision]);
  if (!close?.length) return null;
  const pct = (x: number | null) => (x == null ? "—" : `${Math.round(x * 100)}`);
  return (
    <p className="caption">Closest subjects: {close.map((s) => (
      <span key={s.id} title={`vibe ${pct(s.vibe)} · topic ${pct(s.topic)}`}>{s.name} {pct(s.combined)} </span>
    ))}</p>
  );
}

function TaskTheory({ id }: { id: number }) {
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const find = async () => {
    setBusy(true);
    setError("");
    setHits(null);
    try { setHits((await api.taskTheory(id)).hits); }
    catch (e) { setError(String(e)); }
    finally { setBusy(false); }
  };
  return (
    <div>
      <button className="b-chip caption" type="button" disabled={busy} onClick={() => void find()}>
        {busy ? "Finding theory…" : "Find related theory"}
      </button>
      {error && <p className="err caption" role="status">{error}</p>}
      {hits?.length === 0 && <p className="caption dim" role="status">No related passage found in other materials for this subject.</p>}
      {!!hits?.length && <ul className="caption">
        {hits.map((hit) => (
          <li key={hit.chunk_id}>
            <a href={`#reader/${hit.material_id}/${hit.page}/${hit.chunk_id}`}>{hit.material} · {hit.section} · p. {hit.page}</a>
            <p className="dim">{hit.snippet}</p>
          </li>
        ))}
      </ul>}
    </div>
  );
}

function SectionDetailView({ id, revision, onChanged }: { id: number; revision: string; onChanged: () => void }) {
  const [d, setD] = useState<SectionDetail | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    api.section(id).then((result) => { if (live) setD(result); }, (e) => { if (live) setError(String(e)); });
    return () => { live = false; };
  }, [id, revision]);
  const save = (action: Promise<unknown>) => {
    setError("");
    void action.then(() => api.section(id)).then(setD, (e) => setError(String(e)));
  };
  if (!d && error) return <p className="err caption">{error}</p>;
  if (!d) return <Thinking label="loading" />;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12, borderTop: "1px solid rgb(var(--fg-rgb) / 0.1)", paddingTop: 12 }}>
      <div className="row caption">
        <b>{d.title}</b>
        <span>p. {d.page_from}–{d.page_to}</span>
        <span className="dim">from {d.source}</span>
        <span>background μ {d.mu?.toFixed(3) ?? "—"} · σ {d.sigma?.toFixed(3) ?? "—"}</span>
      </div>
      <SectionKindControl kind={d.kind} service={d.service} onChange={(kind) => {
        setError("");
        void api.setSectionKind(id, kind).then((r) => {
          if (!r.refreshed) setError("Saved. The embedding server is unavailable: the index updates on the next refresh.");
          onChanged();
          return api.section(id);
        }).then(setD, (e) => setError(String(e)));
      }} />
      {error && <p className="err caption">{error}</p>}
      <SectionMarkupPanel data={d.markup} onSaveTerm={(term) => save(api.editTerm(term.id, term.term, term.weight))}
        onToggleTask={(task, done) => save(api.editTask(task, done))} taskActions={(task) => <TaskTheory id={task} />} />
      <p className="ui-label dim">FRAGMENTS · {d.chunks.length}</p>
      {d.chunks.map((c) => (
        <details key={c.id}>
          <summary className="caption">#{c.id} · p. {c.page} · {c.tokens} tokens — <a href={`#reader/${d.material_id}/${c.page}/${c.id}`}>show in the reader</a></summary>
          <p className="text-voice" style={{ fontSize: 14 }}>{c.text}</p>
        </details>
      ))}
    </div>
  );
}
