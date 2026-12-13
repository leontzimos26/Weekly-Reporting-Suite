// Unit tests for netlify/functions/refresh.mts against a local Blobs server (no Netlify account needed).
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import http from "node:http";
import { BlobsServer } from "@netlify/blobs/server";
import { getDeployStore } from "@netlify/blobs";

const PW = "test-password", PORT = 18471, HOOK_PORT = 18472;
const KEY = createHash("sha256").update("weekly-dashboard-refresh:" + PW).digest("hex");
let server, hook, hookCalls = [], handler;

before(async () => {
  server = new BlobsServer({ directory: mkdtempSync(join(tmpdir(), "blobs-")), port: PORT, token: "tok" });
  await server.start();
  process.env.NETLIFY_BLOBS_CONTEXT = Buffer.from(JSON.stringify({ edgeURL: `http://localhost:${PORT}`, uncachedEdgeURL: `http://localhost:${PORT}`, siteID: "site", token: "tok", deployID: "deploy1", primaryRegion: "us-east-2" })).toString("base64");
  process.env.DASHBOARD_PASSWORD = PW;
  process.env.REFRESH_BUILD_HOOK = `http://localhost:${HOOK_PORT}/hook`;
  globalThis.Netlify = { env: { get: k => process.env[k] } };
  hook = http.createServer((q, r) => { hookCalls.push(q.url); r.end("ok"); }).listen(HOOK_PORT);
  handler = (await import("../netlify/functions/refresh.mts")).default;
});
after(async () => { await server.stop(); hook.close(); });

const call = async (path, { method = "GET", body, key = KEY, json } = {}) => {
  const headers = { "x-refresh-key": key };
  if (json) { headers["content-type"] = "application/json"; body = JSON.stringify(json); }
  const req = new Request("https://site.test/api/refresh/" + path, { method, headers, body });
  const waits = [];
  const res = await handler(req, { params: {}, waitUntil: p => waits.push(p) });
  await Promise.all(waits);
  return res;
};
const FILES = ["location", "style", "mfp", "aged", "asr", "promo", "cs", "class_index", "store_index", "mfp_index"];
const upload = async (id, bytes, v, chunk = 5) => {
  const parts = Math.ceil(bytes.length / chunk);
  for (let i = 0; i < parts; i++) assert.equal((await call(`upload?file=${id}&v=${v}&part=${i}`, { method: "PUT", body: bytes.subarray(i * chunk, (i + 1) * chunk) })).status, 200);
  return { v, parts, size: bytes.length, name: id + ".xlsx" };
};

test("rejects calls without the right key", async () => {
  assert.equal((await call("status", { key: "0".repeat(64) })).status, 401);
  assert.equal((await call("status", { key: "nope" })).status, 401);
});

test("rejects bad uploads", async () => {
  assert.equal((await call("upload?file=../etc&v=abcdefgh1&part=0", { method: "PUT", body: "x" })).status, 400);
  assert.equal((await call("upload?file=location&v=ABC&part=0", { method: "PUT", body: "x" })).status, 400);
});

test("commit needs every required file, then triggers one rebuild", async () => {
  const one = { location: await upload("location", Buffer.from("location-bytes-v1"), "aaaaaaaa1") };
  let r = await call("commit", { method: "POST", json: { season: "Summer", week: "Week 19", files: one } });
  assert.equal(r.status, 409);
  assert.match((await r.json()).error, /Still needed/);
  assert.equal(hookCalls.length, 0);

  const files = {};
  for (const id of FILES) files[id] = await upload(id, Buffer.from(`${id}-content-${id.length}`), "bbbbbbbb" + FILES.indexOf(id));
  r = await call("commit", { method: "POST", json: { season: "Summer", week: "Week 19", files } });
  assert.equal(r.status, 200);
  const j = await r.json();
  assert.ok(j.built && j.batch);
  assert.equal(hookCalls.length, 1);
  assert.match(hookCalls[0], /Summer%20Week%2019/);

  const s = await (await call("status")).json();
  assert.equal(s.week, "Week 19");
  assert.equal(s.current.location.size, files.location.size);
});

