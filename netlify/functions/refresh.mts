// Data refresh API for the dashboard's "Data refresh" page.
//
// Files are uploaded in chunks (function payloads are capped at ~4.5 MB of binary) into the private
// site-wide Blobs store "refresh-data" under v/<upload id>/<file id>/<part>. Nothing is live until
// commit: it points manifest.json at the new versions, saves the season and week, and calls the
// build hook. The build (netlify/plugins/refresh-data) assembles the files and reruns the Python build.
//
// Rollback: a commit doesn't delete the files it replaces. The manifest keeps "good", the files of the last build
// that went live; the refresh-data plugin moves "good" forward and deletes the files it no longer needs only after a
// build succeeds. A failed build is recorded in build-status.json, which "build" serves so the Data refresh page can
// say so, and code deploys build from "good" until a new upload replaces the failed one.
//
// Builds can't write to this site-wide store, so the plugin sends each production build's outcome to "record", which
// does the writing. A successful build also keeps its outcome in its own deploy store, so once it's live, "status"
// and "build" catch up on a success that "record" missed.
//
// delete removes a saved upload (a whole file, or one file of a report uploaded in several) from the manifest and
// storage; nothing changes on the live dashboard until the next rebuild, and a rebuild needs every required file.
// The index files are optional: a rebuild without a new one uses the last upload (else the copy the live build used).
// cleanup removes chunks no manifest entry points at (uploads that stopped part-way).
//
// download serves the index files whole, and each weekly report's latest table in parts (function responses are capped):
// the upload itself when the report is one file, else the table the live build joined its files into.
//
// Every call needs x-refresh-key = sha256("weekly-dashboard-refresh:" + dashboard password), checked
// against the DASHBOARD_PASSWORD environment variable. The page derives it from the password typed at
// the gate, so the password itself is never sent.
import { getStore, getDeployStore } from "@netlify/blobs";
import type { Config, Context } from "@netlify/functions";
import { createHash, timingSafeEqual } from "node:crypto";

// id -> expected file name and whether it changes weekly. Keep in step with FILES in the plugin and template.
const FILES: Record<string, { name: string; weekly: boolean; optional?: boolean }> = {
  location: { name: "LOCATION INFO.xlsx", weekly: true },
  style: { name: "STYLE INFO.xlsx", weekly: true },
  mfp: { name: "MFP Upload.xlsx", weekly: true },
  aged: { name: "Aged Health.xlsx", weekly: true },
  asr: { name: "ASR Sku list detail.xlsx", weekly: true },
  oos_loc: { name: "MYER OOS LOCATION.xlsx", weekly: true, optional: true },
  promo: { name: "Promo.xlsx", weekly: true },
  cs: { name: "Customer Spend Report.xlsx", weekly: true },
  class_index: { name: "Class Group Index.xlsx", weekly: false, optional: true },
  store_index: { name: "Store Index.xlsx", weekly: false, optional: true },
  mfp_index: { name: "Index MFP.xlsx", weekly: false, optional: true },
};
// files the build writes for checking (deploy-scoped store, so they always match the live deploy)
const OUTPUTS: Record<string, string> = { mfp_bridge_out: "MFP class group bridge.xlsx", aged_bridge_out: "Aged health class group bridge.xlsx" };
const MAX_PART = 4 * 1024 * 1024;
const store = () => getStore({ name: "refresh-data", consistency: "strong" });
// what the Python build left in .netlify/blobs/deploy/refresh-out/. Netlify uploads that folder to the deploy's unnamed
// store in us-east-2, with the whole relative path as the key ("refresh-out/idx_meta"): not to a store named refresh-out
const built = () => getDeployStore({ region: "us-east-2" });
const json = (o: unknown, status = 200) => Response.json(o, { status, headers: { "cache-control": "no-store" } });
const sha = (s: string) => createHash("sha256").update(s).digest();

function authorised(req: Request): boolean {
  const pw = Netlify.env.get("DASHBOARD_PASSWORD");
  const got = req.headers.get("x-refresh-key") || "";
  if (!pw || !/^[0-9a-f]{64}$/.test(got)) return false;
  return timingSafeEqual(Buffer.from(got, "hex"), sha("weekly-dashboard-refresh:" + pw));
}

