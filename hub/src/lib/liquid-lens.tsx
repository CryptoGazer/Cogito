"use client";

import { useEffect } from "react";

/** The glass blocks the lab's "Liquid Glass" lenses (the same blocks as the app's glass in counter.css). */
const BLOCKS =
  ".im-field, .im-drop, .im-tile:not(.ct-memo-open):not(.is-primary), .im-plan-c.is-now, .ct-memo";

/** Only Chromium runs an SVG filter inside backdrop-filter; elsewhere the CSS look stays without the lens. */
function lensable(): boolean {
  if (typeof navigator === "undefined") return false;
  const ua = (navigator as Navigator & { userAgentData?: { brands: { brand: string }[] } }).userAgentData;
  return !!ua?.brands?.some((b) => /Chromium/i.test(b.brand));
}

/**
 * A displacement map for a rounded block of w x h CSS pixels and corner radius r: neutral grey inside,
 * and in a band along the edge the colour pushes the sample inwards along the edge's normal, harder
 * the closer to the edge (a thick glass rim bending what is behind it). Drawn at half size.
 */
function lensMap(w: number, h: number, r: number): string {
  const k = 0.5;
  const cw = Math.max(2, Math.round(w * k));
  const ch = Math.max(2, Math.round(h * k));
  const cv = document.createElement("canvas");
  cv.width = cw;
  cv.height = ch;
  const g = cv.getContext("2d");
  if (!g) return "";
  const img = g.createImageData(cw, ch);
  const band = Math.min(20, Math.min(w, h) * 0.32);
  const hw = w / 2;
  const hh = h / 2;
  const rr = Math.min(r, hw, hh);
  for (let j = 0; j < ch; j++) {
    for (let i = 0; i < cw; i++) {
      // the point from the centre, and the rounded rectangle's signed distance and outward normal
      const px = (i + 0.5) / k - hw;
      const py = (j + 0.5) / k - hh;
      const qx = Math.abs(px) - (hw - rr);
      const qy = Math.abs(py) - (hh - rr);
      let d: number;
      let nx: number;
      let ny: number;
      if (qx > 0 && qy > 0) {
        const l = Math.hypot(qx, qy) || 1;
        d = l - rr;
        nx = qx / l;
        ny = qy / l;
      } else if (qx > qy) {
        d = qx - rr;
        nx = 1;
        ny = 0;
      } else {
        d = qy - rr;
        nx = 0;
        ny = 1;
      }
      nx *= Math.sign(px) || 1;
      ny *= Math.sign(py) || 1;
      // inside depth 0 at the edge; a lens profile: steep at the rim, flat inside
      const t = Math.max(0, Math.min(1, 1 + d / band));
      const s = t * t * (3 - 2 * t);
      const o = (j * cw + i) * 4;
      img.data[o] = 128 - 127 * nx * s;
      img.data[o + 1] = 128 - 127 * ny * s;
      img.data[o + 2] = 128;
      img.data[o + 3] = 255;
    }
  }
  g.putImageData(img, 0, 0);
  return cv.toDataURL("image/png");
}

const NS = "http://www.w3.org/2000/svg";

/**
 * The final variant's lens («Финал · B2 + поиск B4 · оранж/бирюза · изгиб 12»): the backdrop is softened a little, the map bends it
 * at the rim (red a little more, blue a little less: a fringe), then the light is lifted and saturated, and the warm part of the rim
 * is tinted orange and the cold part teal.
 */
const tint = (base: LensBase) =>
  '<feComponentTransfer in="all" result="lit"><feFuncR type="linear" slope="1.14"/><feFuncG type="linear" slope="1.14"/><feFuncB type="linear" slope="1.14"/></feComponentTransfer>' +
  '<feColorMatrix in="lit" type="saturate" values="2.8" result="sat"/>' +
  // the warm excess (red over the grey) and the cold excess (green and blue over the grey)
  '<feColorMatrix in="sat" type="matrix" values="0.7874 -0.7152 -0.0722 0 0  -0.2126 0.2848 -0.0722 0 0  -0.2126 -0.7152 0.9278 0 0  0 0 0 1 0" result="pos"/>' +
  '<feColorMatrix in="sat" type="matrix" values="-0.7874 0.7152 0.0722 0 0  0.2126 -0.2848 0.0722 0 0  0.2126 0.7152 -0.9278 0 0  0 0 0 1 0" result="neg"/>' +
  '<feColorMatrix in="pos" type="matrix" values="3.00 0 0 0 0  1.62 0 0 0 0  0.72 0 0 0 0  0 0 0 1 0" result="cor"/>' +
  '<feColorMatrix in="neg" type="matrix" values="0.54 0 0 0 0  2.31 0 0 0 0  2.13 0 0 0 0  0 0 0 1 0" result="cte"/>' +
  // the design names an input "bent" that does not exist, so the browser takes the previous result, "cte": the glass shows only
  // the fringes on black (the night look). The light theme takes the bent backdrop itself, "lit", as the base instead.
  `<feComposite in="${base}" in2="cor" operator="arithmetic" k1="0" k2="1" k3="1" k4="0" result="t1"/>` +
  '<feComposite in="t1" in2="cte" operator="arithmetic" k1="0" k2="1" k3="1" k4="0"/>';

