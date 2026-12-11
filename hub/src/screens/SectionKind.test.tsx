import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { SectionKindControl } from "./SectionKind";

const selected = (html: string) => html.match(/<option[^>]*selected=""[^>]*value="([^"]+)"|<option[^>]*value="([^"]+)"[^>]*selected=""/)?.slice(1).find(Boolean);

describe("Section kind", () => {
  it("leaves an untouched service section to the title rule and says it is never matched", () => {
    const html = renderToStaticMarkup(<SectionKindControl kind={null} service onChange={() => {}} />);

    expect(selected(html)).toBe("auto");
    expect(html).toContain("Automatic by title: service");
    expect(html).toContain("never matched");
    expect(html).toContain('aria-label="Section kind"');
  });

  it("shows the user's choice and no service note for a section brought back as content", () => {
    const html = renderToStaticMarkup(<SectionKindControl kind="content" service={false} onChange={() => {}} />);

    expect(selected(html)).toBe("content");
    expect(html).not.toContain("never matched");
  });

  it("is read-only without a handler", () => {
    const html = renderToStaticMarkup(<SectionKindControl kind="service" service />);

    expect(selected(html)).toBe("service");
    expect(html).toMatch(/<select(?=[^>]*disabled="")[^>]*>/);
  });
});
