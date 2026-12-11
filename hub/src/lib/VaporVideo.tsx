import { useEffect, useRef } from "react";

import { fieldScaleX } from "./vapor";

/** The recording (scripts/vapor, spike 2026-12-10): Dampf phase 5, a loop that closes on itself - each noise layer
 * goes round a circle at Dampf's drift speed, so the last frame runs on into the first; nothing is blended.
 * Frame 3200x1000: top 800 rows = density / 1.2 (left) | deep mix (right); bottom 200 rows = four 400x200 tiles of
 * the vapour already blurred as the glass blurs it (Gaussian, sigma 24 css px): blur(a), blur(a(1-s)), blur(a s (1-m)),
 * blur(a s m) - the premultiplied colour is fog*B1 + mid*B2 + deep*B3 with alpha B0, for either theme. */
// the 10-minute loop lives only on machines that baked it (~65 MB, not in git); else the 10 s loop from git
const SOURCES = ["/vapor/vapor-loop-long.mp4", "/vapor/vapor-loop.mp4"];
const FIELD_ROWS = 0.8; // share of the frame's height taken by the two sharp fields
const SEED = 3.7; // Dampf's default seed: the grain falls where the live shader's would

const VERT = "attribute vec2 p; void main(){ gl_Position = vec4(p, 0.0, 1.0); }";
// The same colour and grain formulas as Dampf's vapour (hub/src/implace/implace.js), fed by the recorded fields.
const FRAG = `precision highp float;
uniform vec2 uRes; uniform float uSx; uniform vec3 uFog, uMid, uDeep; uniform sampler2D uVid;
uniform vec4 uGlass0, uGlass1;  // the glass column and rail, in canvas pixels (x0, y0, x1, y1), y up
float hash(vec2 p){ p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
void main(){
  vec2 fc = gl_FragCoord.xy; vec2 uv = fc / uRes;
  float ux = clamp(uv.x * uSx, 0.0, 1.0); float vy = 1.0 - clamp(uv.y, 0.0, 1.0);
  bvec4 in0 = bvec4(fc.x >= uGlass0.x, fc.y >= uGlass0.y, fc.x < uGlass0.z, fc.y < uGlass0.w);
  bvec4 in1 = bvec4(fc.x >= uGlass1.x, fc.y >= uGlass1.y, fc.x < uGlass1.z, fc.y < uGlass1.w);
  if (all(in0) || all(in1)) {
    // under the glass: the blurred vapour from the tiles (the browser no longer blurs it every frame)
    float tx = clamp(ux, 0.002, 0.998) / 8.0; float ty = ${FIELD_ROWS.toFixed(1)} + vy * (1.0 - ${FIELD_ROWS.toFixed(1)});
    float b0 = texture2D(uVid, vec2(tx, ty)).r, b1 = texture2D(uVid, vec2(tx + 0.125, ty)).r;
    float b2 = texture2D(uVid, vec2(tx + 0.25, ty)).r, b3 = texture2D(uVid, vec2(tx + 0.375, ty)).r;
    gl_FragColor = vec4(uFog * b1 + uMid * b2 + uDeep * b3, b0); return;
  }
  float x = ux * 0.4995; float y = vy * ${FIELD_ROWS.toFixed(1)};
  float dens = texture2D(uVid, vec2(x, y)).r * 1.2;
  float m = texture2D(uVid, vec2(0.5005 + x, y)).r;
  float g = hash(floor(fc) + ${SEED.toFixed(1)});
  float a = clamp(dens * 1.25 + (g - 0.5) * 0.7 * smoothstep(0.02, 0.5, dens), 0.0, 1.0) * smoothstep(0.03, 0.12, dens);
  vec3 col = mix(uFog, mix(uMid, uDeep, m), smoothstep(0.1, 0.6, dens));
  gl_FragColor = vec4(col * a, a);
}`;