// more: the other files of a weekly report uploaded in several parts (in order; the build joins them)
type Part = { v: string; parts: number; size: number; name: string };
type Entry = Part & { uploaded: string; rows?: number; more?: Part[] };
type Good = { files: Record<string, Entry>; season?: string; week?: string; batch?: string };
type Manifest = { files: Record<string, Entry>; season?: string; week?: string; batch?: string; committed?: string; good?: Good; stale?: string[] };
// every chunk folder an entry points at (the file and the other files of a report uploaded in several)
const versions = (files: Record<string, Entry> = {}) => Object.values(files).flatMap(e => [e, ...(e.more || [])].map(x => x.v));
// the last build's outcome, written by the refresh-data plugin: { failed?: { batch, message, at }, live?: { batch, at } }
type BuildStatus = { failed?: { batch: string; message: string; at: string }; live?: { batch: string; at: string } };
const buildStatus = async () => ((await store().get("build-status.json", { type: "json" })) as BuildStatus | null) || {};
type Outcome = { failed?: { batch: string; message: string; at: string }; live?: { batch: string; at: string } };
const BATCH = /^[a-z0-9]{4,20}$/;
// a production build's outcome, sent by the refresh-data plugin: write build-status.json, and after a success make the
// upload the build used the last good data and delete the files it replaced
async function record(o: Outcome): Promise<void> {
  const st = await buildStatus();
  if (o.failed) { await store().setJSON("build-status.json", { ...st, failed: o.failed }); return; }
  if (!o.live) return;
  await store().setJSON("build-status.json", { ...st, live: o.live });
  const m = await manifest();
  if (m.batch !== o.live.batch) return; // a fallback build, or a newer upload is waiting: nothing to move on
  const keep = new Set(versions(m.files)), stale = (m.stale || []).filter(v => !keep.has(v));
  m.good = { files: m.files, season: m.season, week: m.week, batch: m.batch };
  m.stale = [];
  await store().setJSON("manifest.json", m);
  for (const v of stale) await delPrefix(v);
}
// the live deploy's own outcome (kept by the plugin with the deploy): a success "record" didn't hear about is recorded now
async function catchUp(): Promise<void> {
  try {
    const o = (await getDeployStore("refresh-out").get("outcome.json", { type: "json" })) as Outcome | null;
    if (!o || !o.live || !BATCH.test(o.live.batch)) return;
    const st = await buildStatus();
    if (st.live && (st.live.batch === o.live.batch || st.live.at >= o.live.at)) return;
    await record({ live: o.live });
  } catch { /* no outcome kept with this deploy */ }
}
async function manifest(): Promise<Manifest> {
  return ((await store().get("manifest.json", { type: "json" })) as Manifest | null) || { files: {} };
}
// the index files the live build used (written by dashboard/netlify_build.py)
// tables: the weekly reports it joined from several files (v = the uploads each was made from; blobs tbl_<id>_<part>)
type Joined = { v: string[]; parts: number; size: number; rows: number; sheets: number; error?: string };
type Live = { built: string; files: Record<string, number>; tables?: Record<string, Joined> };
async function liveIndex(): Promise<Live | null> {
  try { return (await built().get("refresh-out/" + "idx_meta", { type: "json" })) as Live | null; } catch { return null; }
}
// a weekly report's latest data as one table: from = the number of files it was uploaded in; when no live build has
// joined those files there are no parts, but the files themselves (and error, why the build couldn't join them).
// v names the exact data, so the parts of one download match
type Table = { from: number; files?: Part[]; error?: string; v?: string; parts?: number; size?: number; rows?: number; sheets?: number };
function tableOf(id: string, m: Manifest, live: Live | null): Table | null {
  const e = m.files[id];
  if (!e || !FILES[id]?.weekly) return null;
  const vs = versions({ [id]: e }), v = vs.join(".");
  if (vs.length === 1) return { from: 1, v, parts: e.parts, size: e.size };
  const t = live?.tables?.[id];
  if (t && t.parts && t.v.join(".") === v) return { from: vs.length, v, parts: t.parts, size: t.size, rows: t.rows, sheets: t.sheets };
  const more = e.more || [], first = { v: e.v, parts: e.parts, name: e.name, size: e.size - more.reduce((a, x) => a + x.size, 0) };
  return { from: vs.length, files: [first, ...more], ...(t && t.error && t.v.join(".") === v ? { error: t.error } : {}) };
}
const delPrefix = async (v: string) => { const { blobs } = await store().list({ prefix: `v/${v}/` }); for (const x of blobs) await store().delete(x.key); };
// chunk folders (v/<key>/) no manifest entry points at: uploads that stopped part-way or were never committed
async function orphans(m: Manifest): Promise<string[]> {
  const used = new Set([...versions(m.files), ...versions(m.good?.files)]);
  const { blobs } = await store().list({ prefix: "v/" });
  const keys = new Set<string>();
  for (const b of blobs) { const k = b.key.split("/")[1]; if (k && !used.has(k)) keys.add(k); }
  return [...keys];
}
async function readFile(e: Entry): Promise<Uint8Array> {
  const bufs: Uint8Array[] = [];
  for (let i = 0; i < e.parts; i++) {
    const b = await store().get(`v/${e.v}/${i}`, { type: "arrayBuffer" });
    if (!b) throw new Error("missing part " + i);
    bufs.push(new Uint8Array(b));
  }
  const out = new Uint8Array(bufs.reduce((a, b) => a + b.length, 0));
  let o = 0; for (const b of bufs) { out.set(b, o); o += b.length; }
  return out;
}
const XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
const download = (data: Uint8Array | ArrayBuffer, name: string) => new Response(data, {
  headers: { "content-type": XLSX, "content-disposition": `attachment; filename="${name}"`, "cache-control": "no-store" } });

