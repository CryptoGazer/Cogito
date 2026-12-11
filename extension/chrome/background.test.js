"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

function worker(fetch, tabs = {}) {
  const chrome = { tabs, runtime: { onMessage: { addListener() {} } } };
  const ctx = vm.createContext({ chrome, fetch });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "background.js"), "utf8"), ctx);
  return ctx.handle;
}

test("the server selects the card in a single request", async () => {
  const requests = [];
  const handle = worker(async (url, opts) => {
    requests.push([url, JSON.parse(opts.body)]);
    return { ok: true, json: async () => ({ item: 1, section: { id: 8 } }) };
  });
  const cards = [{ title: "First title" }, { title: "Second title" }];
  const answer = await handle({ type: "probe", cards }, {});
  assert.equal(answer.item, 1);
  assert.deepEqual(requests, [["http://127.0.0.1:8765/api/probe/cards", { titles: cards.map(c => c.title) }]]);
});

test("a missing reader keeps the feed tab open", async () => {
  let closed = false;
  const handle = worker(async () => ({ ok: false, status: 404 }), {
    create: async () => ({}), remove: async () => { closed = true; },
  });
  await assert.rejects(handle({ type: "go", hash: "#reader/1/1/2" }, { tab: { id: 4 } }));
  assert.equal(closed, false);
});

test("the comment is asked after the overlay shows, and a dead server is an error, not a throw", async () => {
  const requests = [];
  const handle = worker(async (url, opts) => {
    requests.push([url, JSON.parse(opts.body)]);
    return { ok: true, json: async () => ({ text: "A note.", source: "model" }) };
  });
  const reply = await handle({ type: "comment", text: "A post", section_id: 5, chunk_id: 9 }, {});
  assert.equal(reply.text, "A note.");
  assert.deepEqual(requests, [["http://127.0.0.1:8765/api/comment", { text: "A post", section_id: 5, chunk_id: 9 }]]);
  const down = worker(async () => ({ ok: false, status: 502 }));
  await assert.rejects(down({ type: "comment", text: "A post", section_id: 5, chunk_id: 9 }, {}), /comment 502/);
});
