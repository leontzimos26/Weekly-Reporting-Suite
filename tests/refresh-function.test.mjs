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

// the build's files as Netlify stores them: it uploads .netlify/blobs/deploy/ to the deploy's unnamed store, keyed by
// the path inside it (getKeysToUpload in @netlify/build), so refresh-out/ is part of the key and not a store's name
const buildOutput = {
  set: (k, v) => getDeployStore({ region: "us-east-2" }).set("refresh-out/" + k, v),
  setJSON: (k, v) => getDeployStore({ region: "us-east-2" }).setJSON("refresh-out/" + k, v),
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

test("index files download intact; weekly files need a part", async () => {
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
  const out = buildOutput, built = new Date(Date.now() + 60000).toISOString();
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

test("the class group bridges the build wrote download", async () => {
  assert.equal((await call("download?file=mfp_bridge_out")).status, 404);
  await buildOutput.set("mfp_bridge_out", "bridge");
  const r = await call("download?file=mfp_bridge_out");
  assert.equal(r.status, 200);
  assert.equal(Buffer.from(await r.arrayBuffer()).toString(), "bridge");
});

test("a build takes an index file that was never uploaded from the live build's files", async () => {
  const P = await plugin(), store = getStore({ name: "refresh-data", consistency: "strong" }), m = await store.get("manifest.json", { type: "json" });
  const { store_index, ...files } = m.files;
  await store.setJSON("manifest.json", { ...m, files });
  await buildOutput.set("idx_store_index", "live-store-index");
  globalThis.fetch = async (u, i) => String(u).startsWith("https://api.netlify.com/") ? Response.json({ published_deploy: { id: "deploy1" } }) : realFetch(u, i);
  try {
    await inDir(async d => {
      await P.onPreBuild({ utils: { build: { failBuild: x => { throw new Error(x); } } }, constants: { SITE_ID: "site", NETLIFY_API_TOKEN: "tok" } });
      assert.equal(readFileSync(join(d, ".refresh-data", "Store Index.xlsx"), "utf8"), "live-store-index");
    });
  } finally { globalThis.fetch = realFetch; await store.setJSON("manifest.json", m); }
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

test("weekly tables download in parts: the upload itself, or the files the live build joined", async () => {
  const out = buildOutput, text = async r => Buffer.from(await r.arrayBuffer()).toString();
  const get = async (id, t) => { let s = ""; for (let i = 0; i < t.parts; i++) { const r = await call(`download?file=${id}&part=${i}&v=${encodeURIComponent(t.v)}`); assert.equal(r.status, 200); s += await text(r); } return s; };
  const commit = files => call("commit", { method: "POST", json: { season: "Summer", week: "Week 22", files } });
  const tables = async () => (await (await call("status")).json()).tables;
  // one file: the upload, byte for byte
  await commit({ location: await upload("location", Buffer.from("one-location-file"), "kkkkkkkk1") });
  let t = (await tables()).location;
  assert.deepEqual([t.from, t.parts, t.size], [1, 4, 17]);
  assert.equal(await get("location", t), "one-location-file");
  const old = t;
  // several files: not offered until a build has joined them, nor from a build that joined other files
  const a = await upload("location", Buffer.from("part-a"), "kkkkkkkk2"), b = await upload("location", Buffer.from("part-b"), "kkkkkkkk3");
  await commit({ location: [a, b] });
  t = (await tables()).location;
  assert.deepEqual([t.from, t.parts, t.files.map(f => [f.v, f.size])], [2, undefined, [["kkkkkkkk2-location", 6], ["kkkkkkkk3-location", 6]]]);
  assert.equal(await get("location", t.files[0]) + await get("location", t.files[1]), "part-apart-b", "until then, the files as uploaded");
  assert.equal((await call(`download?file=location&part=0&v=${old.v}`)).status, 409);
  const meta = v => out.setJSON("idx_meta", { built: "2000-01-01T00:00:00.000Z", files: {}, tables: { location: { v, parts: 2, size: 12, rows: 42, sheets: 1 } } });
  await out.set("tbl_location_0", "joined"); await out.set("tbl_location_1", "-table");
  await meta(["kkkkkkkk2-location", "zzzzzzzz1-location"]);
  assert.equal((await tables()).location.files.length, 2);
  // a build that couldn't join them says why
  await out.setJSON("idx_meta", { built: "2000-01-01T00:00:00.000Z", files: {}, tables: { location: { v: ["kkkkkkkk2-location", "kkkkkkkk3-location"], error: "no space" } } });
  t = (await tables()).location;
  assert.deepEqual([t.error, t.parts, t.files.length], ["no space", undefined, 2]);
  await meta(["kkkkkkkk2-location", "kkkkkkkk3-location"]);
  t = (await tables()).location;
  assert.deepEqual([t.from, t.parts, t.size, t.rows, t.sheets], [2, 2, 12, 42, 1]);
  assert.equal(await get("location", t), "joined-table");
  // bad asks: data that has since changed, a part out of range, no key
  assert.equal((await call(`download?file=location&part=0&v=${old.v}`)).status, 409);
  assert.equal((await call(`download?file=location&part=2&v=${t.v}`)).status, 400);
  assert.equal((await call(`download?file=location&part=0&v=${t.v}`, { key: "0".repeat(64) })).status, 401);
  assert.equal((await call("download?file=nope&part=0")).status, 400);
  assert.equal((await tables()).class_index, undefined, "index files keep their own download");
});

// ---- rollback: last good data kept until a build succeeds; failed builds recorded and reported ----
import { getStore } from "@netlify/blobs";
import { mkdirSync, writeFileSync, readFileSync, existsSync } from "node:fs";

const plugin = async () => import("../netlify/plugins/refresh-data/index.js");
const inDir = async (fn) => {
  const was = process.cwd(), d = mkdtempSync(join(tmpdir(), "build-"));
  process.chdir(d);
  try { return await fn(d); } finally { process.chdir(was); }
};
// the plugin sends build outcomes to the live site's refresh function: route its fetch to the handler
const realFetch = globalThis.fetch, sent = [];
const routeToFunction = () => {
  process.env.URL = "https://site.test";
  globalThis.fetch = async (url, init = {}) => {
    const u = new URL(String(url));
    if (u.origin !== "https://site.test") return realFetch(url, init);
    sent.push(u.pathname);
    const res = await call(u.pathname.replace("/api/refresh/", ""), { method: init.method, body: init.body, key: init.headers["x-refresh-key"] });
    return res;
  };
};
const chunks = async v => (await getStore({ name: "refresh-data", consistency: "strong" }).list({ prefix: `v/${v}/` })).blobs.length;

test("a commit keeps the files it replaces until a build with the new ones succeeds", async () => {
  const P = await plugin(), st = getStore({ name: "refresh-data", consistency: "strong" });
  process.env.CONTEXT = "production";
  routeToFunction();
  const files = {};
  for (const id of FILES) files[id] = await upload(id, Buffer.from(`${id}-week-22`), "gggggggg" + FILES.indexOf(id));
  let j = await (await call("commit", { method: "POST", json: { season: "Summer", week: "Week 22", files } })).json();
  const batch22 = j.batch;
  // week 22 builds and goes live: it becomes the last good data
  await inDir(async d => {
    await P.onPreBuild({ utils: { build: { failBuild: m => { throw new Error(m); } } }, constants: {} });
    assert.equal(readFileSync(join(d, ".refresh-data", "LOCATION INFO.xlsx"), "utf8"), "location-week-22");
    assert.deepEqual(JSON.parse(readFileSync(join(d, ".refresh-data", "config.json"), "utf8")).uploads.location, [files.location.v + "-location"]);
    mkdirSync(join(d, "site")); writeFileSync(join(d, "site", "index.html"), 'const ENC = {"salt":1}'); writeFileSync(join(d, "site", "build.json"), "{}");
    await P.onSuccess({ constants: { PUBLISH_DIR: "site" } });
  });
  let m = await st.get("manifest.json", { type: "json" });
  assert.equal(m.good.batch, batch22);

  // week 23: a new location file; week 22's stays in storage
  const loc23 = await upload("location", Buffer.from("location-week-23"), "hhhhhhhh1");
  j = await (await call("commit", { method: "POST", json: { season: "Summer", week: "Week 23", files: { location: loc23 } } })).json();
  const batch23 = j.batch;
  assert.equal(await chunks(files.location.v + "-location"), Math.ceil("location-week-22".length / 5));
  // the Data refresh page still sees week 22 as the last good data
  assert.ok((await (await call("status")).json()).good.batch === batch22);

  // week 23's build fails: recorded with the build's reason, served to the Data refresh page
  await inDir(async d => {
    await P.onPreBuild({ utils: { build: { failBuild: m => { throw new Error(m); } } }, constants: {} });
    writeFileSync(join(d, ".refresh-data", "failure.txt"), "The dashboard build stopped: LOCATION INFO: 3 rows with figures have a blank Location ID.");
    await P.onError({ error: new Error("Command failed") });
  });
  const b = await (await call("build")).json();
  assert.equal(b.failed.batch, batch23);
  assert.match(b.failed.message, /blank Location ID/);

  // a code deploy (no build hook) now builds from week 22's data; a rebuild from the page (build hook) retries week 23
  await inDir(async d => {
    await P.onPreBuild({ utils: { build: { failBuild: m => { throw new Error(m); } } }, constants: {} });
    assert.equal(readFileSync(join(d, ".refresh-data", "LOCATION INFO.xlsx"), "utf8"), "location-week-22");
    assert.equal(JSON.parse(readFileSync(join(d, ".refresh-data", "config.json"), "utf8")).week, "Week 22");
  });
  process.env.INCOMING_HOOK_URL = "https://api.netlify.com/build_hooks/x";
  await inDir(async d => {
    await P.onPreBuild({ utils: { build: { failBuild: m => { throw new Error(m); } } }, constants: {} });
    assert.equal(readFileSync(join(d, ".refresh-data", "LOCATION INFO.xlsx"), "utf8"), "location-week-23");
    // ... and this time it works: week 23 is the good data and week 22's location file is deleted
    mkdirSync(join(d, "site")); writeFileSync(join(d, "site", "index.html"), 'const ENC = {"salt":1}'); writeFileSync(join(d, "site", "build.json"), "{}");
    await P.onSuccess({ constants: { PUBLISH_DIR: "site" } });
  });
  delete process.env.INCOMING_HOOK_URL;
  m = await st.get("manifest.json", { type: "json" });
  assert.equal(m.good.batch, batch23);
  assert.deepEqual(m.stale, []);
  assert.equal(await chunks(files.location.v + "-location"), 0);
  assert.equal(await chunks(loc23.v + "-location"), Math.ceil("location-week-23".length / 5));
  assert.equal(await chunks(files.style.v + "-style"), Math.ceil("style-week-22".length / 5), "files that weren't replaced stay");
  assert.ok(sent.filter(x => x === "/api/refresh/record").length >= 3, "every outcome goes to the refresh function");
  globalThis.fetch = realFetch;
});

test("the plugin writes no site-wide blobs, and a success the function missed is caught up from the live deploy", async () => {
  const P = await plugin(), st = getStore({ name: "refresh-data", consistency: "strong" });
  process.env.CONTEXT = "production";
  const loc = await upload("location", Buffer.from("location-week-24"), "jjjjjjjj1");
  const { batch } = await (await call("commit", { method: "POST", json: { season: "Summer", week: "Week 24", files: { location: loc } } })).json();
  // the refresh service can't be reached (as on the first build with this change): the build still succeeds
  process.env.URL = "https://unreachable.invalid";
  const writes = [];
  const setJSON = st.constructor.prototype.setJSON, set = st.constructor.prototype.set;
  st.constructor.prototype.setJSON = function (k, v) { writes.push(k); return setJSON.call(this, k, v); };
  st.constructor.prototype.set = function (k, v, o) { writes.push(k); return set.call(this, k, v, o); };
  try {
    await inDir(async d => {
      await P.onPreBuild({ utils: { build: { failBuild: m => { throw new Error(m); } } }, constants: {} });
      mkdirSync(join(d, "site")); writeFileSync(join(d, "site", "index.html"), 'const ENC = {"salt":1}'); writeFileSync(join(d, "site", "build.json"), "{}");
      await P.onSuccess({ constants: { PUBLISH_DIR: "site" } });
    });
  } finally { st.constructor.prototype.setJSON = setJSON; st.constructor.prototype.set = set; }
  assert.ok(writes.includes("outcome.json")); assert.deepEqual(writes.filter(k => k !== "outcome.json"), [], "builds may only write to deploy stores");
  // the outcome was kept with the deploy (deploy1, which the function serves), so the next status check records it
  assert.equal((await getDeployStore("refresh-out").get("outcome.json", { type: "json" })).live.batch, batch);
  assert.notEqual((await st.get("manifest.json", { type: "json" })).good.batch, batch);
  assert.equal((await (await call("build")).json()).live.batch, batch);
  assert.equal((await st.get("manifest.json", { type: "json" })).good.batch, batch);
  // record checks what it's given
  assert.equal((await call("record", { method: "POST", json: { live: { batch: "../x" } } })).status, 400);
  assert.equal((await call("record", { method: "POST", json: { failed: { batch } }, key: "0".repeat(64) })).status, 401);
  delete process.env.URL;
});
