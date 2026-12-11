// Feed cards on screen, from the page itself: the same rule as the Windows tree path (live/windows.py):
// a card is a link to /watch or /shorts/ whose name has 3+ words; channels and menu items have other addresses.
// Kept free of browser APIs so tests run it in Node.
"use strict";

const CARD_SELECTORS = [
  "ytd-rich-item-renderer", "ytd-video-renderer", "ytd-grid-video-renderer", "ytd-compact-video-renderer",
  "ytm-shorts-lockup-view-model", "ytm-shorts-lockup-view-model-v2", "yt-lockup-view-model",
];

function cardAddress(href) {
  try {
    const u = new URL(href, "https://www.youtube.com/");
    if (u.pathname === "/watch" && u.searchParams.get("v")) return "/watch?v=" + u.searchParams.get("v");
    const m = u.pathname.match(/^\/shorts\/([\w-]+)/);
    return m ? "/shorts/" + m[1] : null;
  } catch (e) {
    return null;
  }
}

function cleanTitle(text) {
  // aria-labels of video links end with the duration or views: "Title 12 minutes, 3 seconds" / "Title - play Short"
  // or, in the new lockups, the whole "Title by Channel 812,419 views 4 years ago 51 minutes": cut from " by "
  return (text || "").replace(/\s+/g, " ").replace(/\s*[-–]\s*play Short$/i, "")
    .replace(/ by .+? [\d.,]+[KMB]? views? .*\bago\b.*$/i, "").trim();
}

function words(text) {
  return text.split(" ").filter(Boolean).length;
}

// links: [{href, text, rect: {x, y, w, h}, card: {x, y, w, h} | null}]; viewport: {w, h}
// -> [{address, title, box}] in reading order, one per address, only cards mostly inside the viewport
function pickCards(links, viewport) {
  const seen = new Map();
  for (const l of links) {
    const address = cardAddress(l.href);
    const title = cleanTitle(l.text);
    if (!address || words(title) < 3) continue;
    const box = l.card || l.rect;
    if (!box || box.w <= 0 || box.h <= 0) continue;
    const visW = Math.min(box.x + box.w, viewport.w) - Math.max(box.x, 0);
    const visH = Math.min(box.y + box.h, viewport.h) - Math.max(box.y, 0);
    if (visW <= 0 || visH <= 0 || (visW * visH) / (box.w * box.h) < 0.6) continue;
    const prev = seen.get(address);
    if (!prev || title.length > prev.title.length) seen.set(address, { address, title, box });
  }
  return [...seen.values()].sort((a, b) => a.box.y - b.box.y || a.box.x - b.box.x);
}


// The panel of the overlay (design "08 — UX 3", Related fragment): the chapter as the title, the matched
// fragment of the user's own material as the body, and where it is.
function panelText(section, max = 180) {
  const text = (section.chunk_text || "").replace(/\s+/g, " ").trim();
  let body = text;
  if (text.length > max) {
    const cut = text.slice(0, max);
    body = cut.slice(0, cut.lastIndexOf(" ") > 0 ? cut.lastIndexOf(" ") : max).replace(/[\s,;:.–-]+$/, "") + "…";
  }
  const crumbs = [section.material, section.title];
  if (section.page) crumbs.push("p. " + section.page);
  return { title: section.title, body, crumbs };
}

// The body of the panel: the model's comment when it came (M8), else the section's quote as before
function panelBody(quote, reply) {
  if (reply && reply.source === "model" && reply.text) return { text: reply.text, isComment: true };
  return { text: quote ? `“${quote}”` : "", isComment: false };
}

// Keys that scroll the page: held while the overlay is up, so the highlighted card stays under its frame
const SCROLL_KEYS = new Set([" ", "PageDown", "PageUp", "ArrowDown", "ArrowUp", "Home", "End"]);
function isScrollKey(e) { return SCROLL_KEYS.has(e.key); }

if (typeof module !== "undefined") module.exports = { cardAddress, cleanTitle, pickCards, panelText, panelBody, isScrollKey, CARD_SELECTORS };