export default async (req: Request, context: Context) => {
  if (!authorised(req)) return json({ error: "Not authorised" }, 401);
  const url = new URL(req.url), action = context.params["0"] || url.pathname.split("/").pop();

  if (action === "status" && req.method === "GET") {
    await catchUp();
    const m = await manifest();
    const live = await liveIndex();
    const loose = (await orphans(m)).length;
    const tables = Object.fromEntries(Object.keys(FILES).map(id => [id, tableOf(id, m, live)]).filter(([, t]) => t));
    return json({ files: FILES, outputs: OUTPUTS, current: m.files, live, tables, loose, season: m.season, week: m.week, batch: m.batch, committed: m.committed,
      hook: !!Netlify.env.get("REFRESH_BUILD_HOOK"), build: await buildStatus(), good: m.good ? { season: m.good.season, week: m.good.week, batch: m.good.batch } : null });
  }

  // the last rebuild's outcome, polled by the Data refresh page while a rebuild runs
  if (action === "build" && req.method === "GET") { await catchUp(); return json(await buildStatus()); }

  // a production build's outcome, from the refresh-data plugin: { failed: { batch, message } } or { live: { batch } }
  if (action === "record" && req.method === "POST") {
    const b = await req.json().catch(() => null) as Outcome | null;
    const at = new Date().toISOString();
    if (b && b.failed && typeof b.failed.batch === "string" && BATCH.test(b.failed.batch))
      await record({ failed: { batch: b.failed.batch, message: String(b.failed.message || "The build failed; see the Netlify deploy log.").slice(0, 1500), at } });
    else if (b && b.live && typeof b.live.batch === "string" && BATCH.test(b.live.batch))
      await record({ live: { batch: b.live.batch, at } });
    else return json({ error: "Bad outcome" }, 400);
    return json({ ok: true });
  }

  if (action === "upload" && req.method === "PUT") {
    const id = url.searchParams.get("file") || "", v = url.searchParams.get("v") || "", part = Number(url.searchParams.get("part"));
    if (!FILES[id] || !/^[a-z0-9]{8,40}$/.test(v) || !Number.isInteger(part) || part < 0 || part > 999) return json({ error: "Bad upload" }, 400);
    const body = await req.arrayBuffer();
    if (!body.byteLength || body.byteLength > MAX_PART) return json({ error: "Chunk too large" }, 413);
    await store().set(`v/${v}-${id}/${part}`, body);
    return json({ ok: true, part });
  }

  if (action === "commit" && req.method === "POST") {
    type Up = { v: string; parts: number; size: number; name: string; rows?: number };
    const b = await req.json().catch(() => null) as { season?: string; week?: string; files?: Record<string, Up | Up[]> } | null;
    if (!b || typeof b.season !== "string" || typeof b.week !== "string" || !/^Week \d{1,2}$/.test(b.week) || !/^[A-Za-z]+( \d{2})?$/.test(b.season)) return json({ error: "Pick a season and week" }, 400);
    const m = await manifest(), now = new Date().toISOString();
    for (const [id, given] of Object.entries(b.files || {})) {
      // one file, or a weekly report in several files (up to 20 parts, in order)
      const ups = Array.isArray(given) ? given : [given];
      if (!FILES[id] || !ups.length || ups.length > 20 || (ups.length > 1 && !FILES[id].weekly)) return json({ error: "Bad file " + id }, 400);
      const done: Part[] = [];
      for (const f of ups) {
        if (!f || !/^[a-z0-9]{8,40}$/.test(f.v) || !Number.isInteger(f.parts) || f.parts < 1) return json({ error: "Bad file " + id }, 400);
        const key = `${f.v}-${id}`;
        const { blobs } = await store().list({ prefix: `v/${key}/` });
        if (blobs.length !== f.parts) return json({ error: `${f.name || FILES[id].name} didn't finish uploading (${blobs.length} of ${f.parts} parts)` }, 409);
        done.push({ v: key, parts: f.parts, size: Number(f.size) || 0, name: String(f.name || FILES[id].name).slice(0, 200) });
      }
      // the files this replaces stay in storage until a build with the new ones succeeds; the plugin then deletes them
      const was = m.files[id];
      if (was) for (const x of [was, ...(was.more || [])]) if (!done.some(d => d.v === x.v)) m.stale = [...new Set([...(m.stale || []), x.v])];
      const rows = ups[0].rows;
      m.files[id] = { ...done[0], size: done.reduce((a, d) => a + d.size, 0), uploaded: now,
        ...(done.length > 1 ? { more: done.slice(1) } : {}),
        ...(Number.isInteger(rows) && (rows as number) > 0 ? { rows } : {}) };
    }
    const missing = Object.entries(FILES).filter(([id, f]) => !f.optional && !m.files[id]).map(([, f]) => f.name);
    if (missing.length) return json({ error: "Still needed: " + missing.join(", ") }, 409);
    const batch = Date.now().toString(36);
    Object.assign(m, { season: b.season, week: b.week, batch, committed: now });
    await store().setJSON("manifest.json", m);
    const hook = Netlify.env.get("REFRESH_BUILD_HOOK");
    let built = false;
    if (hook) {
      const hookUrl = new URL(hook);
      if (context.deploy.context === "production") hookUrl.searchParams.set("trigger_branch", "main");
      hookUrl.searchParams.set("trigger_title", `Data refresh: ${b.season} ${b.week}`);
      const r = await fetch(hookUrl, { method: "POST" });
      built = r.ok;
    }
    return json({ ok: true, batch, built });
  }

  if (action === "delete" && req.method === "POST") {
    // { file, part? }: part = 0-based position among the report's files; without it the whole upload goes
    const b = await req.json().catch(() => null) as { file?: string; part?: number } | null;
    const id = b && typeof b.file === "string" ? b.file : "";
    if (!FILES[id]) return json({ error: "Bad file" }, 400);
    const m = await manifest(), e = m.files[id];
    if (!e) return json({ error: "Nothing uploaded for " + FILES[id].name }, 404);
    // the entry's own size is the report's total: its first file is what the others leave
    const more = e.more || [], all: Part[] = [{ v: e.v, parts: e.parts, name: e.name, size: e.size - more.reduce((a, x) => a + x.size, 0) }, ...more];
    let gone: Part[];
    if (b && b.part !== undefined && b.part !== null) {
      const k = Number(b.part);
      if (!Number.isInteger(k) || k < 0 || k >= all.length) return json({ error: "Bad part" }, 400);
      if (all.length === 1) gone = all; // the only file: the whole upload
      else {
        gone = [all[k]];
        const rest = all.filter((_, i) => i !== k);
        // the first remaining file heads the entry (the row count came from the first file's check, so it goes with it)
        const head: Entry = { v: rest[0].v, parts: rest[0].parts, name: rest[0].name, size: rest.reduce((a, x) => a + x.size, 0), uploaded: e.uploaded };
        if (k !== 0 && e.rows) head.rows = e.rows;
        if (rest.length > 1) head.more = rest.slice(1);
        m.files[id] = head;
      }
    } else gone = all;
    if (gone === all) delete m.files[id];
    // files the last good build used stay, so a failed rebuild can still fall back to them
    const keep = new Set(versions(m.good?.files));
    for (const x of gone) if (keep.has(x.v)) m.stale = [...new Set([...(m.stale || []), x.v])];
    await store().setJSON("manifest.json", m);
    context.waitUntil((async () => { for (const x of gone) if (!keep.has(x.v)) await delPrefix(x.v); })());
    const left = m.files[id];
    return json({ ok: true, removed: gone.map(x => x.name), left: left ? 1 + (left.more || []).length : 0, needed: !left && !FILES[id].optional });
  }

  if (action === "cleanup" && req.method === "POST") {
    const keys = await orphans(await manifest());
    for (const k of keys) await delPrefix(k);
    return json({ ok: true, removed: keys.length });
  }

  if (action === "download" && req.method === "GET") {
    const id = url.searchParams.get("file") || "";
    if (OUTPUTS[id]) {
      const b = await built().get("refresh-out/" + id, { type: "arrayBuffer" });
      return b ? download(b, OUTPUTS[id]) : json({ error: "Not built yet" }, 404);
    }
    const m = await manifest(), e = m.files[id];
    if (!FILES[id]) return json({ error: "Bad file" }, 400);
    if (FILES[id].weekly) {
      // one part (0-based) of the table that status described: v says which data the page is downloading
      const t = tableOf(id, m, await liveIndex()), part = Number(url.searchParams.get("part") ?? NaN);
      if (!t) return json({ error: "Not uploaded yet" }, 404);
      if (!Number.isInteger(part) || part < 0) return json({ error: "Bad part" }, 400);
      // the one table, or one of the uploaded files when they haven't been joined
      const v = url.searchParams.get("v"), src = [t, ...(t.files || [])].find(x => x.parts && x.v === v);
      if (!src) return json({ error: "The data changed since this page was opened. Reload and download again" }, 409);
      if (part >= src.parts!) return json({ error: "Bad part" }, 400);
      const b = t.from === 1 || src !== t ? await store().get(`v/${v}/${part}`, { type: "arrayBuffer" })
        : await built().get("refresh-out/" + `tbl_${id}_${part}`, { type: "arrayBuffer" });
      return b ? download(b, FILES[id].name) : json({ error: `Part ${part + 1} is missing from storage` }, 404);
    }
    // the latest version: an upload newer than the live build (a rebuild may still be running), else the
    // copy the live build used, else the last upload
    const live = await liveIndex();
    if (live && live.files[id] && !(e && e.uploaded > live.built)) {
      const b = await built().get("refresh-out/" + "idx_" + id, { type: "arrayBuffer" });
      if (b) return download(b, FILES[id].name);
    }
    if (!e) return json({ error: "Not uploaded yet" }, 404);
    return download(await readFile(e), FILES[id].name);
  }

  return json({ error: "Not found" }, 404);
};

export const config: Config = {
  path: "/api/refresh/*",
  rateLimit: { windowLimit: 240, windowSize: 60, aggregateBy: ["ip", "domain"] },
};