/** What the fringes are laid on: "cte" (as in the design: dark glass, night) or "lit" (the bent backdrop: clear glass, light theme). */
export type LensBase = "cte" | "lit";

function lensFilter(id: string, w: number, h: number, href: string, base: LensBase): SVGFilterElement {
  const f = document.createElementNS(NS, "filter");
  const S = 34;
  const ch = [
    ["r", S + 3.6, "1 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1 0"],
    ["g", S, "0 0 0 0 0  0 1 0 0 0  0 0 0 0 0  0 0 0 1 0"],
    ["b", S - 3.6, "0 0 0 0 0  0 0 0 0 0  0 0 1 0 0  0 0 0 1 0"],
  ] as const;
  Object.entries({ id, x: "0", y: "0", width: String(w), height: String(h), filterUnits: "userSpaceOnUse",
    primitiveUnits: "userSpaceOnUse", "color-interpolation-filters": "sRGB" }).forEach(([a, v]) => f.setAttribute(a, v));
  f.innerHTML =
    `<feImage x="0" y="0" width="${w}" height="${h}" preserveAspectRatio="none" result="map" href="${href}"/>` +
    '<feGaussianBlur in="SourceGraphic" stdDeviation="1.1" result="soft"/>' +
    ch.map(([c, sc, m]) =>
      `<feDisplacementMap in="soft" in2="map" scale="${sc}" xChannelSelector="R" yChannelSelector="G" result="d${c}"/>` +
      `<feColorMatrix in="d${c}" type="matrix" values="${m}" result="c${c}"/>`).join("") +
    '<feBlend in="cr" in2="cg" mode="screen" result="rg"/><feBlend in="rg" in2="cb" mode="screen" result="all"/>' + tint(base);
  return f;
}

/**
 * While `on`, gives every glass block in `root` (or every element matching `selector`) its own lens filter (sized to it, shared by blocks of the
 * same size) through the `--lq-f` property lab.css reads in backdrop-filter. Chromium only.
 */
export function useLiquidLens(root: React.RefObject<HTMLElement | null>, on: boolean, selector: string = BLOCKS, base: LensBase = "cte") {
  useEffect(() => {
    const host = root.current;
    if (!on || !host || !lensable()) return;
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("width", "0");
    svg.setAttribute("height", "0");
    svg.style.position = "absolute";
    svg.style.pointerEvents = "none";
    document.body.appendChild(svg);
    const made = new Map<string, string>();
    const seen = new Set<HTMLElement>();
    let n = 0;
    let raf = 0;

    const fit = () => {
      raf = 0;
      const now = new Set(host.querySelectorAll<HTMLElement>(selector));
      seen.forEach((el) => {
        if (!now.has(el)) {
          el.style.removeProperty("--lq-f");
          ro.unobserve(el);
          seen.delete(el);
        }
      });
      now.forEach((el) => {
        if (!seen.has(el)) {
          seen.add(el);
          ro.observe(el);
        }
        const w = Math.round(el.offsetWidth);
        const h = Math.round(el.offsetHeight);
        if (w < 8 || h < 8) return;
        const r = Math.round(parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0);
        const key = `${w}x${h}r${r}${base}`;
        let id = made.get(key);
        if (!id) {
          id = `lab-lq-${++n}`;
          svg.appendChild(lensFilter(id, w, h, lensMap(w, h, r), base));
          made.set(key, id);
        }
        el.style.setProperty("--lq-f", `url(#${id})`);
      });
    };
    const soon = () => {
      if (!raf) raf = requestAnimationFrame(fit);
    };
    const ro = new ResizeObserver(soon);
    const mo = new MutationObserver(soon);
    mo.observe(host, { subtree: true, childList: true, attributes: true, attributeFilter: ["class"] });
    soon();
    return () => {
      cancelAnimationFrame(raf);
      mo.disconnect();
      ro.disconnect();
      seen.forEach((el) => el.style.removeProperty("--lq-f"));
      svg.remove();
    };
  }, [root, on, selector, base]);
}
