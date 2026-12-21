// Before the build: copy the latest uploaded data files (and the season / week picked on the
// Data refresh page) out of the private "refresh-data" Blobs store into .refresh-data/.
// The data never touches the repository.
import { getStore, getDeployStore } from "@netlify/blobs";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { createHash } from "node:crypto";

const NAMES = {
  location: "LOCATION INFO.xlsx", style: "STYLE INFO.xlsx", mfp: "MFP Upload.xlsx", aged: "Aged Health.xlsx",
  asr: "ASR Sku list detail.xlsx", oos_loc: "MYER OOS LOCATION.xlsx", promo: "Promo.xlsx", cs: "Customer Spend Report.xlsx", class_index: "Class Group Index.xlsx", store_index: "Store Index.xlsx",
  mfp_index: "Index MFP.xlsx",
};

// A file of the deploy that's live now, read through the Netlify API (the public URL of other deploys sits behind
// team login). The live page must be an encrypted dashboard; other files come back as they are.
const publishedFile = async (constants, name) => {
  if (!constants.NETLIFY_API_TOKEN || !constants.SITE_ID) return null;
  const api = `https://${constants.NETLIFY_API_HOST || "api.netlify.com"}/api/v1/sites/${constants.SITE_ID}`;
  try {
    const r = await fetch(`${api}/files/${name}`, { headers: { Authorization: `Bearer ${constants.NETLIFY_API_TOKEN}`, Accept: "application/vnd.bitballoon.v1.raw" } });
    if (!r.ok) { if (name === "index.html") console.log(`refresh-data: couldn't read the published page (${r.status})`); return null; }
    const b = Buffer.from(await r.arrayBuffer());
    return name !== "index.html" || b.includes('const ENC = {"salt"') ? b : null;
  } catch (e) { console.log(`refresh-data: couldn't read the published ${name} (${e.message})`); return null; }
};

// Index files are optional on the Data refresh page: one that was never uploaded there (or was deleted) comes from
// the copy the live build used, which dashboard/netlify_build.py keeps in the live deploy's blobs
// (the unnamed deploy store, keys "refresh-out/<name>": where Netlify uploads .netlify/blobs/deploy/refresh-out/).
const INDEXES = ["class_index", "store_index", "mfp_index"];
const liveIndexes = async (constants, dir, want) => {
  if (!want.length || !constants.NETLIFY_API_TOKEN || !constants.SITE_ID) return;
  try {
    const api = `https://${constants.NETLIFY_API_HOST || "api.netlify.com"}/api/v1/sites/${constants.SITE_ID}`;
    const r = await fetch(api, { headers: { Authorization: `Bearer ${constants.NETLIFY_API_TOKEN}` } });
    const deployID = r.ok ? (await r.json())?.published_deploy?.id : null;
    if (!deployID) return console.log("refresh-data: no live deploy to take index files from");
    const out = getDeployStore({ deployID, region: "us-east-2" });
    for (const id of want) {
      const b = await out.get("refresh-out/idx_" + id, { type: "arrayBuffer" });
      if (!b) { console.log(`refresh-data: ${NAMES[id]}: not uploaded and not in the live build; building without it`); continue; }
      await writeFile(join(dir, NAMES[id]), Buffer.from(b));
      console.log(`refresh-data: ${NAMES[id]}: not uploaded; using the copy the live build used`);
    }
  } catch (e) { console.log(`refresh-data: couldn't read the live build's index files (${e.message})`); }
};

