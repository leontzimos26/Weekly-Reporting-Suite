// Before the build: copy the latest uploaded data files (and the season / week picked on the
// Data refresh page) out of the private "refresh-data" Blobs store into .refresh-data/.
// The data never touches the repository.
import { getStore, getDeployStore } from "@netlify/blobs";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";

const NAMES = {
  location: "LOCATION INFO.xlsx", style: "STYLE INFO.xlsx", mfp: "MFP Upload.xlsx", aged: "Aged Health.xlsx",
  asr: "ASR OOS.xlsx", oos_loc: "MYER OOS LOCATION.xlsx", promo: "Promo.xlsx", cs: "Customer Spend Report.xlsx", class_index: "Class Group Index.xlsx", store_index: "Store Index.xlsx",
  mfp_index: "Index MFP.xlsx",
};

// The page that's live now, read through the Netlify API (the public URL sits behind team login).
const publishedPage = async (constants) => {
  if (!constants.NETLIFY_API_TOKEN || !constants.SITE_ID) return null;
  const api = `https://${constants.NETLIFY_API_HOST || "api.netlify.com"}/api/v1/sites/${constants.SITE_ID}`;
  try {
    const r = await fetch(`${api}/files/index.html`, { headers: { Authorization: `Bearer ${constants.NETLIFY_API_TOKEN}`, Accept: "application/vnd.bitballoon.v1.raw" } });
    if (!r.ok) { console.log(`refresh-data: couldn't read the published page (${r.status})`); return null; }
    const html = Buffer.from(await r.arrayBuffer());
    return html.includes('const ENC = {"salt"') ? html : null;
  } catch (e) { console.log(`refresh-data: couldn't read the published page (${e.message})`); return null; }
};

// Index files are optional on the Data refresh page: one that was never uploaded there (or was deleted) comes from
// the copy the live build used, which dashboard/netlify_build.py keeps in the live deploy's "refresh-out" store.
const INDEXES = ["class_index", "store_index", "mfp_index"];
const liveIndexes = async (constants, dir, want) => {
  if (!want.length || !constants.NETLIFY_API_TOKEN || !constants.SITE_ID) return;
  try {
    const api = `https://${constants.NETLIFY_API_HOST || "api.netlify.com"}/api/v1/sites/${constants.SITE_ID}`;
    const r = await fetch(api, { headers: { Authorization: `Bearer ${constants.NETLIFY_API_TOKEN}` } });
    const deployID = r.ok ? (await r.json())?.published_deploy?.id : null;
    if (!deployID) return console.log("refresh-data: no live deploy to take index files from");
    const out = getDeployStore({ name: "refresh-out", deployID });
    for (const id of want) {
      const b = await out.get("idx_" + id, { type: "arrayBuffer" });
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
    // nothing uploaded yet: dashboard/netlify_build.py republishes the last published dashboard instead,
    // which onSuccess below keeps in the store (fetching the live page fails behind Netlify team login)
    let live = await store.get("live/index.html", { type: "arrayBuffer" });
    if (!live && process.env.CONTEXT === "production") live = await publishedPage(constants);
    if (live) {
      const dir = join(process.cwd(), ".refresh-data", "live");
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
  for (const [id, e] of Object.entries(m.files)) {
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
  await liveIndexes(constants, dir, INDEXES.filter(id => !m.files[id]));
  await writeFile(join(dir, "config.json"), JSON.stringify({ season: m.season || "", week: m.week || "", batch: m.batch || "", committed: m.committed || "" }));
  console.log(`refresh-data: building ${m.season} ${m.week}`);
};

// After a successful production build: keep a copy of the (encrypted) page, so a later build with no
// uploaded data can republish it.
export const onSuccess = async ({ constants }) => {
  if (process.env.CONTEXT !== "production") return;
  const dir = join(process.cwd(), constants.PUBLISH_DIR || "site");
  let html;
  try { html = await readFile(join(dir, "index.html")); } catch { return; }
  if (!html.includes('const ENC = {"salt"')) return;
  const store = getStore({ name: "refresh-data", consistency: "strong" });
  await store.set("live/index.html", html);
  try { await store.set("live/build.json", await readFile(join(dir, "build.json"), "utf8")); } catch {}
  // the style data the page loads on demand; an older self-contained page has none, so drop any stale copy
  try { await store.set("live/styles.bin", await readFile(join(dir, "styles.bin"))); } catch { await store.delete("live/styles.bin").catch(() => {}); }
  console.log("refresh-data: kept a copy of the published dashboard");
};
