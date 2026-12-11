import { describe, expect, it } from "vitest";

import { DAY_ALPHA, NIGHT_ALPHA, NIGHT_FILTER, pageFilter, sectionAt } from "./reader";
import type { SectionRow } from "./api";

describe("reader look", () => {
  it("night inverts the page and turns the hues back", () => {
    expect(NIGHT_FILTER).toContain("invert(1)");
    expect(NIGHT_FILTER).toContain("hue-rotate(180deg)");
  });

  it("night turns the black paper transparent, so the text lies on the glass without a page box", () => {
    expect(NIGHT_FILTER).toContain("url(#night-page)");
    expect(NIGHT_FILTER).not.toContain("contrast");
    // the alpha row takes the pixel's brightness: black paper -> alpha 0, white text -> alpha 1
    const alpha = NIGHT_ALPHA.trim().split(/\s+/).slice(15, 20).map(Number);
    expect(alpha).toEqual([0.2126, 0.7152, 0.0722, 0, 0]);
  });
});

const sec = (id: number, level: number, page_from: number, page_to: number): SectionRow =>
  ({ id, title: `S${id}`, level, page_from, page_to, status: "ok", source: "toc", chunks: 1, kind: null, service: false });

describe("sectionAt", () => {
  it("names the deepest section that holds the page", () => {
    const s = [sec(1, 1, 1, 10), sec(2, 2, 3, 5), sec(3, 2, 6, 10)];
    expect(sectionAt(s, 4)?.id).toBe(2);
    expect(sectionAt(s, 1)?.id).toBe(1);
    expect(sectionAt(s, 7)?.id).toBe(3);
  });
  it("is null outside every section", () => {
    expect(sectionAt([sec(1, 1, 3, 5)], 1)).toBeNull();
  });
});

describe("pageFilter", () => {
  it("follows the hub's theme: at night inverted, the black paper transparent", () => {
    expect(pageFilter("night")).toBe(NIGHT_FILTER);
  });
  it("in the light theme: not inverted, the white paper transparent", () => {
    expect(pageFilter("light")).toBe("url(#day-page)");
    // the alpha row is the darkness times the pixel's own alpha: white paper -> 0, black ink -> 1, and the empty
    // margin around the page (transparent black) stays transparent instead of turning into dark ink
    const alpha = DAY_ALPHA.trim().split(/\s+/).slice(15, 20).map(Number);
    expect(alpha).toEqual([-0.2126, -0.7152, -0.0722, 1, 0]);
    const at = (r: number, g: number, b: number, a: number) => alpha[0] * r + alpha[1] * g + alpha[2] * b + alpha[3] * a + alpha[4];
    expect(at(0, 0, 0, 0)).toBeCloseTo(0);
    expect(at(1, 1, 1, 1)).toBeCloseTo(0);
    expect(at(0, 0, 0, 1)).toBeCloseTo(1);
  });
});

import { UPLOAD_ACCEPT, canUpload, chunkLines } from "./reader";

describe("text materials", () => {
  it("accepts PDFs, Markdown, text and code, nothing else", () => {
    for (const name of ["book.PDF", "notes.md", "lecture.txt", "rsa_tools.py", "App.tsx", "main.go", "lib.rs", "Main.java"]) {
      expect(canUpload(name)).toBe(true);
    }
    for (const name of ["photo.heic", "slides.pptx", "book.epub", "README", "doc.docx"]) expect(canUpload(name)).toBe(false);
    expect(UPLOAD_ACCEPT).toContain(".md");
  });

  it("marks the lines of a fragment, from its first line while the lines are part of it", () => {
    const lines = ["def modulus(p, q):", "    return p * q", "", "class KeyPair:", "    pass"];
    expect(chunkLines(lines, 1, "def modulus(p, q): return p * q")).toEqual([1, 2]);
    expect(chunkLines(lines, 4, "class KeyPair: pass")).toEqual([4, 5]);
    expect(chunkLines(lines, 9, "anything")).toEqual([5, 5]);
  });
});
