import type { FormEvent, ReactNode } from "react";

type MarkupState = "basic" | "working" | "done" | "error";
type Term = { id: number; term: string; weight: number };
type Task = { id: number; label: string; page: number; status: "todo" | "doing" | "done";
  /** the course chapter the task practises (task_link rank 1), when the sheet is linked */
  chapterId?: number | null; chapter?: string | null; chapterMaterial?: number | null; chapterPage?: number | null; score?: number | null };
/** a task, on a sheet, whose nearest chapter is this section */
type Homework = { id: number; label: string; page: number; status: "todo" | "doing" | "done"; material: number; sheet: string; score: number };

export type SectionMarkupData = {
  state: MarkupState;
  summary: string | null;
  topics: string[];
  skills: string[];
  prereqTitles: string[];
  sameMethodTitles: string[];
  terms: Term[];
  tasks: Task[];
  homework?: Homework[];
  error?: string | null;
};

const STATE_TEXT: Record<MarkupState, string> = {
  basic: "Basic section",
  working: "Markup in progress",
  done: "Markup ready",
  error: "Markup failed",
};

type SectionProps = {
  data: SectionMarkupData;
  onSaveTerm?: (term: Term) => void;
  onToggleTask?: (id: number, done: boolean) => void;
  taskActions?: (id: number) => ReactNode;
};

export function MarkupProgress({ done, failed, total }: { done: number; failed: number; total: number }) {
  if (total === 0) return null;
  return (
    <div className="row caption" role="status">
      <progress aria-label="Sections processed" value={done + failed} max={total} />
      <span>{done}/{total} sections marked up{failed > 0 && ` · ${failed} failed`}</span>
    </div>
  );
}

export function SubjectMarkupPanel({ vibe, questions }: { vibe: "heavy" | "light"; questions: string[] }) {
  return (
    <div>
      <p className="body-sm">Study load <b>{vibe === "heavy" ? "Heavy" : "Light"}</b></p>
      {questions.length > 0 && (
        <div>
          <p className="ui-label dim">Clarifying questions</p>
          <ul className="body-sm">{questions.map((question, index) => <li key={index}>{question}</li>)}</ul>
        </div>
      )}
    </div>
  );
}

function TermEditor({ value, onSave }: { value: Term; onSave: (term: Term) => void }) {
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const term = String(form.get("term")).trim();
    const weight = Number(form.get("weight"));
    if (term && Number.isFinite(weight) && weight >= 0) onSave({ id: value.id, term, weight });
  };
  return (
    <form className="row" onSubmit={submit}>
      <input className="field" aria-label={`Edit ${value.term}`} name="term" defaultValue={value.term} required />
      <input className="field" aria-label={`${value.term} weight`} name="weight" type="number" min="0" step="any"
        defaultValue={value.weight} required style={{ width: "5rem" }} />
      <button className="b-chip" type="submit">Save term</button>
    </form>
  );
}

export function SectionMarkupPanel({ data, onSaveTerm, onToggleTask, taskActions }: SectionProps) {
  const groups = [
    { label: "Topics", items: data.topics },
    { label: "Skills", items: data.skills },
    { label: "Prerequisites", items: data.prereqTitles },
    { label: "Related sections", items: data.sameMethodTitles },
  ];
  return (
    <section aria-label="Section markup">
      <p className={data.state === "error" ? "caption err" : "caption dim"} role="status">
        {STATE_TEXT[data.state]}{data.error && ` · ${data.error}`}
      </p>
      {data.summary && <p className="body-sm">{data.summary}</p>}
      {groups.filter(({ items }) => items.length > 0).map(({ label, items }) => (
        <p className="body-sm" key={label}><b>{label}</b> {items.join(" · ")}</p>
      ))}
      {data.terms.length > 0 && (
        <div>
          <p className="ui-label dim">Terms</p>
          {data.terms.map((term) => onSaveTerm
            ? <TermEditor key={`${term.id}:${term.term}:${term.weight}`} value={term} onSave={onSaveTerm} />
            : <p className="body-sm" key={term.id}>{term.term} <span className="mono dim">{term.weight}</span></p>)}
        </div>
      )}
      {data.tasks.length > 0 && (
        <div>
          <p className="ui-label dim">Tasks</p>
          {data.tasks.map((task) => (
            <div key={task.id}>
              <label className="row body-sm">
                <input type="checkbox" checked={task.status === "done"} disabled={!onToggleTask}
                  onChange={(event) => onToggleTask?.(task.id, event.currentTarget.checked)} />
                {task.label} <span className="caption dim">p. {task.page}</span>
                {task.chapter && task.chapterMaterial != null && (
                  <a className="caption" href={`#reader/${task.chapterMaterial}/${task.chapterPage ?? 1}/`}
                    title={`Nearest chapter, cosine ${task.score?.toFixed(2) ?? ""}`}>→ {task.chapter}</a>
                )}
              </label>
              {taskActions?.(task.id)}
            </div>
          ))}
        </div>
      )}
      {(data.homework?.length ?? 0) > 0 && (
        <div>
          <p className="ui-label dim">Homework</p>
          {data.homework!.map((h) => (
            <p className="row body-sm" key={h.id}>
              <a href={`#reader/${h.material}/${h.page}/`} title={`cosine ${h.score.toFixed(2)}`}>Sheet {h.sheet} · {h.label}</a>
            </p>
          ))}
        </div>
      )}
    </section>
  );
}
