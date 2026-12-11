// node --test extension/firefox
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const { cardAddress, cleanTitle, pickCards } = require("./cards.js");

const VP = { w: 1920, h: 1000 };
const box = (x, y, w = 300, h = 250) => ({ x, y, w, h });

test("watch and shorts links are cards, channels and menus are not", () => {
  assert.equal(cardAddress("/watch?v=abc123&t=5s"), "/watch?v=abc123");
  assert.equal(cardAddress("https://www.youtube.com/shorts/Xy_9-z"), "/shorts/Xy_9-z");
  assert.equal(cardAddress("/@somechannel"), null);
  assert.equal(cardAddress("/feed/subscriptions"), null);
});

test("one card per video, the longest title, in reading order", () => {
  const cards = pickCards([
    { href: "/watch?v=b", text: "How the Carnot cycle sets the limit", rect: box(400, 10), card: box(400, 0) },
    { href: "/watch?v=a", text: "", rect: box(0, 10), card: box(0, 0) },
    { href: "/watch?v=a", text: "Entropy explained in ten minutes 10 minutes", rect: box(0, 10), card: box(0, 0) },
    { href: "/watch?v=a", text: "Entropy explained", rect: box(0, 10), card: box(0, 0) },
  ], VP);
  assert.deepEqual(cards.map((c) => c.address), ["/watch?v=a", "/watch?v=b"]);
  assert.equal(cards[0].title, "Entropy explained in ten minutes 10 minutes");
});

test("the channel, views, age and duration of an aria-label do not reach the query", () => {
  assert.equal(cleanTitle("Carnot Efficiency Derivation by MIT OpenCourseWare 812,419 views 4 years ago 51 minutes, 18 seconds"),
               "Carnot Efficiency Derivation");
  assert.equal(cleanTitle("Entropy and heat by Physics Girl 1.2M views 2 days ago 9 minutes"), "Entropy and heat");
  assert.equal(cleanTitle("Meow! by CuteCats 3,400,000 views 2 days ago 14 seconds"), "Meow!");
  assert.equal(cleanTitle("Stand by me 1,000 views later"), "Stand by me 1,000 views later", "no 'ago': kept");
});

test("short names and cards mostly off screen are dropped", () => {
  const cards = pickCards([
    { href: "/watch?v=a", text: "Two words", rect: box(0, 0), card: box(0, 0) },
    { href: "/watch?v=b", text: "Below the fold mostly hidden card", rect: box(0, 900), card: box(0, 900) },
    { href: "/shorts/c", text: "A short that is fully visible - play Short", rect: box(0, 300), card: box(0, 300) },
  ], VP);
  assert.deepEqual(cards.map((c) => [c.address, c.title]), [["/shorts/c", "A short that is fully visible"]]);
});

const { panelText } = require("./cards.js");

test("the panel names the chapter, quotes the fragment and says where it is", () => {
  const long = "Ein sich zeitlich änderndes elektrisches Feld erzeugt ein Magnetfeld. ".repeat(6);
  const p = panelText({ title: "5 Zeitabhängige Felder", material: "FinalSkript", page: 60, chunk_text: long });
  assert.equal(p.title, "5 Zeitabhängige Felder");
  assert.deepEqual(p.crumbs, ["FinalSkript", "5 Zeitabhängige Felder", "p. 60"]);
  assert.ok(p.body.length <= 181 && p.body.endsWith("…"), p.body);
  assert.ok(!/\s…$/.test(p.body), "cut at a word, no space before the ellipsis");
});

test("a short fragment is quoted whole, a missing page is left out", () => {
  const p = panelText({ title: "Entropy", material: "Physics notes", page: null, chunk_text: "  Entropy\n never\tdecreases.  " });
  assert.equal(p.body, "Entropy never decreases.");
  assert.deepEqual(p.crumbs, ["Physics notes", "Entropy"]);
});

const { panelBody } = require("./cards.js");

test("the model's comment replaces the quote; without one the quote stays", () => {
  assert.deepStrictEqual(panelBody("Some text", { source: "model", text: "A note." }), { text: "A note.", isComment: true });
  assert.deepStrictEqual(panelBody("Some text", { source: "none", text: "", reason: "timeout" }), { text: "“Some text”", isComment: false });
  assert.deepStrictEqual(panelBody("Some text", { error: "down" }), { text: "“Some text”", isComment: false });
  assert.deepStrictEqual(panelBody("", undefined), { text: "", isComment: false });
});

const { isScrollKey } = require("./cards.js");

test("while the overlay is up the keys that scroll the page are held, Esc and Tab are not", () => {
  for (const key of [" ", "PageDown", "PageUp", "ArrowDown", "ArrowUp", "Home", "End"]) assert.ok(isScrollKey({ key }), key);
  for (const key of ["Escape", "Tab", "Enter", "a"]) assert.ok(!isScrollKey({ key }), key);
});
