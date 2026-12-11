// On the feed page: when scrolling settles, read the cards on screen, ask the server, show the hook.
"use strict";

const SETTLE_MS = 1000;      // the screen is still for 1 s after the last scroll
const SHOW_MS = 10000;       // the overlay goes away by itself (~10 s, docs/2-decisions.md)
const GAP_MS = 20000;        // not two hooks in a row
const shown = new Set();     // a card is offered once per page
let timer = null;
let lastShown = 0;
let overlay = null;
let probing = false;

function rectOf(el) {
  const r = el.getBoundingClientRect();
  return { x: r.left, y: r.top, w: r.width, h: r.height };
}

function linksOnScreen() {
  const links = [];
  for (const a of document.querySelectorAll('a[href*="/watch?v="], a[href*="/shorts/"]')) {
    const text = a.getAttribute("title") || a.getAttribute("aria-label") || a.textContent;
    const card = a.closest(CARD_SELECTORS.join(","));
    links.push({ href: a.getAttribute("href"), text, rect: rectOf(a), card: card ? rectOf(card) : null });
  }
  return links;
}

let paused = [];             // videos Cogito paused: dismissal resumes them (design: "restores the feed")

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

// The page does not move under the overlay (owner, 2026-12-11): wheel, touch and scroll keys are held, and a
// scroll that still happens (the scrollbar, autoscroll) is put back - the frame stays on its card
let unlock = null;
function lockScroll() {
  const x = window.scrollX, y = window.scrollY;
  const hold = (e) => { e.preventDefault(); e.stopPropagation(); };
  const keys = (e) => { if (isScrollKey(e)) hold(e); };
  const back = () => { if (window.scrollX !== x || window.scrollY !== y) window.scrollTo(x, y); };
  const opts = { capture: true, passive: false };
  window.addEventListener("wheel", hold, opts);
  window.addEventListener("touchmove", hold, opts);
  window.addEventListener("keydown", keys, opts);
  window.addEventListener("scroll", back, true);
  unlock = () => {
    window.removeEventListener("wheel", hold, opts);
    window.removeEventListener("touchmove", hold, opts);
    window.removeEventListener("keydown", keys, opts);
    window.removeEventListener("scroll", back, true);
    unlock = null;
  };
}

function hide(resume = true) {
  if (overlay) overlay.remove();
  overlay = null;
  if (unlock) unlock();
  if (resume) for (const v of paused) v.play().catch(() => {});
  paused = [];
}

function show(card) {
  hide(false);
  const s = card.answer.section;
  const p = panelText(s);
  paused = [...document.querySelectorAll("video")].filter((v) => !v.paused);
  for (const v of paused) v.pause();

  overlay = el("div", "cogito-overlay");
  const hole = el("div", "cogito-hole");
  Object.assign(hole.style, { left: card.box.x - 6 + "px", top: card.box.y - 6 + "px",
                              width: card.box.w + 12 + "px", height: card.box.h + 12 + "px" });
  const panel = el("div", "cogito-panel");
  const head = el("div", "cogito-head");
  const close = el("button", "cogito-close");
  close.setAttribute("aria-label", "Close");
  close.innerHTML = '<svg viewBox="0 0 14 14" width="14" height="14"><path d="M1 1l12 12M13 1L1 13" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
  head.append(el("span", "cogito-brand", "Cogito"), close);
  const crumbs = el("div", "cogito-crumbs");
  p.crumbs.forEach((c, i) => { if (i) crumbs.append(el("span", "cogito-sep", "/")); crumbs.append(el("span", "", c)); });
  const go = el("button", "cogito-go", "Open in Reader");
  const later = el("button", "cogito-later", "Not now");
  const body = el("p", "cogito-body", panelBody(p.body).text);
  panel.append(head, el("h2", "cogito-title", p.title), body, crumbs, go, later);
  overlay.append(hole, panel);

  go.onclick = async () => {
    go.disabled = true;
    try {
      const reply = await chrome.runtime.sendMessage({ type: "go", hash: `#reader/${s.material_id}/${s.page || 1}/${card.answer.decision.chunk_id || ""}` });
      if (reply?.ok) return;
    } catch (e) { console.warn("cogito:", e); }
    go.textContent = "Reader unavailable · Retry";
    go.disabled = false;
  };
  later.onclick = close.onclick = () => hide();
  overlay.onclick = (e) => { if (e.target === overlay) hide(); };

  // the panel beside the card: right of it if there is room, else left, else below
  const W = 412, gap = 24;
  let left = card.box.x + card.box.w + gap;
  if (left + W > window.innerWidth - 16) left = card.box.x - gap - W;
  if (left < 16) left = Math.max(16, Math.min(card.box.x, window.innerWidth - W - 16));
  panel.style.left = left + "px";
  document.body.append(overlay);
  lockScroll();
  // measured once it is laid out: a long chapter title makes the panel taller than any fixed guess
  panel.style.top = Math.max(16, Math.min(card.box.y, window.innerHeight - panel.offsetHeight - 16)) + "px";
  const mine = overlay;
  setTimeout(() => { if (overlay === mine) hide(); }, SHOW_MS);
  // the comment comes after (M8): it replaces the quote only while this overlay is still up
  chrome.runtime.sendMessage({ type: "comment", text: card.title, section_id: s.id, chunk_id: card.answer.decision.chunk_id ?? null })
    .then((reply) => {
      if (overlay !== mine) return;
      const b = panelBody(p.body, reply);
      if (!b.isComment) return;
      body.textContent = b.text;
      body.classList.add("is-comment");
      // the comment is longer than the quote: keep the whole panel on screen
      panel.style.top = Math.max(16, Math.min(card.box.y, window.innerHeight - panel.offsetHeight - 16)) + "px";
    })
    .catch(() => {});
}

async function look() {
  if (document.hidden || overlay || Date.now() - lastShown < GAP_MS || probing) return;
  const visible = pickCards(linksOnScreen(), { w: window.innerWidth, h: window.innerHeight });
  const cards = visible.filter((c) => !shown.has(c.address));
  if (!visible.length && location.pathname === "/") { settle(); return; }
  if (!cards.length) return;
  probing = true;
  try {
    const answer = await chrome.runtime.sendMessage({ type: "probe", cards });
    if (!answer || answer.error) { console.warn("cogito:", answer?.error); return; }
    if (document.hidden) return;
    const fresh = pickCards(linksOnScreen(), { w: window.innerWidth, h: window.innerHeight })
      .filter(c => !shown.has(c.address));
    if (fresh.length !== cards.length || fresh.some((c, i) => c.address !== cards[i].address || c.title !== cards[i].title)) {
      settle();
      return;
    }
    if (!answer.section || answer.decision.action !== "show") return;
    const card = fresh[answer.item];
    shown.add(card.address);
    lastShown = Date.now();
    show({ ...card, answer });
  } catch (e) { console.warn("cogito:", e); }
  finally { probing = false; }
}

function settle() {
  clearTimeout(timer);
  timer = setTimeout(look, SETTLE_MS);
}

window.addEventListener("scroll", settle, { passive: true });
document.addEventListener("yt-navigate-finish", settle);
document.addEventListener("visibilitychange", settle);
window.addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); });
settle();
