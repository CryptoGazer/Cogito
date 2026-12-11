import { useState } from "react";

import { MarkupProgress, SectionMarkupPanel, SubjectMarkupPanel, type SectionMarkupData } from "./LibraryMarkup";

const SAMPLE: SectionMarkupData = {
  state: "done",
  summary: "Find the roots of the characteristic polynomial to get the eigenvalues. Use the null space to find the eigenvectors.",
  topics: ["Eigenvalues and eigenvectors"],
  skills: ["Solve a characteristic equation"],
  prereqTitles: ["Determinants"],
  sameMethodTitles: [],
  terms: [
    { id: 1, term: "eigenvalue", weight: 1 },
    { id: 2, term: "characteristic polynomial", weight: 0.8 },
  ],
  tasks: [
    { id: 1, label: "Problem 1", page: 17, status: "done" },
    { id: 2, label: "Problem 2", page: 18, status: "todo" },
  ],
};

export function LibraryMarkupPreview() {
  const [data, setData] = useState(SAMPLE);
  return (
    <details className="m-quiet panel">
      <summary className="heading">Markup preview <span className="badge stub">stub</span></summary>
      <p className="caption dim">Sample data. Edits reset on reload.</p>
      <MarkupProgress done={2} failed={1} total={4} />
      <SubjectMarkupPanel vibe="heavy" questions={["Which chapter is on the exam?"]} />
      <SectionMarkupPanel data={data}
        onSaveTerm={(replacement) =>
          setData((current) => ({ ...current, terms: current.terms.map((term) => term.id === replacement.id ? replacement : term) }))}
        onToggleTask={(id, done) =>
          setData((current) => ({
            ...current,
            tasks: current.tasks.map((task) => task.id === id ? { ...task, status: done ? "done" : "todo" } : task),
          }))} />
    </details>
  );
}
