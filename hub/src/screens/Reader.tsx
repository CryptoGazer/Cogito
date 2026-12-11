import { localEngine } from "@embedpdf/engine";
import { RenderLayer, renderPlugin } from "@embedpdf/react/render";
import { DocumentGate, Viewer } from "@embedpdf/react/runtime";
import type { OpenInput } from "@embedpdf/react/runtime";
import { SearchLayer, searchPlugin, useSearch } from "@embedpdf/react/search";
import type { SearchHit } from "@embedpdf/plugin-search";
import { Stage, stagePlugin, useStage, useStageEvent, useStageState } from "@embedpdf/react/stage";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { Thinking } from "../implace/implace";
import { api, type Library, type MaterialRow } from "../lib/api";
import { Icon } from "../lib/icons";
import { DAY_ALPHA, NIGHT_ALPHA, pageFilter, sectionAt } from "../lib/reader";
import type { Theme } from "../lib/theme";
import { markOnPage, shouldLand } from "../lib/readerNav";
import { PLACE_KEY, TABS_KEY, ZOOM_KEY, closeTab, highlightPattern, openTab, rememberZoom, zoomOnOpen, type Place, type Zoom } from "../lib/shelf";
import { TextBook } from "./TextBook";

// One engine for the whole hub: PDFium in a Web Worker, started on first use (EmbedPDF, decided 2026-12-10).
const engine = localEngine();
const plugins = [
  stagePlugin(),
  renderPlugin(),
  // translucent marks with normal blend: they stay visible on the inverted (night) page
  searchPlugin({ highlight: { color: "rgb(232 212 138 / 0.38)", activeColor: "rgb(232 212 138 / 0.55)", blendMode: "normal" } }),
];

const FOCUS_KEY = "cogito.reader.focus";

type Props = { theme: Theme; material: number; page: number; chunk: number; nav: number };

function readJson<T>(key: string, fallback: T): T {
  try { return JSON.parse(localStorage.getItem(key) ?? "") as T; } catch { return fallback; }
}

/** The reader (final variant): tabs of open books, the path and the section title, the page on EmbedPDF lying on the glass, a liquid-glass toolbar; night by default. */
export function Reader({ theme, material, page, chunk, nav }: Props) {
  const [lib, setLib] = useState<Library | null>(null);
  const [tabs, setTabs] = useState<number[]>(() => readJson<number[]>(TABS_KEY, []));
  const mid = Number.isFinite(material) ? material : (tabs.at(-1) ?? null);

  useEffect(() => { api.library().then(setLib, () => {}); }, []);
  useEffect(() => {
    if (mid == null) return;
    setTabs((t) => { const n = openTab(t, mid); localStorage.setItem(TABS_KEY, JSON.stringify(n)); return n; });
  }, [mid]);

  const titles = new Map(lib?.subjects.flatMap((s) => s.materials.map((m) => [m.id, m.title] as const)) ?? []);
  const subject = lib?.subjects.find((s) => s.materials.some((m) => m.id === mid));
  const book = subject?.materials.find((m) => m.id === mid) ?? null;
  const kinds = new Map(lib?.subjects.flatMap((s) => s.materials.map((m) => [m.id, m.kind] as const)) ?? []);
  const go = (m: number | null) => { window.location.hash = m == null ? "#reader" : `#reader/${m}/${readJson<Record<string, Place>>(PLACE_KEY, {})[m]?.page ?? 1}/`; };
  const close = (m: number) => {
    const n = closeTab(tabs, m);
    setTabs(n); localStorage.setItem(TABS_KEY, JSON.stringify(n));
    if (m === mid) go(n.at(-1) ?? null);
  };

  return (
    <>
      <div role="tablist" aria-label="Open books" className="r-tabs" style={{ display: "flex", gap: 6, alignItems: "flex-end", flexWrap: "wrap" }}>
        {tabs.map((t) => (
          <div key={t} role="tab" aria-selected={t === mid}
            style={{ height: 36, borderRadius: 12, padding: "0 6px 0 12px", display: "flex", alignItems: "center", gap: 6, fontSize: 13,
              color: t === mid ? "var(--strong)" : "var(--ink-muted)", background: t === mid ? "rgb(var(--fg-rgb) / 0.09)" : "none" }}>
            <button onClick={() => go(t)} style={{ display: "flex", alignItems: "center", gap: 10, background: "none", border: 0, color: "inherit", cursor: "pointer", padding: 0 }}>
              {titles.get(t) ?? `book ${t}`}
            </button>
            <button aria-label="Close" onClick={() => close(t)} className="b-iconbtn" style={{ width: 24, height: 24 }}><Icon name="close" size={12} /></button>
          </div>
        ))}
        <a href="#library" aria-label="Open a book" title="Open a book from the library" className="b-iconbtn"
          style={{ width: 36, height: 36, borderRadius: 12 }}><Icon name="plus" size={15} /></a>
      </div>
      {mid == null ? (
        <p className="dim serif" style={{ fontSize: 17 }}>No book is open. Open one from the <a href="#library">library</a> or from a search result.</p>
      ) : lib == null ? <Thinking label="opening" /> : (kinds.get(mid) ?? "pdf") !== "pdf" ? (
        <TextBook key={mid} material={mid} line={page} chunk={chunk} />
      ) : (
        <Book key={mid} theme={theme} material={mid} book={book} subject={subject?.name ?? ""} page={Number.isFinite(page) ? page : NaN} chunk={chunk} nav={nav} />
      )}
    </>
  );
}

