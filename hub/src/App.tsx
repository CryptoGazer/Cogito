import { capLook } from "./lib/status";
import { useCallback, useEffect, useRef, useState } from "react";

import { TEXTURE_BIG, TEXTURE_DUST, TEXTURE_REACH, TEXTURE_STEPS, Texture } from "./implace/implace";
import { api, type Caps } from "./lib/api";
import { useLiquidLens } from "./lib/liquid-lens";
import { THEME_KEY, nextTheme, themeOf, type Theme } from "./lib/theme";
import { BACKDROP_KEY, backdropOf, type Backdrop } from "./lib/backdrop";
import { vaporMode } from "./lib/vapor";
import { VaporVideo } from "./lib/VaporVideo";
import { Appearance } from "./screens/Appearance";
import { Graph } from "./screens/Graph";
import { Library } from "./screens/Library";
import { Probe } from "./screens/Probe";
import { Reader } from "./screens/Reader";
import { SearchPalette, useSearchKey } from "./screens/SearchPalette";
import { nextRoute, type Route } from "./lib/readerNav";
import { Icon } from "./lib/icons";

/** Routes by hash: #library, #graph, #reader/<material>/<page>/<chunk>, #probe. Search is a pop-up, not a page. */
function useRoute() {
  const [route, setRoute] = useState<Route>({ hash: window.location.hash || "#library", nav: 0 });
  useEffect(() => {  // a link back to a hash seen before is a new navigation too (#52)
    const on = () => setRoute((r) => nextRoute(r, window.location.hash || "#library"));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const [name, ...rest] = route.hash.slice(1).split("/");
  return { name, args: rest.map((x) => (x === "" ? NaN : Number(x))), nav: route.nav };
}

/** Dampf behind everything: phase 5 of the night kit, as in the design (variant B). */
const PHASE = "5" as const;

const NAV = [
  ["library", "Library"],
  ["graph", "Graph — how sections connect"],
  ["reader", "Reader"],
  ["probe", "Probe — the engine's test stand"],
] as const;

export function App() {
  const route = useRoute();
  const [caps, setCaps] = useState<Caps | null>(null);
  const [down, setDown] = useState<string | null>(null);
  const root = useRef<HTMLDivElement>(null);

  // the old #search link opens the pop-up over the library
  const [finding, setFinding] = useState(() => window.location.hash === "#search");
  const toggle = useCallback(() => setFinding((f) => !f), []);
  const close = useCallback(() => setFinding(false), []);
  useSearchKey(toggle);
  // light by default (owner, 2026-12-10); the Dampf re-reads its colours from the CSS variables, so it follows at once
  const [theme, setTheme] = useState<Theme>(() => themeOf(localStorage.getItem(THEME_KEY)));
  useEffect(() => { document.documentElement.dataset.theme = theme; localStorage.setItem(THEME_KEY, theme); }, [theme]);
  const [backdrop, setBackdrop] = useState<Backdrop>(() => backdropOf(localStorage.getItem(BACKDROP_KEY)));
  useEffect(() => { document.documentElement.dataset.backdrop = backdrop; localStorage.setItem(BACKDROP_KEY, backdrop); }, [backdrop]);
  const [appearance, setAppearance] = useState(false);
  const closeAppearance = useCallback(() => setAppearance(false), []);
  // the vapour from a 30 s recording (owner, 2026-12-10); ?vapor=live, or a failing video, gives the live shader
  const [vapor, setVapor] = useState(() => vaporMode(window.location.search));
  const toLive = useCallback(() => { setVapor("live"); setBaked(false); }, []);
  // once the recording plays, its blurred tiles stand in for the glass's own blur: the browser stops blurring every frame
  const [baked, setBaked] = useState(false);
  const onBaked = useCallback(() => setBaked(true), []);
  // night: the design's dark lens (fringes on black); light: the same fringes on the bent backdrop, or the glass turns black
  useLiquidLens(root, true, ".g-liquid, .g-liquid-rund, .m-liq", theme === "night" ? "cte" : "lit");

  useEffect(() => {  // live: a model server started or stopped shows within 15 s
    const read = () => api.caps().then((c) => { setCaps(c); setDown(null); }, (e) => setDown(String(e)));
    read();
    const t = setInterval(read, 15000);
    return () => clearInterval(t);
  }, []);

  const here = route.name === "reader" || route.name === "probe" || route.name === "graph" ? route.name : "library";
  return (
    <div className={`b-root ${baked ? "vapor-baked" : ""}`} ref={root}>
      <div className="b-bg" aria-hidden="true">
        {vapor === "video" ? <VaporVideo onFail={toLive} onReady={onBaked} hold={backdrop === "static"} /> : (
          <Texture variant="fog" vapor density={TEXTURE_STEPS[PHASE]} bigMix={TEXTURE_BIG[PHASE] ?? 0}
          dust={TEXTURE_DUST[PHASE] ?? 1} reach={TEXTURE_REACH[PHASE] ?? 0} />
        )}
      </div>
      <div className="b-frame">
        <nav className="b-rail m-lvl" aria-label="Sections">
          <span className="b-mark" aria-label="Cogito">C</span>
          {NAV.slice(0, 1).map(([k, label]) => (
            <a key={k} href={`#${k}`} aria-label={label} title={label} aria-current={here === k && !finding ? "page" : undefined}
              className={`b-railbtn ${here === k && !finding ? "is-on" : ""}`}><Icon name={k} /></a>
          ))}
          <button type="button" aria-label="Find in the books (Ctrl K)" title="Find in the books (Ctrl K)" aria-expanded={finding}
            className={`b-railbtn ${finding ? "is-on" : ""}`} onClick={toggle}><Icon name="search" /></button>
          {NAV.slice(1).map(([k, label]) => (
            <a key={k} href={`#${k}`} aria-label={label} title={label} aria-current={here === k && !finding ? "page" : undefined}
              className={`b-railbtn ${here === k && !finding ? "is-on" : ""}`}><Icon name={k} /></a>
          ))}
          <span className="b-sep" aria-hidden="true" style={{ width: 22, height: 1, margin: "4px 0" }} />
          <button type="button" className="b-railbtn" onClick={() => setTheme(nextTheme)}
            aria-label={theme === "light" ? "Night theme" : "Light theme"} title={theme === "light" ? "Night theme" : "Light theme"}>
            <Icon name={theme === "light" ? "moon" : "sun"} />
          </button>
          <button type="button" className={`b-railbtn ${appearance ? "is-on" : ""}`} onClick={() => setAppearance((a) => !a)}
            aria-label="Appearance" title="Appearance" aria-pressed={appearance}>
            <Icon name="wrench" />
          </button>
        </nav>
        <main className="b-main">
          <div className={`b-col m-lvl ${here === "reader" ? "is-wide" : ""}`}>
            {here === "probe" ? <Probe /> : here === "reader" ? (
              <Reader theme={theme} material={route.args[0]} page={route.args[1]} chunk={route.args[2]} nav={route.nav} />
            ) : here === "graph" ? <Graph /> : <Library />}
            <footer className="b-caps caption">
              {down && <span className="err">API is down: run `most serve`</span>}
              {/* the capabilities line is the stand's (stubs visible there); the product screens do without it (owner) */}
              {here === "probe" && caps && Object.entries(caps).map(([k, v]) => (
                <span key={k} className="b-cap">
                  <span className="dim">{k}</span>
                  <span className={`badge ${capLook(v)}`}>{v}</span>
                </span>
              ))}
            </footer>
          </div>
          {finding && <SearchPalette onClose={close} />}
          {appearance && (
            <Appearance theme={theme} backdrop={backdrop} onTheme={setTheme} onBackdrop={setBackdrop}
              onReset={() => { setTheme(themeOf(null)); setBackdrop(backdropOf(null)); }} onClose={closeAppearance} />
          )}
        </main>
      </div>
    </div>
  );
}