export const onPreBuild = async ({ utils, constants }) => {
  const store = getStore({ name: "refresh-data", consistency: "strong" });
  const m = await store.get("manifest.json", { type: "json" });
  if (!m || !m.files || !m.files.location) {
    // nothing uploaded yet: dashboard/netlify_build.py republishes the live dashboard instead. Its files come from the
    // published deploy (through the API); the copy older builds kept in the store is the fallback. Builds can't
    // write to the site-wide store any more, so that copy is no longer updated.
    const dir = join(process.cwd(), ".refresh-data", "live");
    let live = process.env.CONTEXT === "production" ? await publishedFile(constants, "index.html") : null;
    if (live) {
      await mkdir(dir, { recursive: true });
      await writeFile(join(dir, "index.html"), live);
      await writeFile(join(dir, "build.json"), (await publishedFile(constants, "build.json")) || "{}");
      const styles = await publishedFile(constants, "styles.bin");
      if (styles) await writeFile(join(dir, "styles.bin"), styles);
    } else if ((live = await store.get("live/index.html", { type: "arrayBuffer" }))) {
      await mkdir(dir, { recursive: true });
      await writeFile(join(dir, "index.html"), Buffer.from(live));
      await writeFile(join(dir, "build.json"), (await store.get("live/build.json")) || "{}");
      const styles = await store.get("live/styles.bin", { type: "arrayBuffer" });
      if (styles) await writeFile(join(dir, "styles.bin"), Buffer.from(styles));
    }
    const saved = m && m.files ? Object.keys(m.files).filter(id => NAMES[id]) : [];
    if (!live && saved.length)  // other files are saved, so the Location upload was deleted, not never made
      return utils.build.failBuild(`${NAMES.location} isn't in the saved uploads (deleted on the Data refresh page?), so there's nothing to build from. Upload it on the Data refresh page and rebuild. The live dashboard is unchanged.`);
    console.log(`refresh-data: ${saved.length ? `${NAMES.location} isn't uploaded` : "no uploaded data yet"}; ${live ? "the build will keep the last published dashboard" : "no published copy stored yet"}`);
    return;
  }
  const dir = join(process.cwd(), ".refresh-data");
  await mkdir(dir, { recursive: true });
  // The data to build: the latest upload, unless it already failed to build and this isn't a rebuild from the Data
  // refresh page (a build hook) but a code deploy. Then the last data that built fine, so a bad upload doesn't
  // block code changes. A new upload gets a new batch and is tried again.
  const st = (await store.get("build-status.json", { type: "json" })) || {};
  let use = { files: m.files, season: m.season, week: m.week, batch: m.batch };
  if (!process.env.INCOMING_HOOK_URL && st.failed && st.failed.batch === m.batch && m.good && m.good.batch !== m.batch) {
    use = m.good;
    console.log(`refresh-data: the latest upload (${m.season} ${m.week}) failed to build; this code deploy builds from the last good data (${m.good.season} ${m.good.week})`);
  }
  // written first, so a build that fails from here on is recorded against this upload (onError)
  // uploads: the chunk folders of each report's files, which the build stamps on the joined tables it keeps for download
  const uploads = Object.fromEntries(Object.entries(use.files).map(([id, e]) => [id, [e, ...(e.more || [])].map(f => f.v)]));
  await writeFile(join(dir, "config.json"), JSON.stringify({ season: use.season || "", week: use.week || "", batch: use.batch || "", committed: m.committed || "", uploads }));
  for (const [id, e] of Object.entries(use.files)) {
    if (!NAMES[id]) continue;
    // a report uploaded in several files: the first as NAMES[id], the others as "<name> (2).xlsx", "(3)"...;
    // dashboard/netlify_build.py passes them all to the build, which joins them
    const all = [e, ...(e.more || [])];
    for (const [k, f] of all.entries()) {
      const name = k ? NAMES[id].replace(/\.xlsx$/, ` (${k + 1}).xlsx`) : NAMES[id];
      const bufs = [];
      for (let i = 0; i < f.parts; i++) {
        const b = await store.get(`v/${f.v}/${i}`, { type: "arrayBuffer" });
        if (!b) return utils.build.failBuild(`${name} is incomplete in storage (part ${i} missing). Upload it again.`);
        bufs.push(Buffer.from(b));
      }
      await writeFile(join(dir, name), Buffer.concat(bufs));
    }
    console.log(`refresh-data: ${NAMES[id]}${all.length > 1 ? ` in ${all.length} files` : ""} (${(e.size / 1e6).toFixed(1)} MB, uploaded ${e.uploaded})`);
  }
  await liveIndexes(constants, dir, INDEXES.filter(id => !use.files[id]));
  console.log(`refresh-data: building ${use.season} ${use.week}`);
};

// the batch this build used (written by onPreBuild), or null for a build with no uploaded data
const builtBatch = async () => {
  try { return JSON.parse(await readFile(join(process.cwd(), ".refresh-data", "config.json"), "utf8")).batch || null; } catch { return null; }
};

// Builds can only write to deploy-specific Blobs stores (a failed deploy mustn't overwrite site data), so the plugin
// doesn't write the site-wide "refresh-data" store. It reports the build's outcome two ways:
//  - to the refresh function on the live site (POST /api/refresh/record), which writes build-status.json and, after a
//    success, moves the manifest's "good" data forward and deletes the files it replaced;
//  - in this deploy's own "refresh-out" store (outcome.json), from which the function catches up on a success it
//    missed once this deploy is live.
const refreshKey = () => {
  const pw = process.env.DASHBOARD_PASSWORD;
  return pw ? createHash("sha256").update("weekly-dashboard-refresh:" + pw).digest("hex") : null;
};
const report = async (outcome) => {
  try {
    await getDeployStore("refresh-out").setJSON("outcome.json", outcome);
  } catch (e) { console.log(`refresh-data: couldn't keep the build outcome with the deploy (${e.message})`); }
  const site = process.env.URL, key = refreshKey();
  if (!site || !key) { console.log("refresh-data: no site URL or dashboard password, so the build outcome wasn't sent to the Data refresh page"); return false; }
  try {
    const r = await fetch(new URL("/api/refresh/record", site), { method: "POST", headers: { "x-refresh-key": key, "content-type": "application/json" }, body: JSON.stringify(outcome) });
    if (r.ok) return true;
    console.log(`refresh-data: the refresh service didn't take the build outcome (${r.status})`);
  } catch (e) { console.log(`refresh-data: couldn't reach the refresh service (${e.message})`); }
  return false;
};

// A failed production build: record which upload failed and why (the Python build writes its reason to
// .refresh-data/failure.txt), so the Data refresh page stops waiting and says so, and code deploys fall back.
export const onError = async ({ error }) => {
  if (process.env.CONTEXT !== "production") return;
  try {
    const batch = await builtBatch();
    if (!batch) return;
    let message = "";
    try { message = (await readFile(join(process.cwd(), ".refresh-data", "failure.txt"), "utf8")).trim(); } catch {}
    message = (message || (error && error.message) || "The build failed; see the Netlify deploy log.").slice(0, 1500);
    if (await report({ failed: { batch, message, at: new Date().toISOString() } })) console.log(`refresh-data: recorded the failed build of upload ${batch}`);
  } catch (e) { console.log(`refresh-data: couldn't record the failed build (${e.message})`); }
};

// A successful production build: record the upload it used as live (the last good data).
export const onSuccess = async () => {
  if (process.env.CONTEXT !== "production") return;
  try {
    const batch = await builtBatch();
    if (!batch) return;
    if (await report({ live: { batch, at: new Date().toISOString() } })) console.log(`refresh-data: recorded upload ${batch} as live`);
  } catch (e) { console.log(`refresh-data: couldn't record the build (${e.message})`); }
};