type BookProps = { theme: Theme; material: number; book: MaterialRow | null; subject: string; page: number; chunk: number; nav: number };

function Book({ theme, material, book, subject, page, chunk, nav }: BookProps) {
  const [err, setErr] = useState<string | null>(null);
  const docs = useMemo(() => [{
    source: async (): Promise<OpenInput> => {
      const r = await fetch(api.fileUrl(material));
      if (!r.ok) { setErr(`cannot open the PDF: ${r.status}`); throw new Error(String(r.status)); }
      return { kind: "bytes", id: `m${material}`, bytes: new Uint8Array(await r.arrayBuffer()) };
    },
  }], [material]);
  return (
    <div style={{ flex: 1, display: "flex", flexDirection: "column", alignItems: "stretch", gap: 18 }}>
      {/* the page on the glass: the paper becomes transparent (reader.ts: NIGHT_ALPHA after inversion, DAY_ALPHA in the light theme) */}
      <svg width="0" height="0" aria-hidden="true" style={{ position: "absolute" }}>
        <filter id="night-page" colorInterpolationFilters="sRGB"><feColorMatrix type="matrix" values={NIGHT_ALPHA} /></filter>
        <filter id="day-page" colorInterpolationFilters="sRGB"><feColorMatrix type="matrix" values={DAY_ALPHA} /></filter>
      </svg>
      {err && <p className="err caption">{err}</p>}
      <Viewer engine={engine} plugins={plugins} initialDocuments={docs}>
        <DocumentGate fallback={<Thinking label="opening" />}>
          <Head book={book} subject={subject} />
          <PageWindow>
            <Stage style={{ height: "100%" }}>
              {() => (
                <>
                  <div style={{ position: "absolute", inset: 0, filter: pageFilter(theme) }}><RenderLayer /></div>
                  <SearchLayer />
                </>
              )}
            </Stage>
            <div className="r-bar"><Toolbar material={material} page={page} chunk={chunk} nav={nav} onMark={() => {}} /></div>
          </PageWindow>
        </DocumentGate>
      </Viewer>
    </div>
  );
}

/** The page on the glass, down to the bottom of the screen; the toolbar floats on it. */
function PageWindow({ children }: { children: React.ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [h, setH] = useState(480);
  useLayoutEffect(() => {
    const fit = () => {
      const el = box.current;
      if (!el) return;
      const top = el.getBoundingClientRect().top + window.scrollY;
      setH(Math.max(420, Math.round(window.innerHeight - top - 16)));
    };
    fit();
    window.addEventListener("resize", fit);
    const ro = new ResizeObserver(fit);
    if (box.current?.parentElement) ro.observe(box.current.parentElement);
    const mo = new MutationObserver(fit);  // Focus hides the tabs: the window moves up and grows to the bottom again
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    return () => { window.removeEventListener("resize", fit); ro.disconnect(); mo.disconnect(); };
  }, []);
  return <div ref={box} className="b-page is-glass r-window" style={{ height: h }}>{children}</div>;
}

/** The final mockup's head: the path «Subject / Book» and the title of the section on the page you are reading. */
function Head({ book, subject }: { book: MaterialRow | null; subject: string }) {
  const { currentPageIndex } = useStageState((s) => s);
  const here = book ? sectionAt(book.sections, currentPageIndex + 1) : null;
  return (
    <header className="r-head" style={{ display: "flex", flexDirection: "column", gap: 14, paddingTop: 12 }}>
      <div className="r-crumbs" style={{ fontSize: 13, color: "var(--ink-muted)", display: "flex", gap: 8, flexWrap: "wrap" }}>
        <a href="#library" style={{ color: "var(--ink-muted)", textDecoration: "none" }}>{subject || "Library"}</a>
        <span aria-hidden="true">/</span><span style={{ color: "var(--ink-soft)" }}>{book?.title ?? ""}</span>
      </div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 16 }}>
        <h1 className="b-h1" style={{ lineHeight: 1.1 }}>{here?.title ?? book?.title ?? ""}</h1>
        <FocusButton />
      </div>
    </header>
  );
}

