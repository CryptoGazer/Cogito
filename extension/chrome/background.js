// Talks to the local Cogito server (most serve) for the page, opens the reader and closes the feed tab on "Go".
// Chrome service worker: the answer goes through sendResponse, and return true keeps the channel open
"use strict";

const SERVER = "http://127.0.0.1:8765";

async function probe(cards) {
  const r = await fetch(SERVER + "/api/probe/cards", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ titles: cards.map(card => card.title) }),
  });
  if (!r.ok) throw new Error("probe " + r.status);
  return r.json();
}

// The comment beside the hook (M8): asked after the overlay shows; the server answers within the role's timeout
async function comment(msg) {
  const r = await fetch(SERVER + "/api/comment", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: msg.text, section_id: msg.section_id, chunk_id: msg.chunk_id }),
  });
  if (!r.ok) throw new Error("comment " + r.status);
  return r.json();
}

async function handle(msg, sender) {
  if (msg.type === "probe") {
    return probe(msg.cards);
  }
  if (msg.type === "comment") {
    return comment(msg);
  }
  if (msg.type === "go") {
    const hub = await fetch(SERVER + "/", { method: "HEAD", cache: "no-store" });
    if (!hub.ok) throw new Error("Reader unavailable (" + hub.status + ")");
    await chrome.tabs.create({ url: SERVER + "/" + msg.hash });
    if (sender.tab) await chrome.tabs.remove(sender.tab.id);
    return { ok: true };
  }
  return { error: "unknown message " + msg.type };
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  handle(msg, sender).then(sendResponse, (e) => sendResponse({ error: String(e) }));
  return true;
});