function cssColor(el: Element, name: string, fallback: number[]): number[] {
  const v = getComputedStyle(el).getPropertyValue(name).trim();
  if (/^#[0-9a-f]{6}$/i.test(v)) return [1, 3, 5].map((i) => parseInt(v.slice(i, i + 2), 16) / 255);
  return fallback;
}

/** Fills its parent with the recorded vapour; calls `onFail` (to fall back to the live shader) if it cannot play.
 *  `hold`: a still frame (Appearance → Static); the glass still follows the column. */
export function VaporVideo({ onFail, onReady, hold = false }: { onFail: () => void; onReady?: () => void; hold?: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const holdRef = useRef(hold);
  const ctl = useRef<((hold: boolean) => void) | null>(null);
  useEffect(() => { holdRef.current = hold; ctl.current?.(hold); }, [hold]);
  useEffect(() => {
    const host = box.current;
    if (!host) return;
    const cv = document.createElement("canvas");
    cv.style.cssText = "position:absolute;inset:0;width:100%;height:100%;display:block;pointer-events:none";
    const video = document.createElement("video");
    // on screen but invisible: browsers may not hand out frames of a video that is off screen
    video.style.cssText = "position:absolute;left:0;top:0;width:2px;height:2px;opacity:0.01;pointer-events:none";
    let srcIdx = 0;
    Object.assign(video, { muted: true, loop: true, playsInline: true, src: SOURCES[0] });
    host.append(cv, video);
    const gl = cv.getContext("webgl", { premultipliedAlpha: true, alpha: true, antialias: false, depth: false, stencil: false });
    if (!gl) { onFail(); return () => { cv.remove(); video.remove(); }; }
    const sh = (t: number, s: string) => { const x = gl.createShader(t)!; gl.shaderSource(x, s); gl.compileShader(x); return x; };
    const pr = gl.createProgram()!;
    gl.attachShader(pr, sh(gl.VERTEX_SHADER, VERT)); gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, FRAG)); gl.linkProgram(pr);
    if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) { onFail(); return () => { cv.remove(); video.remove(); }; }
    gl.useProgram(pr);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(pr, "p"); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    const tex = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, tex);
    for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR],
      [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
    const U = (n: string) => gl.getUniformLocation(pr, n);
    gl.uniform1i(U("uVid"), 0);
    gl.clearColor(0, 0, 0, 0);

    let colorsAt = -1e9, alive = true, have = false;
    const glass = [".b-col", ".b-rail"];
    const draw = () => {
      const w = Math.max(2, Math.round(cv.clientWidth)), h = Math.max(2, Math.round(cv.clientHeight));
      if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
      const now = performance.now();
      if (now - colorsAt > 600) {   // the theme's vapour colours, as Dampf reads them
        colorsAt = now;
        gl.uniform3fv(U("uFog"), cssColor(cv, "--glass-fog", [0.29, 0.29, 0.29]));
        gl.uniform3fv(U("uMid"), cssColor(cv, "--glass", [0.77, 0.77, 0.77]));
        gl.uniform3fv(U("uDeep"), cssColor(cv, "--glass-deep", [1, 1, 1]));
      }
      gl.viewport(0, 0, w, h);
      gl.uniform2f(U("uRes"), w, h);
      gl.uniform1f(U("uSx"), fieldScaleX(w / h));
      glass.forEach((sel, i) => {   // where the glass is now, flipped to the canvas's y-up pixels
        // debug: window.__vaporNoGlass = true draws the sharp vapour under the glass too (to compare with CSS blur)
        const r = (window as unknown as { __vaporNoGlass?: boolean }).__vaporNoGlass ? null : document.querySelector(sel)?.getBoundingClientRect();
        if (r) gl.uniform4f(U(`uGlass${i}`), r.left, h - r.bottom, r.right, h - r.top);
        else gl.uniform4f(U(`uGlass${i}`), 0, 0, 0, 0);
      });
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, video);
      gl.clear(gl.COLOR_BUFFER_BIT); gl.drawArrays(gl.TRIANGLES, 0, 3);
      if (!have) { have = true; onReady?.(); }
    };
    // one draw per new video frame (30 per second), not per screen refresh
    // browsers without requestVideoFrameCallback: draw when the video's time moved, checked on every screen refresh
    const rvfc = typeof video.requestVideoFrameCallback === "function";
    let lastT = -1;
    const next = () => (rvfc ? video.requestVideoFrameCallback(onFrame) : requestAnimationFrame(onFrame));
    const onFrame = () => { if (!alive) return; if (rvfc || video.currentTime !== lastT) { lastT = video.currentTime; draw(); } next(); };
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    video.addEventListener("error", () => {
      if (!alive) return;
      if (++srcIdx < SOURCES.length) { video.src = SOURCES[srcIdx]; return; }   // next recording
      onFail();                                                                  // none plays: the live shader
    });
    let tick = 0, looping = false;  // held: no new frames come, so redraw now and then for the glass that moved (Focus, another screen)
    const setHold = (h: boolean) => {
      if (!alive || video.readyState < 2) return;
      clearInterval(tick);
      if (h || still) { video.pause(); draw(); tick = window.setInterval(() => { if (have) draw(); }, 400); return; }
      if (!looping) { looping = true; next(); }
      video.play().catch(() => { if (alive) onFail(); });
    };
    ctl.current = setHold;
    video.addEventListener("loadeddata", () => {
      setHold(holdRef.current);
    }, { once: true });
    const onResize = () => { if (have) draw(); };
    (window as unknown as { __vaporRedraw?: () => void }).__vaporRedraw = () => { if (have) draw(); };
    window.addEventListener("resize", onResize);
    return () => { alive = false; ctl.current = null; clearInterval(tick); window.removeEventListener("resize", onResize); video.pause(); cv.remove(); video.remove(); };
  }, [onFail, onReady]);
  return <div ref={box} style={{ position: "absolute", inset: 0 }} />;
}