/** Focus (design "08 — UX 3"): hides the rail and the book tabs, keeps the page; remembered, undone on leaving the reader. */
function FocusButton() {
  const [on, setOn] = useState(() => localStorage.getItem(FOCUS_KEY) === "1");
  useEffect(() => {
    document.documentElement.classList.toggle("reading-focus", on);
    localStorage.setItem(FOCUS_KEY, on ? "1" : "0");
    return () => document.documentElement.classList.remove("reading-focus");
  }, [on]);
  return (
    <button className="b-chip" aria-pressed={on} onClick={() => setOn(!on)} style={{ flex: "none" }}>
      {on ? "Exit focus" : "Focus"}
    </button>
  );
}

/** «Page N of M» and Fit (design "08 — UX 3", minimal); zoom by Ctrl+wheel or pinch. Goes to the page in the address, marks the fragment, remembers where you are
 *  and the zoom each book was left at. */
function Toolbar({ material, page, chunk, nav, onMark }: { material: number; page: number; chunk: number; nav: number; onMark: (m: string | null) => void }) {
  const stage = useStage();
  const search = useSearch();
  const { currentPageIndex, pageCount } = useStageState((s) => s);
  const landed = useRef<number | null>(null);  // the navigation already gone to (#52)
  const setMark = onMark;

  const opened = useRef(false);
  const fitting = useRef<string | null>(null);  // the fit mode asked for; the zoom event still carries the old mode
  const fit = (mode: "fit-width" | "fit-page") => {  // already fitted: no event comes, so the mark does not outlive the click
    localStorage.setItem(ZOOM_KEY, JSON.stringify(rememberZoom(readJson<Record<string, Zoom>>(ZOOM_KEY, {}), material, NaN, mode)));
    fitting.current = mode; stage.zoomTo({ mode });
    setTimeout(() => { if (fitting.current === mode) fitting.current = null; }, 400);
  };
  useEffect(() => {  // the zoom the book was left at, else the page fills the window's width
    if (pageCount <= 0 || opened.current) return;
    opened.current = true;
    const z = zoomOnOpen(readJson<Record<string, Zoom>>(ZOOM_KEY, {}), material);
    if ("mode" in z) fit(z.mode); else stage.zoomTo(z);
  }, [pageCount, stage, material]);
  useStageEvent((s) => s.onZoomChanged, (e) => {  // + and −, a pinch or Fit width: remembered for this book
    if (!opened.current) return;
    const mode = fitting.current ?? "custom";
    fitting.current = null;
    localStorage.setItem(ZOOM_KEY, JSON.stringify(rememberZoom(readJson<Record<string, Zoom>>(ZOOM_KEY, {}), material, e.level, mode)));
  });
  useEffect(() => {
    if (!shouldLand(landed.current, nav, pageCount)) return;
    landed.current = nav;
    if (Number.isFinite(page) && page >= 1) stage.goToPage(page - 1, { behavior: "instant" } as never);
  }, [pageCount, page, nav, stage]);

  useEffect(() => {
    if (!Number.isFinite(chunk) || pageCount <= 0) { search.clear(); setMark(null); return; }
    let live = true;
    api.chunk(chunk).then(async (c) => {
      const pattern = highlightPattern(c.text);
      if (!live) return;
      if (!pattern) { setMark("fragment not found on this page"); return; }
      const hit = await markOnPage<SearchHit>(search, { text: pattern, regex: true }, c.page - 1);  // its page only (#30)
      if (!live) return;
      setMark(hit ? "fragment marked" : "fragment not found on this page");
      if (hit) search.goToHit(hit);
    }).catch(() => live && setMark(null));
    return () => { live = false; };
  }, [chunk, pageCount, search, nav]);

  useEffect(() => {
    if (pageCount <= 0) return;
    const p = currentPageIndex + 1;
    const all = readJson<Record<string, Place>>(PLACE_KEY, {});
    all[material] = { page: p, pages: pageCount };
    localStorage.setItem(PLACE_KEY, JSON.stringify(all));
    history.replaceState(null, "", `#reader/${material}/${p}/${Number.isFinite(chunk) ? chunk : ""}`);
  }, [currentPageIndex, pageCount, material, chunk]);

  useEffect(() => {  // A4: the engine learns where you read; a page you only flip past is not reported
    if (pageCount <= 0) return;
    const t = setTimeout(() => { api.reading(material, currentPageIndex + 1).catch(() => {}); }, 1500);
    return () => clearTimeout(t);
  }, [currentPageIndex, pageCount, material]);

  return (
    <div className="r-tools m-liq" role="toolbar" aria-label="Page">
      <span className="r-num">Page {currentPageIndex + 1} of {pageCount}</span>
      <button className="b-chip r-fit" onClick={() => fit("fit-width")}>Fit</button>
    </div>
  );
}
