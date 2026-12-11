// Build lab.html for the vapour spike from the hub's own Dampf shader (hub/src/implace/implace.js).
import { readFileSync, writeFileSync } from "node:fs";
const src = readFileSync(process.argv[2], "utf8").replace(/\r/g, "");
const a = src.indexOf("var FRAG = `") + "var FRAG = `".length;
const FRAG = src.slice(a, src.indexOf("`;", a));
const must = (s, x) => { if (!s.includes(x)) throw new Error("not found: " + x.slice(0, 60)); return s; };

// field: the same shader, but it writes the vapour's two fields instead of colour (R = density / 1.2, G = deep mix)
const FIELD = must(FRAG, "    dens *= fadeS;\n").replace("    dens *= fadeS;\n",
  "    dens *= fadeS;\n    gl_FragColor = vec4(clamp(dens / 1.2, 0.0, 1.0), smoothstep(0.55, 0.95, f), 0.0, 1.0); return;\n");

// fieldloop: the fields of a loop that closes on itself. Each noise layer drifts in Dampf along a straight line
// (d * tv); here it goes round a circle at the same speed, starting along d, and is back where it began after one
// period - so the last frame runs on into the first exactly, with nothing blended.
const TQ = "    vec2 q = vec2(fbm3(p + vec2(0.0, tv)), fbm3(p + vec2(5.2, 1.3) - vec2(tv * 0.7, 0.0))) * 0.9375;\n";
const TR = "    vec2 r = vec2(fbm3(p + 3.0 * q + vec2(1.7, 9.2) + tv * 0.5), fbm3(p + 3.0 * q + vec2(8.3, 2.8) - tv * 0.4)) * 0.9375;\n";
const LOOP = must(must(FIELD, TQ), TR).replace(TQ,
  "    float th = 6.2831853 * uLoopPhase; vec2 cc = uLoopR * vec2(sin(th), 1.0 - cos(th));\n" +
  "    float t0 = uLoopTv0;\n" +
  "    vec2 q = vec2(fbm3(p + vec2(0.0, t0) + circ(vec2(0.0, 1.0), cc)), fbm3(p + vec2(5.2, 1.3) - vec2(t0 * 0.7, 0.0) + circ(vec2(-0.7, 0.0), cc))) * 0.9375;\n")
  .replace(TR,
  "    vec2 r = vec2(fbm3(p + 3.0 * q + vec2(1.7, 9.2) + t0 * 0.5 + circ(vec2(0.5, 0.5), cc)), fbm3(p + 3.0 * q + vec2(8.3, 2.8) - t0 * 0.4 + circ(vec2(-0.4, -0.4), cc))) * 0.9375;\n")
  .replace("void main(){", "uniform float uLoopPhase, uLoopR, uLoopTv0;\n// the circle cc turned so that it starts along d, scaled by d's speed\nvec2 circ(vec2 d, vec2 cc){ float l = length(d); vec2 e = d / l; return l * (cc.x * e + cc.y * vec2(-e.y, e.x)); }\nvoid main(){");

// baked: noise from a 256x256 texture of lattice values; the smooth (cubic) interpolation is kept by bending the
// sample point inside the texel, so the hardware's bilinear filter gives exactly the shader's noise formula
const noiseFn = FRAG.slice(FRAG.indexOf("float noise(vec2 p){"), FRAG.indexOf("float fbm(vec2 p){"));
const BAKED = must(FRAG, noiseFn).replace(noiseFn,
  "uniform sampler2D uNoise;\nfloat noise(vec2 p){ vec2 i = floor(p); vec2 f = fract(p); vec2 u = f * f * (3.0 - 2.0 * f);\n  return texture2D(uNoise, (i + u + 0.5) / 256.0).r; }\n");

const PLAY = `precision highp float;
uniform vec2 uRes; uniform float uPx, uSeed; uniform vec3 uFog, uMid, uDeep; uniform sampler2D uVid; uniform vec4 uCol; uniform float uBlur;
float hash(vec2 p){ p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
vec2 field(vec2 uv){ float x = clamp(uv.x, 0.0, 1.0) * 0.4995; float y = 1.0 - clamp(uv.y, 0.0, 1.0);
  return vec2(texture2D(uVid, vec2(x, y)).r * 1.2, texture2D(uVid, vec2(0.5005 + x, y)).r); }
vec4 shade(vec2 dm, float g){ float dens = dm.x;
  float a = clamp(dens * 1.25 + (g - 0.5) * 0.7 * smoothstep(0.02, 0.5, dens), 0.0, 1.0) * smoothstep(0.03, 0.12, dens);
  vec3 col = mix(uFog, mix(uMid, uDeep, dm.y), smoothstep(0.1, 0.6, dens)); return vec4(col * a, a); }
void main(){ vec2 fc = gl_FragCoord.xy; vec2 uv = fc / uRes;
  if (uBlur > 0.5 && fc.x >= uCol.x && fc.x < uCol.z) {
    // under the glass column: the vapour already blurred (Gaussian, sigma = 24 css px), grain averaged out (g = 0.5)
    vec4 acc = vec4(0.0); float wsum = 0.0;
    for (int i = 0; i < 25; i++) { float fi = float(i); float r = sqrt((fi + 0.5) / 25.0) * 2.4; float an = fi * 2.39996;
      vec2 o = vec2(cos(an), sin(an)) * r * 24.0 * uPx; float w = exp(-0.5 * r * r);
      acc += shade(field((fc + o) / uRes), 0.5) * w; wsum += w; }
    gl_FragColor = acc / wsum; return; }
  gl_FragColor = shade(field(uv), hash(floor(fc / max(uPx, 1.0)) + uSeed)); }`;

const html = readFileSync("lab.template.html", "utf8")
  .replace("/*FRAG_LIVE*/", JSON.stringify(FRAG)).replace("/*FRAG_FIELD*/", JSON.stringify(FIELD))
  .replace("/*FRAG_BAKED*/", JSON.stringify(BAKED)).replace("/*FRAG_LOOP*/", JSON.stringify(LOOP)).replace("/*FRAG_PLAY*/", JSON.stringify(PLAY));
writeFileSync("lab.html", html);
console.log("lab.html written; FRAG", FRAG.length, "chars");
