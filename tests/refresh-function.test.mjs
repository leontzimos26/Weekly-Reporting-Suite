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
  process.env.REFRESH_BUILD_HOOK = `http://localhost:${HOOK_PORT}/hook?trigger_branch=legacy-branch&other=kept`;
  globalThis.Netlify = { env: { get: k => process.env[k] } };
  hook = http.createServer((q, r) => { hookCalls.push(q.url); r.end("ok"); }).listen(HOOK_PORT);
  handler = (await import("../netlify/functions/refresh.mts")).default;
});
after(async () => { await server.stop(); hook.close(); });

const call = async (path, { method = "GET", body, key = KEY, json, deployContext = "production" } = {}) => {
  const headers = { "x-refresh-key": key };
  if (json) { headers["content-type"] = "application/json"; body = JSON.stringify(json); }
  const req = new Request("https://site.test/api/refresh/" + path, { method, headers, body });
  const waits = [];
  const res = await handler(req, { params: {}, deploy: { context: deployContext }, waitUntil: p => waits.push(p) });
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

test("commit needs every required file, then triggers one rebuild on main in production", async () => {
  const one = { location: await upload("location", Buffer.from("location-bytes-v1"), "aaaaaaaa1") };
  let r = await call("commit", { method: "POST", json: { season: "Summer", week: "Week 19", files: one } });
  assert.equal(r.status, 409);
  const err = (await r.json()).error;
  assert.match(err, /Still needed/);
  assert.doesNotMatch(err, /Index/, "index files are optional: the rebuild uses the last upload, else the live build's copy");
  assert.equal(hookCalls.length, 0);

  const files = {};
  for (const id of FILES) files[id] = await upload(id, Buffer.from(`${id}-content-${id.length}`), "bbbbbbbb" + FILES.indexOf(id));
  r = await call("commit", { method: "POST", json: { season: "Summer", week: "Week 19", files } });
  assert.equal(r.status, 200);
  const j = await r.json();
  assert.ok(j.built && j.batch);
  assert.equal(hookCalls.length, 1);
  const params = new URLSearchParams(hookCalls[0].split("?")[1]);
  assert.deepEqual(params.getAll("trigger_branch"), ["main"]);
  assert.equal(params.get("trigger_title"), "Data refresh: Summer Week 19");
  assert.equal(params.get("other"), "kept");

  const s = await (await call("status")).json();
  assert.equal(s.week, "Week 19");
  assert.equal(s.current.location.size, files.location.size);
});

test("a deploy preview keeps the hook's configured branch", async () => {
  const count = hookCalls.length;
  const r = await call("commit", { method: "POST", deployContext: "deploy-preview", json: { season: "Summer", week: "Week 19" } });
  assert.equal(r.status, 200);
  assert.equal((await r.json()).built, true);
  assert.equal(hookCalls.length, count + 1);
  const params = new URLSearchParams(hookCalls[count].split("?")[1]);
  assert.deepEqual(params.getAll("trigger_branch"), ["legacy-branch"]);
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
  await out.set("idx_mfp_index", "mfp-index-from-build");
  await out.setJSON("idx_meta", { built, files: { store_index: 22, mfp_index: 20 } });
  const s = await (await call("status")).json();
  assert.equal(s.live.built, built);
  let r = await call("download?file=store_index");
  assert.equal(Buffer.from(await r.arrayBuffer()).toString(), "store-index-from-build");
  assert.match(r.headers.get("content-disposition"), /Store Index\.xlsx/);
  // Index MFP: the build's copy is newer than the upload, so it wins
  assert.equal(Buffer.from(await (await call("download?file=mfp_index")).arrayBuffer()).toString(), "mfp-index-from-build");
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

test("delete: one file of a split report, a whole upload, and chunks of unfinished uploads", async () => {
  const blobsOf = async v => (await (await import("@netlify/blobs")).getStore({ name: "refresh-data", consistency: "strong" }).list({ prefix: `v/${v}/` })).blobs.length;
  const a = await upload("location", Buffer.from("loc-one"), "gggggggg1"), b = await upload("location", Buffer.from("loc-two!!"), "gggggggg2"), c = await upload("location", Buffer.from("loc-3"), "gggggggg3");
  a.rows = 99;
  assert.equal((await call("commit", { method: "POST", json: { season: "Summer", week: "Week 22", files: { location: [a, b, c] } } })).status, 200);
  // the middle file goes; the others stay in order with the right total size
  let r = await call("delete", { method: "POST", json: { file: "location", part: 1 } });
  assert.equal(r.status, 200); let j = await r.json();
  assert.deepEqual(j.removed, ["location.xlsx"]); assert.equal(j.left, 2);
  let e = (await (await call("status")).json()).current.location;
  assert.equal(e.v, "gggggggg1-location"); assert.equal(e.size, a.size + c.size); assert.equal(e.rows, 99);
  assert.deepEqual(e.more.map(x => x.v), ["gggggggg3-location"]);
  assert.equal(await blobsOf("gggggggg2-location"), 0); assert.ok(await blobsOf("gggggggg1-location") > 0);
  // the first file goes: the next one heads the entry (no row count: it came from the first file)
  j = await (await call("delete", { method: "POST", json: { file: "location", part: 0 } })).json();
  e = (await (await call("status")).json()).current.location;
  assert.equal(e.v, "gggggggg3-location"); assert.equal(e.size, c.size); assert.equal(e.rows, undefined); assert.equal(e.more, undefined);
  // the last file: the whole upload goes, and a rebuild then asks for it
  j = await (await call("delete", { method: "POST", json: { file: "location", part: 0 } })).json();
  assert.equal(j.left, 0); assert.equal(j.needed, true);
  assert.equal((await (await call("status")).json()).current.location, undefined);
  r = await call("commit", { method: "POST", json: { season: "Summer", week: "Week 22", files: {} } });
  assert.equal(r.status, 409); assert.match((await r.json()).error, /LOCATION INFO/);
  // an optional file can go without blocking the rebuild
  const o = await upload("oos_loc", Buffer.from("oos"), "hhhhhhhh1");
  assert.equal((await call("commit", { method: "POST", json: { season: "Summer", week: "Week 22", files: { oos_loc: o, location: await upload("location", Buffer.from("back"), "hhhhhhhh2") } } })).status, 200);
  j = await (await call("delete", { method: "POST", json: { file: "oos_loc" } })).json();
  assert.equal(j.needed, false);
  assert.equal((await call("commit", { method: "POST", json: { season: "Summer", week: "Week 22", files: {} } })).status, 200);
  // bad asks
  assert.equal((await call("delete", { method: "POST", json: { file: "oos_loc" } })).status, 404);
  assert.equal((await call("delete", { method: "POST", json: { file: "../x" } })).status, 400);
  assert.equal((await call("delete", { method: "POST", json: { file: "location", part: 5 } })).status, 400);
  assert.equal((await call("delete", { method: "POST", json: { file: "location" }, key: "0".repeat(64) })).status, 401);
  // an upload that stopped part-way: counted in status, removed by cleanup; committed files stay
  await upload("style", Buffer.from("half-an-upload"), "iiiiiiii1");
  const s = await (await call("status")).json();
  assert.ok(s.loose >= 1);
  j = await (await call("cleanup", { method: "POST" })).json();
  assert.ok(j.removed >= 1); assert.equal(await blobsOf("iiiiiiii1-style"), 0);
  assert.equal((await (await call("status")).json()).loose, 0);
  assert.ok(await blobsOf("hhhhhhhh2-location") > 0);
});
