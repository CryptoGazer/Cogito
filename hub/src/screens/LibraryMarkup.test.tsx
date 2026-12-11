import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { MarkupProgress, SectionMarkupPanel, SubjectMarkupPanel, type SectionMarkupData } from "./LibraryMarkup";
import { LibraryMarkupPreview } from "./LibraryMarkupPreview";

const section: SectionMarkupData = {
  state: "done",
  summary: "Find the roots of the characteristic polynomial.",
  topics: ["Eigenvalues"],
  skills: ["Solve a characteristic equation"],
  prereqTitles: ["Determinants"],
  sameMethodTitles: [],
  terms: [{ id: 1, term: "eigenvector", weight: 1 }],
  tasks: [{ id: 2, label: "Problem 1", page: 17, status: "done" }],
};

describe("Library markup", () => {
  it("shows the chapter a homework task practises, and a chapter's homework, as links into the reader", () => {
    const sheet = { ...section, tasks: [{ id: 3, label: "Exercise 2", page: 1, status: "todo" as const,
      chapterId: 9, chapter: "2.2 Basic probability inequalities", chapterMaterial: 1, chapterPage: 73, score: 0.71 }] };
    const html = renderToStaticMarkup(<SectionMarkupPanel data={sheet} />);
    expect(html).toContain("2.2 Basic probability inequalities");
    expect(html).toContain('href="#reader/1/73/"');

    const chapter = { ...section, tasks: [], homework: [{ id: 3, label: "Exercise 2", page: 1, status: "todo" as const,
      material: 5, sheet: "5", score: 0.71 }] };
    const html2 = renderToStaticMarkup(<SectionMarkupPanel data={chapter} />);
    expect(html2).toContain("Homework");
    expect(html2).toContain("Exercise 2");
    expect(html2).toContain('href="#reader/5/1/"');
  });

  it("displays completed section markup and the task's page and checkbox", () => {
    const html = renderToStaticMarkup(<SectionMarkupPanel data={section} onToggleTask={() => {}} />);

    expect(html).toContain("Markup ready");
    expect(html).toContain(section.summary);
    expect(html).toContain("Eigenvalues");
    expect(html).toContain("Determinants");
    expect(html).toContain("eigenvector");
    expect(html).toContain("Problem 1");
    expect(html).toContain("p. 17");
    expect(html).toMatch(/<input(?=[^>]*type="checkbox")(?=[^>]*checked="")[^>]*>/);
  });

  it("keeps term editing and task toggles optional", () => {
    const readOnly = renderToStaticMarkup(<SectionMarkupPanel data={section} />);
    const editable = renderToStaticMarkup(<SectionMarkupPanel data={section} onSaveTerm={() => {}} />);

    expect(readOnly).toMatch(/<input(?=[^>]*type="checkbox")(?=[^>]*disabled="")[^>]*>/);
    expect(readOnly).not.toContain("Save term");
    expect(editable).toContain("Save term");
    expect(editable).toContain('aria-label="eigenvector weight"');
  });

  it("shows basic, working and failed states independently of the section contents", () => {
    expect(renderToStaticMarkup(<SectionMarkupPanel data={{ ...section, state: "basic" }} />)).toContain("Basic section");
    expect(renderToStaticMarkup(<SectionMarkupPanel data={{ ...section, state: "working" }} />)).toContain("Markup in progress");
    const failed = renderToStaticMarkup(<SectionMarkupPanel data={{ ...section, state: "error", error: "Invalid terms." }} />);
    expect(failed).toContain("Markup failed");
    expect(failed).toContain("Invalid terms.");
  });

  it("counts failed sections as processed and displays the subject questions", () => {
    const progress = renderToStaticMarkup(<MarkupProgress done={2} failed={1} total={4} />);
    const subject = renderToStaticMarkup(<SubjectMarkupPanel vibe="heavy" questions={["Which chapter is on the exam?"]} />);

    expect(progress).toMatch(/<progress(?=[^>]*value="3")(?=[^>]*max="4")[^>]*>/);
    expect(progress).toContain("1 failed");
    expect(subject).toContain("Heavy");
    expect(subject).toContain("Which chapter is on the exam?");
  });

  it("labels the fixture preview as a stub", () => {
    const preview = renderToStaticMarkup(<LibraryMarkupPreview />);

    expect(preview).toContain('class="badge stub">stub</span>');
    expect(preview).toContain("Sample data. Edits reset on reload.");
  });
});