test("a commit with a missing chunk is refused", async () => {
  const f = await upload("promo", Buffer.from("0123456789"), "cccccccc1");
  f.parts = 3; // only 2 were sent
  const r = await call("commit", { method: "POST", json: { season: "Summer", week: "Week 20", files: { promo: f } } });
  assert.equal(r.status, 409);
});

test("index files download intact; weekly files don't", async () => {
  const r = await call("download?file=class_index");
  assert.equal(r.status, 200);
  assert.equal(Buffer.from(await r.arrayBuffer()).toString(), "class_index-content-11");
  assert.equal((await call("download?file=location")).status, 400);
});

test("rejects a bad week", async () => {
  assert.equal((await call("commit", { method: "POST", json: { season: "Summer", week: "19", files: {} } })).status, 400);
});

test("index files come from the live build unless a newer upload is waiting", async () => {
  // the build keeps the index files it used; Store Index and Index MFP were never uploaded after it
  const out = getDeployStore("refresh-out"), built = new Date(Date.now() + 60000).toISOString();
  await out.set("idx_store_index", "store-index-from-build");
  await out.set("idx_mfp_bridge", "bridge-from-build");
  await out.setJSON("idx_meta", { built, files: { store_index: 22, mfp_bridge: 17 } });
  const s = await (await call("status")).json();
  assert.equal(s.live.built, built);
  let r = await call("download?file=store_index");
  assert.equal(Buffer.from(await r.arrayBuffer()).toString(), "store-index-from-build");
  assert.match(r.headers.get("content-disposition"), /Store Index\.xlsx/);
  // an optional index file that was only ever in the build still downloads
  assert.equal(Buffer.from(await (await call("download?file=mfp_bridge")).arrayBuffer()).toString(), "bridge-from-build");
  // not in the build's list: falls back to the last upload
  assert.equal(Buffer.from(await (await call("download?file=class_index")).arrayBuffer()).toString(), "class_index-content-11");
  // an upload newer than the live build wins
  await out.setJSON("idx_meta", { built: "2000-01-01T00:00:00.000Z", files: { store_index: 22 } });
  assert.equal(Buffer.from(await (await call("download?file=store_index")).arrayBuffer()).toString(), "store_index-content-11");
});

test("a weekly report can be committed as several files; index files can't", async () => {
  const a = await upload("location", Buffer.from("location-part-one"), "dddddddd1"), b = await upload("location", Buffer.from("location-part-two!"), "dddddddd2");
  a.rows = 1234;
  let r = await call("commit", { method: "POST", json: { season: "Summer", week: "Week 21", files: { location: [a, b] } } });
  assert.equal(r.status, 200);
  const s = await (await call("status")).json(), e = s.current.location;
  assert.equal(e.v, "dddddddd1-location"); assert.equal(e.size, a.size + b.size); assert.equal(e.rows, 1234);
  assert.deepEqual(e.more.map(x => [x.v, x.size]), [["dddddddd2-location", b.size]]);
  // one file again: the extra part is gone
  r = await call("commit", { method: "POST", json: { season: "Summer", week: "Week 21", files: { location: await upload("location", Buffer.from("whole"), "dddddddd3") } } });
  assert.equal(r.status, 200);
  assert.equal((await (await call("status")).json()).current.location.more, undefined);
  // an index file in two parts is refused, and so is a part that didn't finish
  const c = await upload("class_index", Buffer.from("x1"), "eeeeeeee1"), d = await upload("class_index", Buffer.from("x2"), "eeeeeeee2");
  assert.equal((await call("commit", { method: "POST", json: { season: "Summer", week: "Week 21", files: { class_index: [c, d] } } })).status, 400);
  const p1 = await upload("promo", Buffer.from("0123456789"), "ffffffff1"), p2 = await upload("promo", Buffer.from("0123456789"), "ffffffff2"); p2.parts = 3;
  assert.equal((await call("commit", { method: "POST", json: { season: "Summer", week: "Week 21", files: { promo: [p1, p2] } } })).status, 409);
});
