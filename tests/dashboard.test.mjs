// Browser tests for the built dashboard (synthetic data only, see tests/make_fixtures.py).
// Expects the builds from tests/run.sh: $OUT/plain.html (unencrypted) and $OUT/locked.html (password "test-password").
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { join } from "node:path";
import { execFileSync } from "node:child_process";
import { chromium } from "playwright";

const OUT = process.env.OUT || "tests/out";
const PASSWORD = "test-password";
let browser, page, errors, rawContext;

before(async () => {
  browser = await chromium.launch();
  // every page opens with all TPCs (skips the TPC picker); the TPC picker test uses rawContext
  rawContext = browser.newContext.bind(browser);
  browser.newContext = async o => { const c = await rawContext(o); await c.addInitScript(() => { window.WTD_TPC = "all"; }); return c; };
  browser.newPage = async o => (await browser.newContext(o)).newPage();
  page = await (await browser.newContext({ viewport: { width: 1400, height: 1000 }, acceptDownloads: true })).newPage();
  errors = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.goto(`file://${process.cwd()}/${OUT}/plain.html`);
  await page.waitForSelector("#email", { timeout: 60000 });
});
after(async () => { await browser?.close(); });

const tabs = async () => page.$$eval("#tabs a", as => as.map(a => ({ id: a.getAttribute("href").slice(1), label: a.textContent })));
// pages sit in menus and the export buttons in an Export menu: click them as a person would after opening it
const tab = (pg, id) => pg.$eval(`#tabs a[href="#${id}"]`, a => a.click());
const tap = (pg, sel) => pg.$eval(sel, el => el.click());
const mainText = () => page.$eval("#main", m => m.innerText);
// Export to Excel: a page with several tables opens a picker first; export what it offers (all ticked)
const xlsClick = async (p, all = false) => { await tap(p, "#xls"); if (await p.$("#xlsGo")) await p.click(all ? "#xlsGoAll" : "#xlsGo"); };
const mainTextOf = p => p.$eval("#main", m => m.innerText);
// Data refresh mocks: files already saved by an earlier refresh (every required file must be, or the rebuild is blocked)
const saved = (...ids) => Object.fromEntries(ids.map(id => [id, { name: id + ".xlsx", size: 10, uploaded: "2026-11-01T00:00:00Z" }]));
const isXlsx = buf => buf[0] === 0x50 && buf[1] === 0x4b && buf.includes(Buffer.from("xl/worksheets/sheet1.xml"));

test("every tab renders without errors or broken numbers", async () => {
  const list = await tabs();
  assert.ok(list.length >= 10, `expected the full set of tabs, got ${list.map(t => t.label)}`);
  assert.ok(!list.some(t => t.id === "refresh"), "Data refresh is only for the password-protected build");
  for (const t of list) {
    await tab(page, t.id);
    await page.waitForTimeout(400);
    const txt = await mainText();
    assert.ok(txt.trim().length > 50, `${t.label} is empty`);
    assert.doesNotMatch(txt, /\bNaN\b|undefined|Infinity/, `${t.label} shows a broken value`);
  }
  assert.deepEqual(errors, []);
});

test("table views and toggles", async () => {
  await tab(page, "merchandise");
  await tap(page, '[data-brands="1"]'); await page.waitForTimeout(300);
  assert.match(await mainText(), /Alpha|Bravo|Charlie|Delta|Echo|Golf/, "brands listed under class groups");
  // a class group with only one brand doesn't list it: every run of brand rows has at least two
  const runs = await page.$$eval("#main tbody tr", trs => { const out = []; let n = 0; for (const tr of trs) { if (tr.classList.contains("brand")) n++; else { if (n) out.push(n); n = 0; } } if (n) out.push(n); return out; });
  assert.ok(runs.length && runs.every(n => n > 1), runs.join(","));
  // brands sharing a first word in a class group are one row (Calvin Klein Jeans / Women under Calvin Klein)
  const brandRows = await page.$$eval("#main tbody tr.brand td.first", t => t.map(x => x.textContent.trim()));
  assert.ok(brandRows.includes("Calvin Klein"), "merged brand listed");
  assert.ok(!brandRows.some(b => /Calvin Klein (Jeans|Women)/.test(b)), "Calvin Klein Jeans / Women merged on Merchandise");
  assert.ok(brandRows.some(b => /^The /.test(b)), "brands sharing only 'The' stay apart");
  for (const id of ["product-type", "brand", "location", "ncv"]) {
    await tab(page, id); await page.waitForTimeout(300);
    assert.match(await mainText(), /% of stock/, `${id} has the stock to sales columns`);
  }
  await tab(page, "asr");
  for (const v of ["styles", "overview"]) { await page.click(`[data-asrv="${v}"]`); await page.waitForTimeout(300); }
  assert.match(await mainText(), /By supplier/i);
  assert.deepEqual(errors, []);
});

test("ASR cover scenario: extra units at style x store x quintile, by quintile and store, cost, store pick", async () => {
  await tab(page, "asr"); await page.waitForTimeout(300);
  await page.click('[data-asrv="scenario"]'); await page.waitForTimeout(500);
  assert.match(await mainText(), /Cover scenario/); assert.match(await mainText(), /Extra SOH @ cost/i);
  const setNum = async (id, v) => { await page.fill("#" + id, String(v)); await page.$eval("#" + id, e => e.dispatchEvent(new Event("change"))); await page.waitForTimeout(300); };
  // every quintile on, so the check below covers all rows
  for (const q of await page.$$eval("[data-scq]", bs => bs.filter(b => b.getAttribute("aria-pressed") !== "true").map(b => b.dataset.scq))) { await page.click(`[data-scq="${q}"]`); await page.waitForTimeout(200); }
  await setNum("scT", 28); await setNum("scAdd", 7);
  const col = async (label, first = "Quintile") => page.$$eval("#main table.asr", (ts, [label, first]) => { const t = ts.find(x => x.querySelector("th.first")?.textContent === first);
    const h = [...t.querySelectorAll("thead th")].map(x => x.textContent); return +t.querySelector("tr.total").cells[h.indexOf(label)].textContent.replace(/[^\d.-]/g, ""); }, [label, first]);
  const total = () => col("Extra units");
  assert.ok(await total() > 0, "fixtures give some extra units");
  // every row below the current target: each adds the full 7 days, so extra units = 7 x daily rate = forecast a week
  await setNum("scT", 3650);
  assert.ok(Math.abs(await total() - await col("Fcst / wk")) <= 1, "7 extra days below target = a week of forecast");
  // a 0 day target: extra units = the full top-up to the new target
  await setNum("scT", 0);
  assert.equal(await total(), await col("Top-up to new target"));
  // store and quintile tables agree
  assert.equal(await col("Extra units", "Store"), await total());
  await setNum("scT", 28);
  await setNum("scAdd", 0); assert.equal(await total(), 0, "no extra days, no extra units");
  await setNum("scAdd", 7);
  // one store picked: the store table has just that store
  await page.click("details.scpick summary"); await page.click("[data-scst]"); await page.waitForTimeout(300);
  const stores = await page.$$eval("table.asr", ts => { const t = ts.find(x => x.querySelector("th.first")?.textContent === "Store"); return t ? t.querySelectorAll("tbody tr:not(.total)").length : -1; });
  assert.equal(stores, 1);
  await page.click("[data-scclr]"); await page.waitForTimeout(300);
  assert.match(await page.$eval("details.scpick summary", e => e.textContent), /All stores/);
  await page.click('[data-asrv="overview"]'); await page.waitForTimeout(300);
  assert.deepEqual(errors, []);
});

test("Brand and Product type: online mix TY, LY and Var, on the rows underneath and the totals", async () => {
  const pct = x => x && /%/.test(x) ? parseFloat(x.replace(/[^\d.-]/g, "")) : null;
  for (const [id, under] of [["brand", "pt"], ["product-type", "brand"]]) {
    await tab(page, id); await page.waitForTimeout(300);
    await tap(page, '[data-ly="0"]'); await page.waitForTimeout(200); await tap(page, '[data-brands="1"]'); await page.waitForTimeout(300);
    const ids = await page.$$eval("#main thead tr.c th", t => t.map(x => x.dataset.sort));
    const at = cid => ids.indexOf(cid);
    assert.ok(at("onl_ly") > at("s_vp") && at("onl") === at("onl_ly") + 1 && at("onl_v") === at("onl") + 1, `${id}: ${ids.join(",")}`);
    assert.ok(!ids.includes("asp"), "ASP stays on the Merchandise page");
    const rows = await page.$$eval("#main tbody tr", trs => trs.map(tr => ({ cls: tr.className, c: [...tr.cells].map(td => td.textContent.trim()) })));
    const tot = pct(rows.find(r => r.cls.includes("total")).c[at("onl")]);
    const top = rows.filter(r => !r.cls.trim()).map(r => pct(r.c[at("onl")])).filter(v => v !== null);
    assert.ok(tot > 0 && tot < 100 && top.length, `${id} total online mix ${tot}`);
    assert.ok(tot >= Math.min(...top) && tot <= Math.max(...top), `${id}: total ${tot} within the rows`);
    const kids = rows.filter(r => r.cls.includes("brand")).map(r => pct(r.c[at("onl")]));
    assert.ok(kids.length && kids.some(v => v > 0), `${id}: online mix on the ${under} rows underneath`);
    assert.doesNotMatch(await mainText(), /\bNaN\b|undefined|Infinity/);
    // Hide LY drops the LY column (Var stays, as on the other measures)
    await tap(page, '[data-ly="1"]'); await page.waitForTimeout(300);
    const h = await page.$$eval("#main thead tr.c th", t => t.map(x => x.dataset.sort));
    assert.ok(h.includes("onl") && !h.includes("onl_ly") && h.includes("onl_v"), h.join(","));
    await tap(page, '[data-ly="0"]'); await page.waitForTimeout(200); await tap(page, '[data-brands="0"]'); await page.waitForTimeout(300);
  }
  assert.deepEqual(errors, []);
});

test("filter 'only' selects just the hovered item", async () => {
  await tab(page, "merchandise"); await page.waitForTimeout(300);
  await page.click(".fbtn:not(:disabled)"); await page.waitForSelector("#popList li");
  await page.hover("#popList li:nth-child(2)");
  assert.ok(await page.$eval("#popList li:nth-child(2) .only", b => getComputedStyle(b).visibility === "visible"), "only shows on hover");
  assert.deepEqual(await page.$$eval("#popList li:not(:nth-child(2)) .only", bs => [...new Set(bs.map(b => getComputedStyle(b).visibility))]), ["hidden"], "only is hidden on the other rows");
  const want = await page.$eval("#popList li:nth-child(2) .only", b => b.dataset.only);
  await page.click("#popList li:nth-child(2) .only"); await page.waitForTimeout(300);
  const checked = await page.$$eval("#popList input:checked", is => is.map(i => i.dataset.v));
  assert.deepEqual(checked, [want]);
  assert.match(await page.$eval("#popCount", e => e.textContent), /^1 of /);
  await page.click("#popAll"); await page.keyboard.press("Escape"); await page.waitForTimeout(300);
  assert.deepEqual(errors, []);
});

test("filters hold across tabs", async () => {
  const pick = async (key, nth) => {
    await page.click(`.fbtn[data-f="${key}"]`); await page.waitForSelector("#popList li");
    await page.hover(`#popList li:nth-child(${nth})`); const v = await page.$eval(`#popList li:nth-child(${nth}) .only`, b => b.dataset.only);
    await page.click(`#popList li:nth-child(${nth}) .only`); await page.keyboard.press("Escape"); await page.waitForTimeout(300); return v;
  };
  const val = key => page.$eval(`.fbtn[data-f="${key}"] .v`, e => e.textContent).catch(() => null);
  await tab(page, "merchandise"); await page.waitForTimeout(300);
  const tpc = await pick("tpc", 1), reg = await pick("region", 1);
  // a class group tab keeps the TPC and holds the store filter for later
  await tab(page, "aged-health"); await page.waitForTimeout(300);
  assert.equal(await val("tpc"), tpc); assert.equal(await val("region"), null);
  assert.match(await page.$eval("#filters .kept", e => e.textContent), /Region/);
  // the style page keeps the TPC too, plus its own MEBs / National Brand default
  await tab(page, "top-styles"); await page.waitForTimeout(300);
  assert.equal(await val("tpc"), tpc); assert.equal(await val("mix"), "2 selected");
  // back on a tab with store filters, both are applied again and the style default is gone
  await tab(page, "location"); await page.waitForTimeout(300);
  assert.equal(await val("tpc"), tpc); assert.equal(await val("region"), reg); assert.equal(await val("mix"), "All");
  await page.click("#resetAll"); await page.waitForTimeout(300);
  assert.deepEqual(errors, []);
});

test("executive summary trade alerts: performance to forecast and LY only, with topline and the score left off", async () => {
  await tab(page, "summary"); await page.waitForTimeout(500);
  let seen = 0;
  for (const per of ["wk", "htd"]) {
    await tap(page, `[data-per="${per}"]`); await page.waitForTimeout(400);
    const L = await page.$$eval(".tal li", ls => ls.map(l => ({ side: l.parentElement.dataset.side, dim: l.querySelector(".dim").textContent, txt: l.innerText.replace(/\s+/g, " "), chip: !!l.querySelector(".chip"),
      figs: [...l.querySelectorAll("span:not(.dim)")].map(x => [x.className, x.textContent]) })));
    for (const a of L) {
      seen++;
      assert.ok(!a.chip && a.figs.length, "no overall colour on the alert");
      for (const [c, t] of a.figs) { const v = parseFloat(t.replace(/,/g, "")); assert.equal(c, v > 0 ? "pos" : v < 0 ? "neg" : c, `each figure by its own result: ${t}`); }
      assert.ok(["Category", "Class group", "Brand", "Product type", "Location"].includes(a.dim), a.dim);
      assert.doesNotMatch(a.txt, /topline|score|of the last/i);
      const vars = [...a.txt.matchAll(/([+-]?[\d.,]+)% vs (forecast|LY) \(/g)].map(m => [m[2], parseFloat(m[1].replace(/,/g, ""))]);
      assert.ok(vars.some(v => v[0] === "LY"), a.txt);
      if (vars.some(v => v[0] === "forecast")) assert.ok(["Category", "Class group"].includes(a.dim), a.txt);
      assert.ok(vars.some(v => a.side === "behind" ? v[1] <= 0 : v[1] >= 0), a.txt);
    }
  }
  assert.ok(seen > 0, "the fixtures give some trade alerts");
  await tap(page, '[data-per="wk"]'); await page.waitForTimeout(300);
  const txt = await page.$eval(".sumgrid .alerts", e => e.innerText);
  assert.doesNotMatch(txt, /topline|score|NaN|undefined|Infinity/i);
  assert.deepEqual(errors, []);
});

test("executive summary margin and stock alerts: category, store and product type; brand and class group once a category is picked", async () => {
  await tab(page, "summary"); await page.waitForTimeout(500);
  const dims = () => page.$$eval(".sumgrid .alerts ul:not(.tal) li .dim", ds => [...new Set(ds.map(d => d.textContent))]);
  const notes = () => page.$$eval(".alerts", es => es.map(e => e.innerText).join("\n"));
  for (const d of await dims()) assert.ok(["Category", "Location", "Product type", "Quintile"].includes(d), `no ${d} alerts without a category`);
  assert.match(await notes(), /Select one category to add brand and class group/);
  assert.doesNotMatch(await notes(), /Class group \/ brand alerts \(listed first\)/);
  await page.click('.fbtn[data-f="cat"]'); await page.waitForSelector("#popList li");
  await page.hover("#popList li:nth-child(1)"); await page.click("#popList li:nth-child(1) .only"); await page.keyboard.press("Escape"); await page.waitForTimeout(500);
  const txt = await notes();
  assert.match(txt, /Class group \/ brand alerts \(listed first\)/);
  assert.match(txt, /70% CP, 30% LY/);
  assert.doesNotMatch(txt, /NaN|undefined|Infinity/);
  await page.click("#resetAll"); await page.waitForTimeout(300);
  assert.deepEqual(errors, []);
});

test("executive summary lists ASR out of stock alerts by quintile, product type and location", async () => {
  await tab(page, "summary"); await page.waitForTimeout(500);
  const txt = await page.$$eval(".alerts", es => es.map(e => e.innerText).join("\n"));
  assert.match(txt, /ASR alerts/);
  assert.match(txt, /Quintiles A and B are flagged over 5%, and C, D, E and NA \(no quintile\) over 10%/);
  const items = await page.$$eval(".alerts li", ls => ls.map(l => l.innerText).filter(x => x.startsWith("OOS")));
  for (const x of items) {
    const m = x.match(/(Quintile|Product type|Location)\s+(.+?)\s*:\s*([\d.]+)% out of stock .* over the ([\d.]+)% limit/);
    assert.ok(m, x); assert.ok(+m[3] > +m[4], x);
    if (m[1] === "Quintile") assert.equal(+m[4], ["A", "B"].includes(m[2]) ? 5 : 10, x);
  }
  assert.deepEqual(errors, []);
});

test("executive summary shows Key overtrade as alerts under the Highlights, ranked by extra dollars", async () => {
  await tab(page, "summary"); await page.waitForTimeout(500);
  assert.ok(await page.$(".sumgrid .hl #otHead"), "Key overtrade header sits in the Highlights column");
  assert.equal(await page.$(".ot table"), null, "the old Key overtrade tables are gone");
  const txt = await page.$eval(".sumgrid .hl", e => e.innerText);
  assert.doesNotMatch(txt, /NaN|undefined|Infinity/);
  const rows = await page.$$eval(".otl li", ls => ls.map(l => [l.querySelector(".dim").textContent, l.innerText]));
  const num = s => { const m = s.replace(/[+$,]/g, "").match(/([\d.]+)([km]?)/); return m ? +m[1] * ({ k: 1e3, m: 1e6 }[m[2]] || 1) : NaN; };
  for (const dim of ["Ahead of CP", "Ahead of LY"]) {
    const xs = rows.filter(r => r[0] === dim).map(r => num(r[1].split(": ").slice(1).join(": ")));
    for (let i = 1; i < xs.length; i++) assert.ok(xs[i - 1] >= xs[i], `${dim} ranked by extra $`);
  }
  assert.deepEqual(errors, []);
});

test("ASR tab has a supplier filter that narrows every ASR table", async () => {
  await tab(page, "asr"); await page.waitForTimeout(400);
  const kpi = () => page.$eval(".kpis", e => e.innerText);
  const before = await kpi();
  await page.click('.fbtn[data-f="sup"]'); await page.waitForSelector("#popList li");
  await page.hover("#popList li:nth-child(1)"); const sup = await page.$eval("#popList li:nth-child(1) .only", b => b.dataset.only);
  await page.click("#popList li:nth-child(1) .only"); await page.keyboard.press("Escape"); await page.waitForTimeout(400);
  assert.notEqual(await kpi(), before, "totals follow the supplier filter");
  const sups = await page.$$eval("table.asr", ts => { const t = ts.find(x => x.querySelector("th.first")?.textContent === "Supplier"); return t ? [...t.querySelectorAll("tbody tr:not(.total) td.first")].map(td => td.textContent) : []; });
  assert.deepEqual(sups, [sup]);
  // the supplier filter is only on the ASR tab
  await tab(page, "merchandise"); await page.waitForTimeout(300);
  assert.equal(await page.$('.fbtn[data-f="sup"]'), null);
  await tab(page, "asr"); await page.waitForTimeout(300);
  await page.click("#resetAll"); await page.waitForTimeout(300);
  assert.deepEqual(errors, []);
});

test("executive summary KPI table: Week, STD, Following week, BTA, each as LY, CP, TY, vs LY, vs CP", async () => {
  await tab(page, "summary"); await page.waitForTimeout(500);
  const groups = await page.$$eval("table.fc thead tr.g th.gs", t => t.map(x => x.textContent));
  assert.deepEqual(groups.map(g => g.split(" · ")[0]), ["Week", "STD", "Following week (plan)", "BTA (plan)"]);
  assert.match(groups[2], /19/, "the week after the as-at week");
  const heads = await page.$$eval("table.fc thead tr.c th", t => t.map(x => x.textContent));
  assert.deepEqual(heads.slice(1, 6), ["LY", "CP", "TY", "vs LY", "vs CP"]);
  assert.equal(heads.length, 21);
  assert.doesNotMatch(await page.$eval("table.fc", e => e.innerText), /NaN|undefined|Infinity|MTD/);
  assert.deepEqual(errors, []);
});

test("executive summary: headline tiles first, DJs closure line in the Headlines", async () => {
  await tab(page, "summary"); await page.waitForTimeout(500);
  assert.equal(await page.$eval("#main > *", e => e.className), "kpis");
  const [heads, hl] = await page.$$eval(".sumgrid .hl ul", u => u.map(e => e.innerText));
  assert.match(heads, /DJs store performance vs LY this week: closing locations \(\d+ stores, 2026 closures\) \$[^;]+; shared DJ locations \(\d+ stores\)[^;]+; other locations \(\d+ stores\)/);
  assert.doesNotMatch(heads, /NaN|undefined|Infinity/);
  assert.doesNotMatch(hl, /NaN|undefined|Infinity/);
  assert.deepEqual(errors, []);
});

test("rows with all values 0 or blank are hidden on every report; totals and text rows stay", async () => {
  await tab(page, "summary"); await page.waitForTimeout(300);
  const cls = await page.evaluate(async () => {
    const d = document.createElement("div");
    d.innerHTML = `<table class="t"><tbody>
      <tr class="total"><td class="first">Total</td><td>$0</td><td>0.0%</td></tr>
      <tr><td class="first">Zero</td><td>$0</td><td>0.0%</td><td>+0.0 pts</td><td>–</td><td class="txt">Some supplier</td></tr>
      <tr><td class="first">Value</td><td>$0</td><td>1.2%</td></tr>
      <tr><td class="first">Text</td><td>$0</td><td>Low stock</td></tr></tbody></table>`;
    document.querySelector("#main").appendChild(d);
    await new Promise(r => setTimeout(r, 50));
    const out = [...d.querySelectorAll("tr")].map(r => r.className.trim());
    d.remove(); return out;
  });
  assert.deepEqual(cls, ["total", "zr", "", ""]);
  // and on the real tabs, no visible row is all zeros
  for (const id of ["product-type", "brand", "category", "wssi"]) {
    await tab(page, id); await page.waitForTimeout(400);
    const bad = await page.$$eval("#main table tbody tr:not(.total):not(.zr)", rs => rs.filter(r => { const t = [...r.cells].slice(1).filter(c => !c.classList.contains("txt")).map(c => c.textContent.trim());
      return t.length && t.every(s => s === "–" || /^[+\-−]?\$?0(\.0+)?(%| pts|k|m)?$/.test(s)); }).length);
    assert.equal(bad, 0, id);
  }
  await tab(page, "summary"); await page.waitForTimeout(300);
  assert.deepEqual(errors, []);
});

test("executive summary shows the Category report, collapsed to TPC level", async () => {
  await tab(page, "summary"); await page.waitForTimeout(500);
  assert.match(await page.$eval("#trade h2", e => e.textContent), /^Category report/);
  const rows = () => page.$$eval("#trade tbody tr", rs => rs.map(r => r.className.trim() || "leaf"));
  const start = await rows();
  assert.ok(start.length > 1 && start.slice(1).every(c => c === "sub d0"), "starts on TPCs only");
  await page.click("#trade tr.sub.d0"); await page.waitForTimeout(200);
  const open = await rows();
  assert.ok(open.includes("sub d1") && open.includes("leaf"), "a TPC opens to merchandise mix and categories");
  await page.click("#trade tr.sub.d1"); await page.waitForTimeout(200);
  assert.ok((await rows()).filter(c => c === "leaf").length < open.filter(c => c === "leaf").length, "a mix row closes");
  await page.click("#ttAll"); await page.waitForTimeout(200); // the button reads Collapse all while a TPC is open
  assert.deepEqual([...new Set((await rows()).slice(1))], ["sub d0"]);
  await page.click("#ttAll"); await page.waitForTimeout(200); // expand all
  assert.ok((await rows()).includes("leaf"));
  await page.click("#ttAll"); await page.waitForTimeout(200);
  const sumCols = await page.$$eval("#trade thead tr.c th", t => t.length);
  assert.doesNotMatch(await page.$eval("#trade", e => e.innerText), /NaN|undefined|Infinity/);
  // the same columns as the Category report tab
  await tab(page, "category"); await page.waitForTimeout(500);
  assert.equal(await page.$$eval("#main thead tr.c th", t => t.length), sumCols);
  await tab(page, "summary"); await page.waitForTimeout(300);
  assert.deepEqual(errors, []);
});

test("Excel exports are real workbooks", async () => {
  for (const id of ["summary", "merchandise", "asr", "category"]) {
    await tab(page, id); await page.waitForTimeout(300);
    const [d] = await Promise.all([page.waitForEvent("download"), xlsClick(page)]);
    const buf = readFileSync(await d.path());
    assert.ok(isXlsx(buf), `${id} export is not an .xlsx`);
    assert.match(d.suggestedFilename(), /^Weekly Trade Wk18_[^_]+_MYER\.xlsx$/, d.suggestedFilename());
  }
});

const sheetNames = buf => [...buf.toString("latin1").matchAll(/<sheet name="([^"]+)"/g)].map(m => m[1]);
test("Export to Excel: pages with several tables open a picker with Select all, one sheet per table picked", async () => {
  await tab(page, "asr"); await page.waitForTimeout(400);
  await page.click('[data-asrv="overview"]'); await page.waitForTimeout(400);
  await tap(page, "#xls"); await page.waitForSelector(".xpick");
  const names = await page.$$eval("[data-xa]", b => b.map(x => x.parentNode.textContent.trim()));
  for (const n of ["By quintile", "By category", "By supplier"]) assert.ok(names.includes(n), names.join("|"));
  assert.ok(await page.$$eval("[data-xa]", b => b.every(x => x.checked)), "all ticked to start");
  await page.uncheck("#xlsAll");
  assert.ok(await page.$eval("#xlsGo", b => b.disabled), "nothing ticked: Export is off");
  await page.check('[data-xa="0"]'); await page.check('[data-xa="2"]');
  assert.ok(await page.$eval("#xlsAll", b => b.indeterminate));
  let [d] = await Promise.all([page.waitForEvent("download"), page.click("#xlsGo")]);
  let buf = readFileSync(await d.path());
  assert.ok(isXlsx(buf)); assert.deepEqual(sheetNames(buf), [names[0], names[2]]);
  assert.equal(await page.$(".xpick"), null, "the picker closes");
  await tap(page, "#xls"); await page.uncheck("#xlsAll"); await page.check("#xlsAll");
  [d] = await Promise.all([page.waitForEvent("download"), page.click("#xlsGo")]);
  buf = readFileSync(await d.path());
  assert.equal(sheetNames(buf).length, names.length);
  assert.equal((buf.toString("latin1").match(/<sheetData>/g) || []).length, names.length);
  // the alerts view, the summary, swing and promotions list their tables too
  for (const [id, want] of [["summary", ["Highlights and alerts", "Biggest gains and declines"]], ["swing", ["Swing report", "Risk: at risk"]], ["promotions", ["Days on offer vs LY", "Effectiveness by week"]]]) {
    await tab(page, id); await page.waitForTimeout(400);
    await tap(page, "#xls"); await page.waitForSelector(".xpick");
    const got = await page.$$eval("[data-xa]", b => b.map(x => x.parentNode.textContent.trim()));
    for (const n of want) assert.ok(got.includes(n), `${id}: ${got.join("|")}`);
    [d] = await Promise.all([page.waitForEvent("download"), page.click("#xlsGo")]);
    assert.equal(sheetNames(readFileSync(await d.path())).length, got.length, id);
  }
  // a page with one table downloads straight away, on one sheet named after the page
  await tab(page, "merchandise"); await page.waitForTimeout(300);
  [d] = await Promise.all([page.waitForEvent("download"), tap(page, "#xls")]);
  assert.deepEqual(sheetNames(readFileSync(await d.path())), ["Merchandise"]);
  assert.equal(await page.$(".xpick"), null);
  assert.deepEqual(errors, []);
});

test("Executive summary Category report export: no repeated lines (an only child joins its parent's row)", async () => {
  await tab(page, "summary"); await page.waitForTimeout(400);
  await tap(page, "#xls"); await page.waitForSelector(".xpick");
  const names = await page.$$eval("[data-xa]", b => b.map(x => x.parentNode.textContent.trim()));
  await page.uncheck("#xlsAll"); await page.check(`[data-xa="${names.indexOf("Category report")}"]`);
  const [d] = await Promise.all([page.waitForEvent("download"), page.click("#xlsGo")]);
  const xml = readFileSync(await d.path()).toString("utf8");
  const rows = [...xml.matchAll(/<row [^>]*>([\s\S]*?)<\/row>/g)].map(m => [...m[1].matchAll(/<c [^>]*>([\s\S]*?)<\/c>/g)].map(c => (c[1].match(/<(?:t|v)[^>]*>([\s\S]*?)<\/(?:t|v)>/) || [])[1] || ""));
  const body = rows.filter(r => ["Total", "TPC", "Merchandise mix", "Category"].includes(r[0]));
  assert.ok(body.length > 5, `${body.length} rows`);
  // no line repeats the one above it with the same figures
  for (let i = 1; i < body.length; i++) assert.notDeepEqual(body[i].slice(2), body[i - 1].slice(2), `${body[i - 1][1]} / ${body[i][1]}`);
  assert.ok(body.some(r => r[0] === "Merchandise mix" && r[1].includes(" › ")), "a mix with one category names it on the mix row");
  assert.ok(!body.some(r => /^(.+) › \1$/.test(r[1])), "a name isn't repeated");
  assert.deepEqual(errors, []);
});

test("Top 100 styles export: the top N as shown, or every style that matches the filters", async () => {
  await tab(page, "top-styles"); await page.waitForTimeout(400);
  await page.selectOption("#topN", "50"); await page.waitForTimeout(300);
  await tap(page, "#xls"); await page.waitForSelector(".xpick");
  assert.equal(await page.$("[data-xa]"), null, "one table: no tick boxes");
  const allTxt = await page.$eval("#xlsGoAll", b => b.textContent), n = +allTxt.match(/Export all ([\d,]+)/)[1].replace(/,/g, "");
  assert.ok(n > 50, allTxt);
  const rowsIn = buf => (buf.toString("latin1").match(/<row /g) || []).length;
  let [d] = await Promise.all([page.waitForEvent("download"), page.click("#xlsGo")]);
  const top = readFileSync(await d.path());
  assert.match(d.suggestedFilename(), /^Weekly Trade Wk18_Top 100 styles_MYER/);
  await tap(page, "#xls");
  [d] = await Promise.all([page.waitForEvent("download"), page.click("#xlsGoAll")]);
  const all = readFileSync(await d.path());
  assert.match(d.suggestedFilename(), /^Weekly Trade Wk18_Top 100 styles all_MYER/);
  assert.ok(isXlsx(all));
  assert.equal(rowsIn(top), 50 + 7, "title, 2 notes, blank, 2 header rows, total, then 50 styles");
  assert.ok(rowsIn(all) > rowsIn(top) && rowsIn(all) <= n + 7, `${rowsIn(all)} rows for ${n} styles`);
  await page.selectOption("#topN", "100"); await page.waitForTimeout(300);
  assert.deepEqual(errors, []);
});

test("Top styles: the search finds the top N of the matching styles, not just matches inside the top N", async () => {
  await tab(page, "top-styles"); await page.waitForTimeout(400);
  await page.selectOption("#topN", "50"); await page.waitForTimeout(300);
  const brandIx = await page.$$eval("#main thead tr.c th", t => t.map(x => x.textContent).indexOf("Brand"));
  const brands = await page.$$eval("#main tbody tr:not(.total)", (trs, i) => trs.map(tr => tr.cells[i] && tr.cells[i].textContent), brandIx);
  // the brand with the fewest styles in the top 50 still fills a top 50 of its own when searched
  const counts = {}; brands.forEach(b => counts[b] = (counts[b] || 0) + 1);
  const rare = Object.entries(counts).sort((a, b) => a[1] - b[1])[0][0];
  await page.fill("#q", rare); await page.waitForTimeout(600);
  const got = await page.$$eval("#main tbody tr:not(.total)", (trs, i) => trs.map(tr => tr.cells[i] && tr.cells[i].textContent), brandIx);
  assert.ok(got.length > counts[rare] && got.every(b => b === rare), `${rare}: ${got.length} rows vs ${counts[rare]} in the top 50`);
  assert.match(await page.$eval(".kpis", e => e.innerText), /matching/);
  await page.fill("#q", ""); await page.waitForTimeout(600);
  assert.deepEqual(errors, []);
});

test("Top styles: sales and stock vs LY, online units and mix, OOS % from ASR, aged stock; aged stock on Brand and Product type", async () => {
  await tab(page, "top-styles"); await page.waitForTimeout(400);
  const grab = async () => {
    const h = await page.$$eval("#main thead tr.c th", t => t.map(x => x.textContent.trim()));
    const g = await page.$$eval("#main thead tr.g th", t => t.map(x => [x.textContent.trim(), x.colSpan || 1]));
    const rows = await page.$$eval("#main tbody tr", trs => trs.map(tr => [...tr.cells].map(c => c.textContent.trim())));
    return { h, g, rows };
  };
  let { h, g, rows } = await grab();
  for (const x of ["Var %", "SOH units LY", "SOH units Var %", "OOS %", "% of SOH cost", "Online", "Online mix %", "Var LY %"]) assert.ok(h.includes(x), x + " in " + h.join("|"));
  assert.ok(g.some(([t]) => /Aged stock/.test(t)) && g.some(([t]) => /ASR/.test(t)), g.join("|"));
  const su = h.indexOf("Sell-thru") - 1;
  assert.deepEqual(h.slice(su, su + 6), ["TY", "Sell-thru", "Online", "Online mix %", "LY", "Var LY %"]);
  const col = x => h.indexOf(x); // the header row starts with Rank too
  const body = rows.slice(1);
  assert.ok(body.some(r => /%/.test(r[col("OOS %")])), "some styles carry an OOS rate");
  assert.ok(body.some(r => /%/.test(r[col("SOH units Var %")])), "stock variance");
  assert.ok(body.some(r => /%/.test(r[col("Online mix %")])), "online mix on the week");
  // inbound units: SIT + SOA (in transit + allocated), on order, total and % of SOH
  const ib = g.findIndex(([t]) => /Inbound/.test(t));
  assert.ok(ib >= 0, "inbound group");
  for (const x of ["SIT + SOA", "On order", "Total", "% of SOH"]) assert.ok(h.includes(x), x);
  const it = col("SIT + SOA"), oo = col("On order"), tt = col("Total");
  const ibn = v => +String(v).replace(/[,\s]/g, "") || 0;
  assert.ok(body.every(r => ibn(r[tt]) === ibn(r[it]) + ibn(r[oo])), "total = SIT + SOA + on order");
  assert.ok(body.some(r => ibn(r[tt]) > 0), "some inbound");
  assert.doesNotMatch(await page.$eval("#main", e => e.innerText), /NaN|undefined|Infinity/);
  // HTD: no online units in the style extract, so the online columns go blank
  await page.click('[data-per="htd"]'); await page.waitForTimeout(400);
  ({ h, rows } = await grab());
  assert.ok(rows.slice(1).every(r => r[h.indexOf("Online mix %")] === "" || r[h.indexOf("Online mix %")] === "–" || !/\d/.test(r[h.indexOf("Online mix %")])));
  await page.click('[data-per="wk"]'); await page.waitForTimeout(300);
  // rank by stock: SOH units, SOH cost, aged stock cost, highest first
  const num = v => +String(v).replace(/[$,]/g, "") || 0;
  for (const [k, head, nth] of [["sohu", "SOH units", 0], ["wac", "SOH cost", 0], ["aged", "SOH cost", 1]]) {
    await page.selectOption("#rankBy", k); await page.waitForTimeout(500);
    ({ h, rows } = await grab());
    const ix = h.map((x, i) => x === head ? i : -1).filter(i => i >= 0)[nth];
    const v = rows.slice(1).map(r => num(r[ix]));
    assert.ok(v.length > 5 && v.every((x, i) => !i || x <= v[i - 1]), k + ": " + v.slice(0, 8).join(","));
    assert.match(await page.$eval(".kpis", e => e.innerText), k === "aged" ? /aged styles/ : /stocked styles/);
  }
  await page.selectOption("#rankBy", "s"); await page.waitForTimeout(400);
  // replenishment indicator: a column, and a filter that only this page offers
  ({ h, rows } = await grab());
  { const ri = h.indexOf("Replen quintile"); assert.ok(ri > 0 && h.includes("Replen Ind"), h.join("|"));
    const vals = new Set(rows.slice(1).map(r => r[ri])); assert.ok([...vals].every(v => /^([A-E]-Replen|Non-replen|Replen \(no quintile\))$/.test(v)), [...vals].join("|"));
    await page.click('.fbtn[data-f="rep"]'); await page.waitForSelector("#popList li");
    const opts = await page.$$eval("#popList li", l => l.map(x => x.textContent));
    const li = await page.$$("#popList li"); const k = opts.findIndex(o => /A-Replen/.test(o));
    await li[k].hover(); await (await li[k].$(".only")).click(); await page.keyboard.press("Escape"); await page.waitForTimeout(500);
    ({ h, rows } = await grab());
    assert.ok(rows.length > 1 && rows.slice(1).every(r => r[ri] === "A-Replen"), rows.slice(1, 4).map(r => r[ri]).join("|"));
    await page.click('.fbtn[data-f="rep"]'); await page.waitForSelector("#popAll"); await page.click("#popAll"); await page.keyboard.press("Escape"); await page.waitForTimeout(300);
    // Replen Ind: its own filter, Replenishment or Non-replen
    const ii = h.indexOf("Replen Ind");
    await page.click('.fbtn[data-f="ri"]'); await page.waitForSelector("#popList li");
    const li2 = await page.$$("#popList li"), o2 = await page.$$eval("#popList li", l => l.map(x => x.textContent));
    assert.ok(o2[0].startsWith("Replenishment") && o2[1].startsWith("Non-replen"), o2.join("|"));
    await li2[0].hover(); await (await li2[0].$(".only")).click(); await page.keyboard.press("Escape"); await page.waitForTimeout(500);
    ({ h, rows } = await grab());
    assert.ok(rows.length > 1 && rows.slice(1).every(r => r[ii] === "Replenishment"), rows.slice(1, 4).map(r => r[ii]).join("|"));
    await page.click('.fbtn[data-f="ri"]'); await page.waitForSelector("#popAll"); await page.click("#popAll"); await page.keyboard.press("Escape"); await page.waitForTimeout(300);
    await tab(page, "brand"); await page.waitForTimeout(300);
    assert.equal(await page.$('.fbtn[data-f="rep"]'), null, "no replenishment filter off the style page");
    await tab(page, "top-styles"); await page.waitForTimeout(400); }
  // up to the top 2000, drawn 200 rows at a time
  await page.selectOption("#topN", "2000"); await page.waitForTimeout(600);
  { const n = await page.$$eval("#main tbody tr:not(.total):not(.more)", t => t.length), more = await page.$("#moreRows");
    const tot = await page.$eval("#main tbody tr.total td.first", t => t.textContent);
    assert.ok(n <= 200 && (+tot.replace(/\D/g, "") <= 200 || more), `${n} rows, ${tot}`); }
  await page.selectOption("#topN", "100"); await page.waitForTimeout(400);
  for (const id of ["brand", "product-type"]) {
    await tab(page, id); await page.waitForTimeout(400);
    const hh = await page.$$eval("#main thead tr.c th", t => t.map(x => x.textContent.trim()));
    assert.ok(hh.includes("% of SOH cost"), id + " has aged stock");
    const tot = await page.$eval("#main tbody tr.total", tr => [...tr.cells].map(c => c.textContent.trim()));
    assert.match(tot[hh.indexOf("% of SOH cost")], /\d.*%/, id + " aged % total");
  }
  assert.deepEqual(errors, []);
});

test("Newness: brand report of styles ranged 1-4 or 1-8 weeks, with ASP, online mix and newness mix", async () => {
  await tab(page, "newness"); await page.waitForTimeout(500);
  const read = async () => ({ h: await page.$$eval("#main thead tr.c th", t => t.map(x => x.textContent.trim())),
    g: await page.$$eval("#main thead tr.g th", t => t.map(x => x.textContent.trim())),
    rows: await page.$$eval("#main tbody tr", trs => trs.map(tr => [...tr.cells].map(c => c.textContent.trim()))) });
  let { h, g, rows } = await read();
  assert.equal(h[0], "Brand");
  for (const x of ["New styles", "% of sales", "% of SOH cost", "Sell-thru TY"]) assert.ok(h.includes(x), x + ": " + h.join("|"));
  assert.ok(g.some(x => /ASP/.test(x)) && g.some(x => /Online mix/.test(x)), g.join("|"));
  assert.ok(!h.includes("LY"), "this year only");
  const n = v => +v.replace(/[$,%]/g, "") || 0, ns = h.indexOf("New styles");
  const four = n(rows[0][ns]);
  assert.ok(four > 0 && rows.length > 2);
  await page.click('[data-nw="8"]'); await page.waitForTimeout(400);
  ({ h, rows } = await read());
  assert.ok(n(rows[0][ns]) > four, `8 weeks ${rows[0][ns]} vs 4 weeks ${four}`);
  assert.match((await page.$$eval("#main .toolbar .note", e => e.map(x => x.textContent))).join(" "), /ranged 1–8 weeks/);
  // the new styles under each brand, each with its share of the brand
  await tap(page, '[data-nstyles="1"]'); await page.waitForTimeout(400);
  { const br = await page.$$eval("#main tbody tr", t => t.map(x => [x.className, x.cells[0].textContent.trim(), x.cells[1].textContent.trim()]));
    const st_ = br.filter(r => /brand/.test(r[0]));
    assert.equal(st_.length, n(br[0][2]), "one row per new style");
    assert.ok(st_.every(r => /^· \d+ /.test(r[1]) || /^\d+ /.test(r[1])), st_.slice(0, 2).join("|")); }
  await tap(page, '[data-nstyles="0"]'); await page.waitForTimeout(300);
  // product type rows too, and no broken numbers
  await page.click('[data-view="pt"]'); await page.waitForTimeout(400);
  assert.equal((await read()).h[0], "Product type");
  assert.doesNotMatch(await page.$eval("#main", e => e.innerText), /NaN|undefined|Infinity/);
  await page.click('[data-nw="4"]'); await page.click('[data-view="brand"]'); await page.waitForTimeout(300);
  assert.deepEqual(errors, []);
});

test("Swing report: BTA sales risk at the STD run rate", async () => {
  await tab(page, "swing"); await page.waitForTimeout(500);
  const g = await page.$$eval("#main thead tr.g th", t => t.map(x => x.textContent));
  assert.ok(g.some(x => x.startsWith("BTA sales risk at STD run rate")), g.join("|"));
  const h = await page.$$eval("#main thead tr.c th", t => t.map(x => x.textContent.trim()));
  for (const x of ["BTA at STD rate", "Risk $ vs TY", "Risk % vs TY"]) assert.ok(h.includes(x), x);
  // the swing by quarter (quarters not yet started, like for like) sits at the end, after the swing and the BTA risk
  const q0 = g.findIndex(x => /^Qtr \d/.test(x));
  assert.ok(q0 > g.findIndex(x => x.startsWith("BTA sales risk")) && q0 > g.indexOf("Swing"), g.join("|"));
  assert.ok(g.slice(q0).every(x => /^Qtr \d/.test(x)) && g.slice(q0).length >= 1, g.join("|"));
  // a quarter that has started is left out (BTA covers it): every quarter shown starts after the as-at week
  const asAt = +(await mainText()).match(/As at \S+ wk (\d+)/)[1];
  for (const x of g.slice(q0)) assert.ok(+x.match(/wks? (\d+)/)[1] > asAt, `${x} vs wk ${asAt}`);
  assert.ok(h.filter(x => x === "Swing vs STD").length === g.slice(q0).length, "one swing column per quarter");
  const k = await page.$$eval(".kpis .kpi .k", t => t.map(x => x.textContent));
  assert.ok(k.includes("BTA at STD run rate") && k.includes("BTA sales risk"), k.join("|"));
  assert.doesNotMatch(await mainText(), /NaN|undefined|Infinity/);
  assert.deepEqual(errors, []);
});

test("Swing report: a category under more than one merchandise mix rolls up into each mix's subtotal", async () => {
  await tab(page, "swing"); await page.waitForTimeout(500);
  await page.click('[data-view="cat"]'); await page.waitForTimeout(300);
  const num = x => { const t = x.replace(/[,$\s]/g, "").replace(/[−–]/g, "-"); const m = t.match(/^\((.*)\)$/); return m ? -Number(m[1]) : Number(t); };
  // the rows and the STD TY sales column, at full precision so the sums are exact
  await page.click('[data-unit="$"]').catch(() => {}); await page.waitForTimeout(300);
  const read = () => page.$eval("#main table.t", t => {
    const hr = t.querySelectorAll("thead tr"), grp = [];
    for (const th of hr[0].children) for (let i = 0; i < (th.colSpan || 1); i++) grp.push(th.textContent.trim());
    const lab = [...hr[hr.length - 1].children].map(th => th.textContent.trim());
    const ci = grp.findIndex((g, i) => g.startsWith("STD") && lab[i] === "TY");
    return [...t.querySelectorAll("tbody tr")].map(tr => ({ sub: tr.classList.contains("sub"), total: tr.classList.contains("total"),
      depth: tr.classList.contains("d0") ? 0 : tr.classList.contains("d1") ? 1 : 2,
      label: tr.querySelector("td.first").textContent.replace(/[▾▸]/g, "").replace(/\s+\d+$/, "").trim(), v: tr.children[ci].textContent.trim() }));
  });
  await page.click('[data-subs="0"]'); await page.waitForTimeout(300);
  const flat = (await read()).filter(r => !r.total);
  await page.click('[data-subs="1"]'); await page.waitForTimeout(300);
  const tree = await read(), total = num(tree.find(r => r.total).v);
  // subtotals: TPCs add up to the total, each TPC's mixes to the TPC, each mix's categories to the mix
  const near = (a, b, m) => assert.ok(Math.abs(a - b) <= 1, `${m}: ${a} vs ${b}`);
  const body = tree.filter(r => !r.total);
  near(body.filter(r => r.sub && r.depth === 0).reduce((s, r) => s + num(r.v), 0), total, "TPCs to the total");
  body.forEach((r, i) => {
    if (!r.sub) return;
    let s = 0; for (let j = i + 1; j < body.length && (!body[j].sub || body[j].depth > r.depth); j++) if (body[j].depth === r.depth + 1 && (body[j].sub || r.depth === 1)) s += num(body[j].v);
    near(s, num(r.v), r.label);
  });
  // a category listed under two mixes: its flat row is the sum of its rows under each mix
  const leaves = body.filter(r => !r.sub), byCat = new Map();
  for (const r of leaves) byCat.set(r.label, (byCat.get(r.label) || []).concat(num(r.v)));
  const split = [...byCat].filter(([, v]) => v.length > 1);
  assert.ok(split.length, "the fixtures have a category under more than one mix");
  for (const [cat, v] of split) near(v.reduce((a, b) => a + b, 0), num(flat.find(r => r.label === cat).v), cat);
  assert.equal(flat.length, byCat.size, "flat: one row per category, summed across its mixes");
  await page.click('[data-unit="$000"]'); await page.waitForTimeout(200);
  assert.deepEqual(errors, []);
});

test("tabs in the agreed order", async () => {
  const ids = await page.$$eval("#tabs a", a => a.map(x => x.getAttribute("href").slice(1)));
  const want = ["summary", "category", "wssi", "merchandise", "brand", "newness", "product-type", "ncv", "location", "asr", "consumer-spend", "aged-health", "top-styles", "swing", "forward", "promotions", "marketing-calendar"];
  assert.deepEqual(ids.filter(i => want.includes(i)), want);
});

test("design: page menus on phones only, Export and View menus, no -0.0", async () => {
  assert.equal(await page.$$eval("nav.tabs .ddb", b => b.length), 0, "desktop shows every page as a tab");
  await page.setViewportSize({ width: 390, height: 844 }); await page.waitForTimeout(200);
  await tab(page, "merchandise"); await page.waitForTimeout(300);
  assert.match(await page.$eval("nav.tabs .ddb.on", b => b.textContent), /^Product.*Merchandise/);
  await page.click("nav.tabs .ddb.on"); await page.click('nav.tabs a[href="#brand"]'); await page.waitForTimeout(300);
  assert.equal(await page.evaluate(() => location.hash), "#brand");
  assert.equal(await page.$$eval("nav.tabs .ddm:not([hidden])", m => m.length), 0, "menu closes after a choice");
  await page.setViewportSize({ width: 1400, height: 1000 }); await page.waitForTimeout(200);
  assert.equal(await page.$$eval("nav.tabs .ddb", b => b.length), 0, "back to tabs on a wide screen");
  await page.click(".dd.export .ddb");
  assert.deepEqual(await page.$$eval(".dd.export .ddm .btn", b => b.map(x => x.id)), ["copy", "xls", "pdf"]);
  await page.keyboard.press("Escape");
  await tab(page, "merchandise"); await page.waitForTimeout(300);
  assert.ok(await page.$('.dd.view .ddm [aria-label="Last year columns"]'), "LY toggle sits in View options");
  assert.ok(await page.$("#main table.t > colgroup.bands col.band"), "column groups banded");
  await tab(page, "summary"); await page.waitForTimeout(500);
  assert.equal(await page.$(".trend"), null, "no weekly sales chart on the summary");
  assert.doesNotMatch(await mainText(), /-0\.0(%| pts)/);
});

test("filter lists narrow to what the other filters leave: a product type narrows the class groups", async () => {
  await tab(page, "merchandise"); await page.waitForTimeout(300);
  const opts = async key => { await page.click(`.fbtn[data-f="${key}"]`); await page.waitForSelector("#popList li");
    const o = await page.$$eval("#popList li label", ls => ls.map(l => l.textContent.trim())); await page.keyboard.press("Escape"); await page.waitForTimeout(200); return o; };
  const allTpc = await opts("tpc"), allCg = await opts("cg");
  // some product type (synthetic data) has rows in only some class groups: its list is a smaller subset
  const np = (await opts("pt")).length; let narrowed = false;
  for (let k = 1; k <= np && !narrowed; k++) {
    await page.click('.fbtn[data-f="pt"]'); await page.waitForSelector("#popList li");
    await page.hover(`#popList li:nth-child(${k})`); await page.click(`#popList li:nth-child(${k}) .only`); await page.keyboard.press("Escape"); await page.waitForTimeout(300);
    const cg = await opts("cg");
    assert.ok(cg.length && cg.every(c => allCg.includes(c)));
    narrowed = cg.length < allCg.length;
    await page.click("#resetAll"); await page.waitForTimeout(300);
  }
  assert.ok(narrowed, "a product type narrows the class group list");
  // and back: with nothing picked every class group is listed again
  assert.equal((await opts("cg")).length, allCg.length);
});

test("Consumer Spend: season to date, latest week open, LY on retail week and weekday, campaigns", async () => {
  await tab(page, "consumer-spend"); await page.waitForTimeout(500);
  const rows = () => page.$$eval("#main tbody tr", trs => trs.map(tr => ({ cls: tr.className, td: [...tr.querySelectorAll("td")].map(x => x.textContent.trim()) })));
  let r = await rows();
  assert.match(r[0].td[0], /^Season to date · Wk 1–18$/);
  const weeks = r.filter(x => /^sub/.test(x.cls)).map(x => +x.td[0].match(/Wk (\d+)/)[1]);
  assert.deepEqual(weeks, Array.from({ length: 18 }, (_, i) => 18 - i), "weeks newest first");
  // only the latest week is open: its 7 days sit under it, Sunday first
  assert.equal(r.filter(x => x.cls === "").length, 7);
  assert.match(r[2].td[0], /^Sun /); assert.match(r[8].td[0], /^Sat /);
  // LY is the same weekday, 52 weeks back
  for (const x of r.slice(2, 9)) assert.equal(x.td[0].slice(0, 3), x.td[1].slice(0, 3));
  const h = await page.$$eval("#main thead tr.g th", t => t.map(x => x.textContent));
  assert.deepEqual(h.filter(x => x.trim()).map(x => x.replace(/ \(\$000\)/, "")), ["Consumer spend", "B&M", "Online"]);
  // weeks add up to the season total
  const n = s => +s.replace(/[$,]/g, "");
  await page.click("#csAll"); await page.waitForTimeout(300);
  r = await rows(); assert.equal(r.filter(x => x.cls === "").length, 18 * 7);
  const sumW = r.filter(x => /^sub/.test(x.cls)).reduce((a, x) => a + n(x.td[2]), 0);
  assert.ok(Math.abs(sumW - n(r[0].td[2])) <= 18, `${sumW} vs ${r[0].td[2]}`);
  // the class group filters apply
  await page.click('.fbtn[data-f="tpc"]'); await page.waitForSelector("#popList li");
  await page.hover("#popList li:nth-child(1)"); await page.click("#popList li:nth-child(1) .only"); await page.keyboard.press("Escape"); await page.waitForTimeout(400);
  assert.ok(n((await rows())[0].td[2]) < n(r[0].td[2]));
  await page.click('.fbtn[data-f="tpc"]'); await page.waitForSelector("#popAll"); await page.click("#popAll"); await page.keyboard.press("Escape"); await page.waitForTimeout(300);
  // a campaign: its days against LY's run of the same campaign, with the timing explained
  const opts = await page.$$eval("#csCamp option", o => o.map(x => x.value));
  assert.ok(opts.length > 1);
  await page.selectOption("#csCamp", opts[1]); await page.waitForTimeout(400);
  assert.match(await mainText(), /TY runs .+ LY ran .+/);
  assert.match((await rows())[0].td[0], /^Campaign to date · /);
  // one event of the campaign (from the event description); non-comparable days flagged, LFL subtotal when there are any
  const evOpts = await page.$$eval("#csEv option", o => o.map(x => x.value));
  assert.ok(evOpts.length > 1 && evOpts[0] === "");
  await page.selectOption("#csEv", evOpts[1]); await page.waitForTimeout(300);
  assert.match((await rows())[0].td[0], new RegExp(`^Event to date · .+ · ${evOpts[1]}$`));
  // the event carries the week its offer started, and is subtotalled as one event, not by week
  assert.ok(evOpts.slice(1).every(v => /^Wk \d+ · ./.test(v)), evOpts.join("|"));
  { const sub = await page.$$eval("#main tbody tr.sub:not(.cspart)", t => t.map(x => x.cells[0].textContent.trim()));
    assert.equal(sub.length, 1, sub.join("|")); assert.ok(sub[0].includes(evOpts[1]), sub[0]); }
  const nc = await page.$$eval("tr.csnc", r => r.length), lfl = await page.$$eval("tr.cspart", r => r.map(x => x.textContent));
  if (nc) assert.ok(lfl.some(t => /^(LFL days|Incremental TY days|LY-only days)/.test(t)), lfl.join("|"));
  await page.selectOption("#csEv", ""); await page.waitForTimeout(300);
  const [d] = await Promise.all([page.waitForEvent("download"), xlsClick(page)]);
  assert.ok(isXlsx(readFileSync(await d.path())));
  assert.match(d.suggestedFilename(), /^Weekly Trade Wk18_Consumer Spend_/);
  await page.selectOption("#csCamp", "-1"); await page.waitForTimeout(300);
  assert.doesNotMatch(await mainText(), /NaN|undefined|Infinity/);
  assert.deepEqual(errors, []);
});

test("Consumer Spend Days out: 7-day slots to a date, LFL LY, days forward, merchandise over the same days", async () => {
  await tab(page, "consumer-spend"); await page.waitForTimeout(400);
  await page.click('[data-csv="days"]'); await page.waitForTimeout(400);
  const n = s => +s.replace(/[$,]/g, "");
  const rows = () => page.$$eval("#main section:first-child tbody tr", trs => trs.map(tr => ({ cls: tr.className, td: [...tr.cells].map(x => x.textContent.trim()) })));
  // Christmas Day by default: data runs to 28 Nov 2026, so most TY days are still to come; LY is 25 Dec 2025
  assert.equal(await page.$eval("#csDoP", s => s.value), "xmas");
  assert.equal(await page.$eval("#csDoT", s => s.value), "2026-12-25");
  let r = await rows();
  assert.match(r[0].td[0], /^LFL to date · 2 of 29 days$/);
  assert.match(r[0].td[1], /Thu 25 Dec 2025$/);
  assert.ok(r.some(x => /^LY still to come · 27 days$/.test(x.td[0])));
  const slots = r.filter(x => x.cls === "sub d0" && !/^LY /.test(x.td[0])).map(x => x.td[0].split(" · ")[0].replace(/^▾ /, ""));
  assert.deepEqual(slots, ["4 weeks out (days 22–28 before)", "3 weeks out (days 15–21 before)", "2 weeks out (days 8–14 before)", "1 week out (days 1–7 before)", "On the day"]);
  assert.ok(r.filter(x => x.cls === "csnc ly").every(x => x.td[2] === "–"), "days to come have no TY");
  // Black Friday: LY is Black Friday LY (Fri 28 Nov 2025), all TY days in; slots add up to the total
  await page.selectOption("#csDoP", "bf"); await page.waitForTimeout(300);
  r = await rows();
  assert.match(r[0].td[0], /^4 weeks out to Fri 27 Nov 2026 · 29 days$/);
  assert.match(r[0].td[1], /Fri 28 Nov 2025$/);
  const days = r.filter(x => x.cls === "");
  assert.equal(days.length, 29);
  for (const x of days) assert.equal(x.td[0].slice(0, 3), x.td[1].slice(0, 3), "same event LY keeps weekdays together");
  await page.click('[data-csdoly="wk"]'); await page.waitForTimeout(300);
  assert.match((await rows())[0].td[1], /Fri 28 Nov 2025$/, "Wk/weekday LY lands on the same day here");
  await page.click('[data-csdoly="date"]');
  await page.click('[data-csdod="fwd"]'); await page.waitForTimeout(300);
  r = await rows();
  assert.match(r.find(x => x.cls === "sub d0" && !/^LY /.test(x.td[0])).td[0], /On the day · 27 Nov/);
  assert.ok(r.some(x => /1 week after \(days 1–7 after\)/.test(x.td[0])));
  // a typed date, 2 weeks: whole window in the data
  await page.fill("#csDoT", "2026-10-01"); await page.dispatchEvent("#csDoT", "change");
  await page.selectOption("#csDoN", "2"); await page.waitForTimeout(300);
  assert.equal(await page.$eval("#csDoP", s => s.value), "");
  r = await rows();
  assert.match(r[0].td[0], /^2 weeks forward from Thu 1 Oct 2026 · 15 days$/);
  const total = n(r[0].td[2]);
  assert.ok(Math.abs(r.filter(x => x.cls === "sub d0").reduce((a, x) => a + n(x.td[2]), 0) - total) <= 3);
  // merchandise over the same days: same total, TPC subtotals add up, a slot narrows it
  const m = () => page.$$eval("#csDoMerch tbody tr", trs => trs.map(tr => ({ cls: tr.className, td: [...tr.cells].map(x => x.textContent.trim()) })));
  let mr = await m();
  assert.equal(n(mr[0].td[1]), total);
  assert.ok(Math.abs(mr.filter(x => x.cls === "sub d0").reduce((a, x) => a + n(x.td[1]), 0) - total) <= 10);
  assert.ok(mr.some(x => x.cls === "csbr"), "brands under class groups");
  await page.selectOption("#csDoSlot", "1"); await page.waitForTimeout(300);
  mr = await m();
  assert.match(mr[0].td[0], /^1 week after .+ · 7 days$/);
  assert.ok(n(mr[0].td[1]) < total);
  const [d] = await Promise.all([page.waitForEvent("download"), xlsClick(page)]);
  assert.ok(isXlsx(readFileSync(await d.path())));
  await page.selectOption("#csDoP", "xmas"); await page.selectOption("#csDoN", "4"); await page.click('[data-csdod="out"]');
  await page.click('[data-csv="week"]'); await page.waitForTimeout(300);
  assert.doesNotMatch(await mainText(), /NaN|undefined|Infinity/);
  assert.deepEqual(errors, []);
});

test("Consumer Spend Merchandise view: TPC > mix > category > class group > brand, levels toggle, week and event filters", async () => {
  await tab(page, "consumer-spend"); await page.waitForTimeout(400);
  assert.deepEqual(await page.$$eval("[data-csv]", b => b.map(x => x.textContent)), ["Week / Event view", "Merchandise view", "Days out"]);
  const n = s => +s.replace(/[$,]/g, "");
  const seasonTotal = n(await page.$eval("#main tbody tr.total td:nth-child(3)", t => t.textContent));
  await page.click('[data-csv="merch"]'); await page.waitForTimeout(400);
  assert.deepEqual(await page.$$eval("[data-cslv]", b => b.map(x => x.textContent)), ["GM Department", "Remit", "TPC", "Merchandise mix", "Category", "Class group", "Brand"]);
  // GM Department and Remit are on by default; this test starts at TPC (the next one covers them)
  for (const k of ["gmd", "remit"]) await page.click(`[data-cslv="${k}"]`); await page.waitForTimeout(300);
  const rows = () => page.$$eval("#main tbody tr", trs => trs.map(tr => ({ cls: tr.className, td: [...tr.cells].map(x => x.textContent.trim()) })));
  let r = await rows();
  assert.match(r[0].td[0], /^Season to date/);
  assert.equal(n(r[0].td[1]), seasonTotal, "same season total as the Week / Event view");
  // TPCs add up to the total; brands listed only under class groups with more than one, Calvin Klein merged
  assert.ok(Math.abs(r.filter(x => x.cls === "sub d0").reduce((a, x) => a + n(x.td[1]), 0) - seasonTotal) <= 10);
  const brands = r.filter(x => x.cls === "csbr").map(x => x.td[0]);
  assert.ok(brands.includes("Calvin Klein") && !brands.some(b => /Calvin Klein (Jeans|Women)/.test(b)), brands.join("|"));
  let run = 0; const runs = []; for (const x of r) { if (x.cls === "csbr") run++; else { if (run) runs.push(run); run = 0; } } if (run) runs.push(run);
  assert.ok(runs.length && runs.every(k => k > 1), runs.join(","));
  assert.ok(r.some(x => x.cls === "" && /CLASS GROUP/.test(x.td[0])), "single-brand class groups show as the class group");
  // levels in any mix: merchandise mix and category only
  for (const k of ["tpc", "cg", "brand"]) await page.click(`[data-cslv="${k}"]`); await page.waitForTimeout(300);
  r = await rows();
  assert.deepEqual([...new Set(r.slice(1).map(x => x.cls))].sort(), ["", "sub d0"]);
  assert.ok(r.filter(x => x.cls === "sub d0").every(x => /^(MEBs|National Brand|Merchandise Concession)/.test(x.td[0])));
  // TPC and brand only
  for (const k of ["mix", "cat", "tpc", "brand"]) await page.click(`[data-cslv="${k}"]`); await page.waitForTimeout(300);
  r = await rows();
  assert.ok(r.filter(x => x.cls === "sub d0").length >= 3 && r.filter(x => x.cls === "csbr").length > 3);
  assert.ok(Math.abs(r.filter(x => x.cls === "csbr").reduce((a, x) => a + n(x.td[1]), 0) - seasonTotal) <= 30);
  // one week: smaller total, matching that week's subtotal in the Week / Event view
  await page.selectOption("#csWk", "18"); await page.waitForTimeout(300);
  const wk = n((await rows())[0].td[1]);
  assert.ok(wk > 0 && wk < seasonTotal);
  await page.click('[data-csv="week"]'); await page.waitForTimeout(300);
  const wk18 = await page.$$eval("#main tbody tr.sub", t => t.map(x => [x.cells[0].textContent, x.cells[2].textContent]).find(x => /Wk 18 ·/.test(x[0])));
  assert.equal(n(wk18[1]), wk);
  // an event: the same campaign pick drives both views
  await page.click('[data-csv="merch"]'); await page.selectOption("#csWk", "0");
  const opts = await page.$$eval("#csCamp option", o => o.map(x => x.value));
  await page.selectOption("#csCamp", opts[1]); await page.waitForTimeout(300);
  assert.match((await rows())[0].td[0], /^Campaign to date/);
  const [d] = await Promise.all([page.waitForEvent("download"), xlsClick(page)]);
  assert.ok(isXlsx(readFileSync(await d.path())));
  await page.selectOption("#csCamp", "-1");
  for (const k of ["mix", "cat", "cg"]) await page.click(`[data-cslv="${k}"]`);
  await page.click('[data-csv="week"]'); await page.waitForTimeout(300);
  assert.doesNotMatch(await mainText(), /NaN|undefined|Infinity/);
  assert.deepEqual(errors, []);
});

test("Consumer Spend Merchandise view: GM Department and Remit above TPC, no repeat where they match; days picker", async () => {
  await tab(page, "consumer-spend"); await page.click('[data-csv="merch"]'); await page.waitForTimeout(300);
  const n = s => +s.replace(/[$,]/g, "");
  const rows = () => page.$$eval("#main tbody tr", trs => trs.map(tr => ({ cls: tr.className, pad: parseInt(tr.cells[0].style.paddingLeft) || 0, td: [...tr.cells].map(x => x.textContent.trim()) })));
  // GM Department > Remit > TPC only
  for (const k of ["gmd", "remit", "mix", "cat", "cg", "brand"]) await page.click(`[data-cslv="${k}"]`); await page.waitForTimeout(300);
  assert.deepEqual(await page.$$eval("[data-cslv][aria-pressed=true]", b => b.map(x => x.dataset.cslv)), ["gmd", "remit", "tpc"]);
  let r = await rows(); const total = n(r[0].td[1]);
  const gmds = r.filter(x => x.cls === "sub d0");
  assert.ok(gmds.some(x => /^Apparel/.test(x.td[0])), gmds.map(x => x.td[0]).join("|"));
  assert.ok(Math.abs(gmds.reduce((a, x) => a + n(x.td[1]), 0) - total) <= 10, "GM Departments add up to the total");
  // remits under Apparel: Remit A/B/C as subtotals; the "Apparel" remit isn't a line of its own, its TPCs sit at remit depth
  const ap = r.findIndex(x => /^Apparel/.test(x.td[0])), end = r.findIndex((x, i) => i > ap && x.cls === "sub d0");
  const under = r.slice(ap + 1, end < 0 ? undefined : end);
  assert.ok(under.some(x => x.cls === "sub d1" && /^Remit A/.test(x.td[0])));
  assert.ok(!under.some(x => x.cls === "sub d1" && /^Apparel/.test(x.td[0])), "no Apparel remit line under Apparel");
  const d1pad = under.find(x => x.cls === "sub d1").pad;
  assert.ok(under.some(x => x.cls === "" && x.pad === d1pad), "the matching remit's TPCs sit straight under the GM Department");
  assert.ok(Math.abs(under.filter(x => x.pad === d1pad).reduce((a, x) => a + n(x.td[1]), 0) - n(r[ap].td[1])) <= 10, "nothing lost or counted twice");
  // days of a week: buttons show once a week is picked; any mix of days can be ticked, and they add up to the week
  assert.equal(await page.$("#csDays"), null);
  await page.selectOption("#csWk", "17"); await page.waitForTimeout(300);
  const wk = n((await rows())[0].td[1]);
  const days = await page.$$eval("[data-csday]", o => o.map(x => [x.dataset.csday, x.textContent, x.title]));
  assert.equal(days.length, 8, days.join("|")); assert.match(days[1][1], /^Sun /); assert.match(days[1][2], / vs LY Sun /);
  const one = [];
  for (const [v] of days.slice(1)) { await page.click(`[data-csday="${v}"]`); await page.waitForTimeout(150); one.push(n((await rows())[0].td[1])); await page.click(`[data-csday="${v}"]`); await page.waitForTimeout(150); }
  assert.ok(Math.abs(one.reduce((a, x) => a + x, 0) - wk) <= 10, `days ${one} vs week ${wk}`);
  // Wednesday and Thursday together
  await page.click(`[data-csday="${days[4][0]}"]`); await page.click(`[data-csday="${days[5][0]}"]`); await page.waitForTimeout(200);
  assert.deepEqual(await page.$$eval("[data-csday][aria-pressed=true]", b => b.map(x => x.textContent.slice(0, 3))), ["Wed", "Thu"]);
  assert.ok(Math.abs(n((await rows())[0].td[1]) - one[3] - one[4]) <= 2);
  assert.match((await rows())[0].td[0], /^Wed & Thu · 2 days/);
  assert.match(await page.$eval("#main h2", h => h.textContent), /Wk 17 · Wed & Thu/);
  const [d] = await Promise.all([page.waitForEvent("download"), xlsClick(page)]);
  assert.ok(isXlsx(readFileSync(await d.path())));
  // Whole week clears the days
  await page.click('[data-csday="0"]'); await page.waitForTimeout(200);
  assert.equal(n((await rows())[0].td[1]), wk);
  await page.selectOption("#csWk", "0"); await page.waitForTimeout(300);
  assert.equal(await page.$("#csDays"), null);
  for (const k of ["mix", "cat", "cg", "brand"]) await page.click(`[data-cslv="${k}"]`);
  await page.click('[data-csv="week"]'); await page.waitForTimeout(300);
  assert.doesNotMatch(await mainText(), /NaN|undefined|Infinity/);
  assert.deepEqual(errors, []);
});

test("Marketing calendar: campaign bars by TPC, drill to businesses, offer detail", async () => {
  await tab(page, "marketing-calendar"); await page.waitForTimeout(500);
  const heads = () => page.$$eval(".mkh", h => h.map(x => x.textContent.trim()));
  let h = await heads();
  assert.equal(h[0], "Week / day");
  assert.ok(h.some(x => /^B40 /.test(x)) && !h.some(x => /^Unm/.test(x)), h.join("|"));
  // days down the page, Sunday-first weeks
  const days = await page.$$eval(".mkd", d => d.map(x => x.textContent));
  assert.equal(days.length, 26 * 7); assert.match(days[0], /^Wk 1 Sun /); assert.match(days[7], /^Wk 2 Sun /);
  // season-long programmes are off by default; ticking them adds bars
  const n0 = await page.$$eval(".mkbar[data-mk]", b => b.length);
  assert.ok(n0 > 0);
  await page.check("#mkAlways"); await page.waitForTimeout(300);
  assert.ok(await page.$$eval(".mkbar[data-mk]", b => b.length) >= n0);
  // each bar carries the campaign and its offer count; clicking lists its offers
  assert.match(await page.$eval(".mkbar[data-mk]", b => b.textContent), /\d+ offers?/);
  await page.click(".mkbar[data-mk]"); await page.waitForSelector(".modal table.mkoff");
  assert.ok(await page.$$eval(".modal table.mkoff tbody tr", r => r.length) >= 1);
  await page.click("#mkClose");
  // drill to one TPC's businesses and back
  const b40 = await page.$('[data-mktpc="B40"]') || await page.$("[data-mktpc]");
  await b40.click(); await page.waitForTimeout(300);
  assert.match(await mainText(), /Marketing calendar · \S+ · /);
  // pick a business: only its offers (and TPC-wide ones); consumer spend stays at TPC level
  const csBefore = await page.$$eval(".mkcsr", r => r.map(x => x.textContent).join("|"));
  const bus = await page.$("[data-mkbus]");
  if (bus) {
    const bname = (await bus.textContent()).replace(" ›", "").trim();
    await bus.click(); await page.waitForTimeout(300);
    h = await heads();
    assert.ok(h.filter(x => !/^(Week \/ day|Consumer spend)/.test(x)).every(x => x.startsWith(bname) || /^Entire TPC/i.test(x)), h.join("|"));
    assert.equal(await page.$$eval(".mkcsr", r => r.map(x => x.textContent).join("|")), csBefore);
    await page.click("#mkBusBack"); await page.waitForTimeout(300);
  }
  await page.click("#mkBack"); await page.waitForTimeout(300);
  await page.click('[data-mks="0"]'); await page.waitForTimeout(300);
  assert.ok(await page.$$eval(".mkbar[data-mk]", b => b.length) > 0, "LY season");
  // TY and LY side by side, matched on retail week and weekday
  await page.click('[data-mks="2"]'); await page.waitForTimeout(300);
  assert.ok(await page.$$eval(".mkbar.ly[data-mk]", b => b.length) > 0 && await page.$$eval(".mkbar[data-mk]:not(.ly)", b => b.length) > 0);
  assert.ok((await page.$$eval(".mksub span", s => s.map(x => x.textContent))).some(t => /\(LY\)/.test(t)));
  assert.match(await page.$eval(".mkd", d => d.textContent), /^Wk 1 Sun .+ · LY /);
  // hovering a bar lists every offer loaded for it
  const bar = await page.$(".mkbar[data-mk]"); await bar.hover(); await page.waitForTimeout(150);
  const tipN = await page.$$eval(".mktip li", l => l.length), barN = +(await bar.textContent()).match(/(\d+) offers?/)[1];
  assert.equal(tipN, barN);
  await page.mouse.move(0, 0);
  await page.click('[data-mks="1"]'); await page.uncheck("#mkAlways"); await page.waitForTimeout(300);
  const [d] = await Promise.all([page.waitForEvent("download"), xlsClick(page)]);
  assert.ok(isXlsx(readFileSync(await d.path())));
  assert.doesNotMatch(await mainText(), /NaN|undefined/);
  assert.deepEqual(errors, []);
});

test("Marketing calendar week view: days across, events down, opens on the coming week, any week, TY vs LY", async () => {
  await tab(page, "marketing-calendar"); await page.waitForTimeout(500);
  await tap(page, '[data-mktab="week"]'); await page.waitForTimeout(400);
  // the build reports Summer Week 18, so the coming week is Wk 19; TY vs LY by default
  assert.match(await page.$eval("#main h2", h => h.textContent), /Wk 19 .+ vs /);
  assert.equal(await page.$eval("#mkWkSel", s => s.value), "19");
  const days = await page.$$eval(".mkwh:not(.mkwc0)", d => d.map(x => x.textContent));
  assert.equal(days.length, 7); assert.match(days[0], /^Sun /); assert.match(days[6], /^Sat .*LY /);
  assert.ok(await page.$$eval(".mkwl.ly", l => l.length) > 0, "LY rows");
  // pick another week: bars in the same colours, hover lists every offer, click opens the table
  await page.selectOption("#mkWkSel", "10"); await page.waitForTimeout(300);
  assert.match(await page.$eval("#main h2", h => h.textContent), /Wk 10 /);
  const bars = await page.$$(".mkwb[data-mk]"); assert.ok(bars.length > 0);
  assert.ok(await page.$$eval(".mkwb.ly[data-mk]", b => b.length) > 0 && await page.$$eval(".mkwb[data-mk]:not(.ly)", b => b.length) > 0);
  await bars[0].hover(); await page.waitForTimeout(150);
  assert.equal(await page.$$eval(".mktip li", l => l.length), +(await bars[0].textContent()).match(/(\d+) offers?/)[1]);
  await page.mouse.move(0, 0);
  await bars[0].click(); await page.waitForSelector(".modal table.mkoff"); await page.click("#mkClose");
  await tap(page, "#mkWkNext"); await page.waitForTimeout(200);
  assert.equal(await page.$eval("#mkWkSel", s => s.value), "11");
  await tap(page, "#mkWkNow"); await page.waitForTimeout(200);
  assert.equal(await page.$eval("#mkWkSel", s => s.value), "19");
  // Total company: one group
  await tap(page, '[data-mkv="total"]'); await page.waitForTimeout(300);
  assert.deepEqual(await page.$$eval(".mkwg", g => g.map(x => x.textContent.trim())), ["Total company"]);
  await tap(page, '[data-mkv="tpc"]');
  const [d] = await Promise.all([page.waitForEvent("download"), xlsClick(page)]);
  assert.ok(isXlsx(readFileSync(await d.path())));
  assert.doesNotMatch(await mainText(), /NaN|undefined/);
  await tap(page, '[data-mktab="season"]'); await tap(page, '[data-mks="1"]'); await page.waitForTimeout(300);
  assert.equal(await page.$$eval(".mkd", d => d.length), 26 * 7);
  assert.deepEqual(errors, []);
});

test("Marketing calendar Total company: every TPC in one column, same offers, TPC filter applies", async () => {
  await tab(page, "marketing-calendar"); await page.waitForTimeout(500);
  const offers = () => page.$$eval(".mkbar[data-mk] .mkn", b => b.reduce((t, x) => t + parseInt(x.textContent), 0));
  const heads = () => page.$$eval(".mkhead .mkh:not(.mkg):not(.mkcsh)", h => h.map(x => x.textContent.replace(/›/, "").trim()).filter(Boolean));
  const byTpc = await offers(), nBars = await page.$$eval(".mkbar[data-mk]", b => b.length);
  assert.ok((await heads()).length > 2 && byTpc > 0);
  await page.click('[data-mkv="total"]'); await page.waitForTimeout(400);
  assert.ok((await heads()).every(h => h.startsWith("Total company")), (await heads()).join("|"));
  assert.match(await page.$eval("#main h2", h => h.textContent), /· Total company/);
  assert.equal(await offers(), byTpc, "the same offers, combined");
  assert.ok(await page.$$eval(".mkbar[data-mk]", b => b.length) <= nBars, "events shared by TPCs join into one bar");
  assert.equal(await page.$$eval("[data-mktpc]", b => b.length), 0, "no TPC drill-down on the combined column");
  // a bar's offers list which TPC each is from
  await page.click(".mkbar[data-mk]"); await page.waitForSelector(".modal");
  assert.ok((await page.$$eval(".modal thead th", t => t.map(x => x.textContent))).includes("TPC"));
  await page.click("#mkClose");
  // the TPC filter narrows the total
  await page.click('.fbtn[data-f="tpc"]'); await page.waitForSelector("#popList li");
  await page.hover("#popList li:nth-child(1)"); await page.click("#popList li:nth-child(1) .only"); await page.keyboard.press("Escape"); await page.waitForTimeout(400);
  const one = await offers(); assert.ok(one > 0 && one < byTpc, `${one} vs ${byTpc}`);
  await page.click('.fbtn[data-f="tpc"]'); await page.waitForSelector("#popAll"); await page.click("#popAll"); await page.keyboard.press("Escape"); await page.waitForTimeout(300);
  await page.click('[data-mkv="tpc"]'); await page.waitForTimeout(400);
  assert.equal(await offers(), byTpc); assert.ok((await heads()).length > 2);
  assert.deepEqual(errors, []);
});

test("Marketing calendar: depth key, consumer spend by day opening to B&M and online, no class group filter on this tab only", async () => {
  await tab(page, "marketing-calendar"); await page.waitForTimeout(500);
  // six event colours and three depth tones in the key; every bar has a colour family, and a badge when it has a % off
  assert.equal(await page.$$eval(".mkkey .mkbar", k => k.length), 9);
  const fams = await page.$$eval(".mkbar[data-mk]", b => b.map(x => [x.dataset.fam, x.querySelector(".mkl b").textContent]));
  assert.ok(fams.every(([f]) => f), "family on every bar");
  for (const [f, n] of fams) {
    if (/black friday|cyber/i.test(n)) assert.equal(f, "blk", n);
    else if (/wardrobe wins|brands we love/i.test(n)) assert.equal(f, "red", n);
    else if (/super weekend/i.test(n)) assert.equal(f, "lil", n);
  }
  // the badge is the range of % off across the bar's offers (one figure when they all match)
  // and every bar shows its offer count on its own badge
  const pc = await page.$$eval(".mkbar[data-mk]", b => b.map(x => [x.querySelector(".mkpct") ? x.querySelector(".mkpct").textContent : null, x.querySelector(".mkn").textContent]));
  assert.ok(pc.some(([p]) => p), "some badges");
  for (const [p, nn] of pc) { assert.match(nn, /^\d+ offers?$/); if (p) { assert.match(p, /^\d+(–\d+)?%$/); const [lo, hi] = p.split("–").map(parseFloat); if (hi) assert.ok(lo < hi, p); } }
  // today's band: Melbourne date, on its own row when it falls in the season
  const tops = await page.$$eval(".mknow", e => e.map(x => parseFloat(x.style.top)));
  assert.ok(tops.length <= 1);
  if (tops.length) {
    const mel = new Intl.DateTimeFormat("en-AU", { timeZone: "Australia/Melbourne", weekday: "short", day: "numeric" }).formatToParts(new Date());
    const wd = mel.find(p => p.type === "weekday").value, dd = mel.find(p => p.type === "day").value;
    const row = await page.$$eval(".mkd", (d, t) => d.find(x => parseFloat(x.style.top) === t).textContent, tops[0]);
    assert.ok(row.includes(`${wd} ${dd} `), `${row} vs ${wd} ${dd}`);
  }
  // bars come from the event description, headed by the overall campaign; the export carries both
  const evs = await page.$$eval(".mkbar[data-mk]", b => b.map(x => [x.querySelector(".mkl b").textContent, x.querySelector(".mkl em") ? x.querySelector(".mkl em").textContent : null]));
  assert.ok(evs.every(([c, e]) => /^(Instore Tactical|Brand Event|Catalogue)$/.test(c) && /^(3-Day|Duration) Offers$/.test(e)), JSON.stringify(evs.slice(0, 3)));
  // M-One badge when any of the bar's offers reads MYER one
  const m1 = await page.$$eval(".mkbar[data-mk]", b => b.map(x => !!x.querySelector(".mk1")));
  assert.ok(m1.some(Boolean) && !m1.every(Boolean), "M-One on some bars only");
  // the promo file has no class groups: that filter is gone from this tab only, Promotions keeps it
  const fl = await page.$$eval("#filters .fbtn", b => b.map(x => x.textContent));
  assert.ok(fl.some(x => /^TPC/.test(x)) && !fl.some(x => /^Class group/.test(x)), fl.join("|"));
  // consumer spend: spend and vs LY by day; opened adds B&M, online and online share
  let sub = await page.$$eval(".mkcsh .mksub span", s => s.map(x => x.textContent));
  assert.deepEqual(sub, ["Spend", "vs LY"]);
  await page.click("[data-mkcsx]"); await page.waitForTimeout(300);
  sub = await page.$$eval(".mkcsh .mksub span", s => s.map(x => x.textContent));
  assert.deepEqual(sub, ["Spend", "vs LY", "B&M", "Online", "Online %"]);
  const r = await page.$$eval(".mkcsr", e => e.map(x => [...x.querySelectorAll(":scope > span")].map(s => s.textContent)));
  assert.ok(r.length > 7);
  const num = s => { const m = s.match(/([\d.]+)([mk]?)/); return +m[1] * (m[2] === "m" ? 1e6 : m[2] === "k" ? 1e3 : 1); };
  const [cs, , bm, on, sh] = r[0];
  assert.ok(Math.abs(num(bm) + num(on) - num(cs)) / num(cs) < 0.05, r[0].join("|"));
  assert.ok(Math.abs(parseFloat(sh) / 100 - num(on) / num(cs)) < 0.02, r[0].join("|"));
  assert.match(await page.$eval(".mkcsr", e => e.title), /Online share/);
  // side by side: TY spend leads the TY columns, LY spend leads the LY columns, and one button opens both
  await page.click('[data-mks="2"]'); await page.waitForTimeout(300);
  assert.deepEqual(await page.$$eval(".mkcsh button", b => b.map(x => x.textContent.trim())), ["TY consumer spend ‹", "LY consumer spend ‹"]);
  assert.deepEqual(await page.$$eval(".mkcsh.ly .mksub span", s => s.map(x => x.textContent)), ["Spend", "B&M", "Online", "Online %"]);
  const order = await page.$$eval(".mkcols > div", d => d.map(x => x.classList.contains("mkcs") ? (x.classList.contains("ly") ? "LYCS" : "TYCS") : x.classList.contains("ly") ? "LY" : "TY").join(" "));
  assert.match(order, /^TYCS( TY)+ LYCS( LY)+$/);
  await page.click('.mkcsh.ly [data-mkcsx]'); await page.waitForTimeout(200);
  assert.equal(await page.$$eval(".mkcsh .mksub span", s => s.length), 3);
  await page.click('[data-mks="1"]'); await page.waitForTimeout(200);
  for (const t of ["promotions", "merchandise"]) {
    await tab(page, t); await page.waitForTimeout(300);
    assert.ok((await page.$$eval("#filters .fbtn", b => b.map(x => x.textContent))).some(x => /^Class group/.test(x)), t);
  }
  assert.deepEqual(errors, []);
});

test("Marketing calendar: Summer / Winter toggle, this financial year vs last, opening on today's season", async () => {
  await tab(page, "marketing-calendar"); await page.waitForTimeout(500);
  // both halves are offered (the fixtures have SH26, WH26 and SH27; WH25 is two financial years back and dropped)
  assert.deepEqual(await page.$$eval("[data-mkh]", b => b.map(x => x.textContent)), ["Summer", "Winter"]);
  const segs = () => page.$$eval("[data-mks]", b => b.map(x => x.textContent));
  const pick = async h => { await page.click(`[data-mkh="${h}"]`); await page.waitForTimeout(300); };
  await pick("Summer");
  assert.deepEqual(await segs(), ["SH27", "SH26", "SH27 vs SH26"]);
  const camps = () => page.$$eval(".mkbar[data-mk] .mkl b", b => [...new Set(b.map(x => x.textContent))]);
  assert.ok((await camps()).every(c => /^(Instore Tactical|Brand Event|Catalogue)$/.test(c)), "summer offers only");
  // Winter: this financial year's winter (WH27) isn't in the file yet, so TY is laid out from the season dates and empty;
  // LY is WH26, on the same retail week and weekday
  await pick("Winter");
  assert.equal(await page.$eval('[data-mkh="Winter"]', b => b.getAttribute("aria-pressed")), "true");
  assert.deepEqual(await segs(), ["WH27", "WH26", "WH27 vs WH26"]);
  assert.match(await mainText(), /Marketing calendar · WH27/);
  assert.equal(await page.$$eval(".mkbar[data-mk]", b => b.length), 0);
  assert.match(await mainText(), /no WH27 offers yet/);
  assert.match(await page.$eval(".mkd", d => d.textContent), /^Wk 1 Sun 24 Jan/);
  await page.click('[data-mks="0"]'); await page.waitForTimeout(300);
  assert.ok((await camps()).every(c => /^(Winter Warmers|Mid Season Sale|Stocktake Sale)$/.test(c)) && (await camps()).length, "winter offers only");
  // winter event descriptions ("WH26 Wk01 SUN - Mid Season Sale - 7-Day Offers") read as the event name, like summer's
  assert.ok((await page.$$eval(".mkbar[data-mk] .mkl em", e => e.map(x => x.textContent))).every(t => /^(7-Day|Duration) Offers$/.test(t)));
  assert.match(await page.$eval(".mkd", d => d.textContent), /^Wk 1 Sun 25 Jan/);
  await page.click('[data-mks="2"]'); await page.waitForTimeout(300);
  assert.ok(await page.$$eval(".mkbar.ly[data-mk]", b => b.length) > 0);
  assert.match(await page.$eval(".mkd", d => d.textContent), /^Wk 1 Sun 24 Jan · LY 25 Jan/);
  // the export names the season of each bar
  const [d] = await Promise.all([page.waitForEvent("download"), xlsClick(page)]);
  assert.ok(isXlsx(readFileSync(await d.path())));
  assert.doesNotMatch(await mainText(), /NaN|undefined|Infinity/);
  await page.click('[data-mks="1"]'); await pick("Summer");
  assert.deepEqual(errors, []);
});

test("Marketing calendar opens on the season today falls in (Melbourne / Sydney date)", async () => {
  for (const [now, half, first] of [["2026-12-09T10:00:00+11:00", "Summer", /^Wk 1 Sun 26 Jul/], ["2027-03-10T10:00:00+11:00", "Winter", /^Wk 1 Sun 24 Jan/],
    ["2027-01-24T00:30:00+11:00", "Winter", /^Wk 1 Sun 24 Jan/], ["2027-01-23T23:30:00+11:00", "Summer", /^Wk 1 Sun 26 Jul/]]) {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 1000 } }), p = await ctx.newPage(), errs = [];
    p.on("pageerror", e => errs.push(e.message));
    await p.clock.install({ time: new Date(now) });
    await p.goto(`file://${process.cwd()}/${OUT}/plain.html`);
    await p.waitForSelector("#email", { timeout: 60000 });
    await tab(p, "marketing-calendar"); await p.waitForTimeout(500);
    assert.equal(await p.$eval('[data-mkh][aria-pressed="true"]', b => b.textContent), half, now);
    assert.match(await p.$eval(".mkd", d => d.textContent), first, now);
    assert.deepEqual(errs, []);
    await ctx.close();
  }
});

test("Forward look: projected cover against a target band, with flags, export and a summary headline", async () => {
  await tab(page, "forward"); await page.waitForTimeout(500);
  const txt = await mainText();
  assert.match(txt, /Forward look · next 6 weeks/);
  assert.match(txt, /Heading for a stock-out/i); assert.match(txt, /Projected cover/); assert.match(txt, /Against 6–16 wks/);
  const fh = await page.$$eval("#main thead tr.c th", t => t.map(x => x.textContent.trim()));
  assert.deepEqual(fh.slice(fh.indexOf("Planned sales"), fh.indexOf("Planned sales") + 3), ["Planned sales", "Sales at trend", "Planned intake"]);
  assert.ok(fh.includes("Cover ex in transit") && fh.includes("Cover incl. in transit"), fh.join("|"));
  assert.doesNotMatch(txt, /NaN|undefined|Infinity/);
  // the trend window matches the look-ahead; cover is on the next 13 weeks; rows with no forward sales are left out
  assert.ok(fh.includes("L6 trend vs LY"), fh.join("|"));
  assert.match(txt, /following 13 weeks/);
  const ip = fh.indexOf("Planned sales"), noFwd = await page.$$eval("#main tbody tr:not(.total)", (trs, i) => trs.filter(tr => {
    const td = tr.querySelectorAll("td"), z = x => !x || /^[–0$.,\s-]*$/.test(x.textContent.trim());
    return z(td[i]) && z(td[i + 1]);
  }).length, ip);
  assert.equal(noFwd, 0);
  const flags = await page.$$eval("#main tbody td.txt", t => t.map(x => x.textContent).filter(s => /In band|Below band|Overstocked|Stock-out/.test(s)));
  assert.ok(flags.length > 3, flags.join(","));
  // a tighter band flags more rows; 4 weeks shortens the horizon
  const count = () => page.$$eval("#main tbody td.txt", t => t.filter(x => /Below band|Overstocked|Stock-out/.test(x.textContent)).length);
  const before = await count();
  await page.fill("#fwdLo", "15"); await page.dispatchEvent("#fwdLo", "change"); await page.waitForTimeout(300);
  await page.fill("#fwdHi", "16"); await page.dispatchEvent("#fwdHi", "change"); await page.waitForTimeout(300);
  assert.ok(await count() >= before);
  await page.click('[data-fwdh="4"]'); await page.waitForTimeout(300);
  assert.match(await mainText(), /next 4 weeks/);
  assert.ok((await page.$$eval("#main thead tr.c th", t => t.map(x => x.textContent.trim()))).includes("L4 trend vs LY"));
  const [d] = await Promise.all([page.waitForEvent("download"), xlsClick(page)]);
  assert.ok(isXlsx(readFileSync(await d.path())));
  await page.click('[data-fwdh="6"]'); await page.fill("#fwdLo", "6"); await page.dispatchEvent("#fwdLo", "change"); await page.waitForTimeout(300);
  await tab(page, "summary"); await page.waitForTimeout(500);
  assert.match(await mainText(), /Forward look to \S+ wk \d+, categories at the current trend:/);
  assert.deepEqual(errors, []);
});

test("Excel export name: Weekly Trade WkNN_tab_TPC_mix_category", async () => {
  const pick = async (key, nth) => {
    await page.click(`.fbtn[data-f="${key}"]`); await page.waitForSelector("#popList li");
    await page.hover(`#popList li:nth-child(${nth})`); const v = await page.$eval(`#popList li:nth-child(${nth}) .only`, b => b.dataset.only);
    await page.click(`#popList li:nth-child(${nth}) .only`); await page.keyboard.press("Escape"); await page.waitForTimeout(300); return v;
  };
  const clean = s => s.replace(/[\\/:*?"<>|_]+/g, " ").replace(/\s+/g, " ").trim();
  await tab(page, "category"); await page.waitForTimeout(300);
  const tpc = await pick("tpc", 1), mix = await pick("mix", 1), cat = await pick("cat", 1);
  const [d] = await Promise.all([page.waitForEvent("download"), xlsClick(page)]);
  assert.equal(d.suggestedFilename(), `Weekly Trade Wk18_Category report_${clean(tpc)}_${clean(mix)}_${clean(cat)}.xlsx`);
  await page.click("#resetAll"); await page.waitForTimeout(300);
});

test("Excel exports style the label column like the rest of its row (fill, border, bold) on every page", async () => {
  const pages = await page.$$eval("#tabs a", as => as.map(a => a.getAttribute("href").slice(1)));
  let checked = 0;
  for (const id of pages) {
    await tab(page, id); await page.waitForTimeout(300);
    // the summary's alert rows colour the severity cell on purpose; the KPI check's grey labels are its sheet's own format
    if (id === "summary" || id === "kpi-check" || !(await page.$("#xls"))) continue;
    const [d] = await Promise.all([page.waitForEvent("download"), xlsClick(page)]);
    const s = readFileSync(await d.path()).toString("latin1");
    const xfs = [...s.slice(s.indexOf("<cellXfs")).matchAll(/<xf [^>]*fontId="(\d+)" fillId="(\d+)" borderId="(\d+)"/g)].map(m => m.slice(1, 4).join("/"));
    const sheet = s.slice(s.indexOf("<sheetData>"), s.indexOf("</sheetData>"));
    for (const row of sheet.match(/<row [^>]*>.*?<\/row>/g) || []) {
      const st = [...row.matchAll(/<c r="([A-Z]+)\d+" s="(\d+)"/g)].map(m => [m[1], xfs[+m[2]]]);
      if (st.length < 3 || st[0][0] !== "A" || st[1][0] !== "B") continue;
      assert.equal(st[0][1].split("/")[1], st[1][1].split("/")[1], `${id}: label fill differs from its row`);
      checked++;
    }
    assert.doesNotMatch(sheet, /<t xml:space="preserve"> /, `${id}: a label keeps its leading spaces instead of an indent`);
  }
  assert.ok(checked > 100, `only ${checked} rows checked`);
  // WSSI: actualised weeks are shaded and the period rows styled, as on screen
  await tab(page, "wssi"); await page.waitForTimeout(300);
  const [d] = await Promise.all([page.waitForEvent("download"), xlsClick(page)]);
  const s = readFileSync(await d.path()).toString("latin1");
  assert.match(s, /<i\/>/); assert.match(s, /FFF3F5F6/);
});

test("executive email builds with sections in the agreed order", async () => {
  await tab(page, "summary");
  await page.click("#email");
  await page.waitForSelector(".modal .mbody img");
  const imgs = await page.$$eval(".modal .mbody img", is => is.length);
  const txt = await page.$eval(".modal .mbody", m => m.innerText);
  assert.ok(imgs >= 6, `only ${imgs} images`);
  // at total level the topline is one Sales and GP table (TY, variance to LY, CP and budget); no weekly chart
  const topImgs = () => page.$$eval('.modal .mbody img[alt="Topline performance to forecast"]', is => is.length);
  assert.equal(await topImgs(), 1);
  assert.match(txt, /By merchandise mix: National Brands .+ to CP, .+ to budget/);
  assert.doesNotMatch(txt, /week by week|by region \(week\)/);
  const order = ["Topline performance", "Top 10 brands", "Top 10 product types", "ASR", "Locations", "Aged inventory"].map(s => txt.indexOf(s));
  assert.ok(order.every(i => i >= 0), "a section is missing: " + order);
  assert.deepEqual([...order].sort((a, b) => a - b), order, "sections out of order");
  assert.doesNotMatch(txt, /\bNaN\b|undefined/);
  // ASR: out of stock by quintile (TY vs LY) and by region from the ASR Overview, no style level detail
  assert.equal(await page.$$eval('.modal .mbody img[alt="ASR out of stocks"]', is => is.length), 2, "quintile and region tables");
  assert.match(txt, /ASR out of stocks are [\d.]+% \(.+ sku\/locs\) against [\d.]+% LY/);
  assert.match(txt, /By quintile, |Every quintile is within/); assert.match(txt, /By region, /);
  assert.doesNotMatch(txt, /selling ahead of forecast|weeks cover, .+ excess|Biggest: |Largest: /);
  // top 10 brands and product types: stock at cost vs LY
  assert.match(txt, /Stock in the top 10 is \$[\d.]+[km]? at cost, [-+][\d.]+% vs LY/);
  await page.click("#emClose");
  assert.deepEqual(errors, []);
});

test("Remit from the Class Group Index: a filter, and a Rows by view on Merchandise, Category report, Swing, Aged health, Brand, Product type and NCV; a Remit filter on the summary", async () => {
  await tab(page, "merchandise"); await page.waitForTimeout(400);
  await page.click('.fbtn[data-f="remit"]'); await page.waitForSelector("#popList li");
  const opts = await page.$$eval("#popList li", l => l.map(x => x.textContent));
  assert.ok(opts.some(o => o.includes("Remit A")) && opts.some(o => o.includes("Unmapped")), opts.join(" / "));
  await page.keyboard.press("Escape"); await page.waitForTimeout(200);
  for (const id of ["merchandise", "category", "swing", "aged-health", "brand", "product-type", "ncv"]) {
    await tab(page, id); await page.waitForTimeout(400);
    const b = await page.$('[data-view="remit"]'); assert.ok(b, `no Remit view on ${id}`);
    await b.click(); await page.waitForTimeout(400);
    const rows = await page.$$eval("#main table tbody tr:not(.total):not(.zr) td.first", t => t.map(x => x.textContent.trim()));
    assert.ok(rows.some(r => /Remit [ABC]/.test(r)), `${id}: ${rows.slice(0, 5).join(" / ")}`);
    assert.doesNotMatch(await page.$eval("#main", e => e.innerText), /NaN|undefined/);
    await page.click('[data-view]'); await page.waitForTimeout(200);
  }
  await tab(page, "top-styles"); await page.waitForTimeout(400);
  // Top styles: Supplier in place of Remit, Supplier colour before Colour, unit cost and current RRP after Colour
  { const h = await page.$$eval("#main thead tr.c th", t => t.map(x => x.textContent.trim()));
    assert.ok(!h.includes("Remit") && h.includes("Supplier"), h.join("|"));
    assert.equal(h.indexOf("Supplier colour") + 1, h.indexOf("Colour"));
    // unit cost and current RRP sit after Colour, before the sales units
    assert.deepEqual(h.slice(h.indexOf("Colour"), h.indexOf("Colour") + 3), ["Colour", "Unit Cost $", "Current RRP $"]);
    assert.ok(h.indexOf("Current RRP $") < h.indexOf("Sell-thru"));
    const r = await page.$$eval("#main tbody tr:not(.total)", (trs, ix) => { const tr = trs.find(t => t.cells[ix[0]].textContent !== "0"); return ix.map(i => tr.cells[i].textContent); },
      ["SOH cost", "SOH $", "SOH units", "Unit Cost $", "Current RRP $"].map(x => h.indexOf(x) + 0));
    const n = s => +s.replace(/[$,]/g, "");
    // cells: shown in $000 or $, so check the ratio to the units rather than exact cents
    assert.match(r[3], /^\$[\d,]+\.\d\d$/); assert.match(r[4], /^\$[\d,]+\.\d\d$/);
    assert.ok(n(r[4]) > n(r[3]), "retail above cost"); }
  await tab(page, "summary"); await page.waitForTimeout(300);
  assert.ok(!(await page.$$eval("#main h2", h => h.map(x => x.textContent))).includes("Remit performance"));
  assert.ok(await page.$('.fbtn[data-f="remit"]'), "Remit is a merchandise filter on the summary");
  // remit performance in the headlines and the email: vs LY, and vs forecast or budget per the toggle
  const hl = () => page.$$eval(".hl li", l => l.map(x => x.textContent).find(t => t.startsWith("Remit performance")) || "");
  assert.match(await hl(), /^Remit performance this week: .+ to LY and [-+\d.%]+ to forecast \(STD .+ to forecast\)/);
  await page.click('[data-svs="bd"]'); await page.waitForTimeout(400);
  assert.match(await hl(), /to budget/); assert.doesNotMatch(await hl(), /to forecast/);
  await page.click("#email"); await page.waitForSelector(".modal .mbody img");
  assert.match(await page.$eval(".modal .mbody", m => m.innerText), /Remit performance this week: .+ to budget/);
  await page.click("#emClose");
  await page.click('[data-svs="cp"]'); await page.waitForTimeout(400);
  assert.deepEqual(errors, []);
});

test("executive email drills to class groups when one category is selected", async () => {
  await tab(page, "summary"); await page.waitForTimeout(300);
  await page.click('.fbtn[data-f="cat"]'); await page.waitForSelector("#popList li");
  await page.hover("#popList li:nth-child(1)");
  const cat = await page.$eval("#popList li:nth-child(1) .only", b => b.dataset.only);
  await page.click("#popList li:nth-child(1) .only"); await page.keyboard.press("Escape"); await page.waitForTimeout(500);
  await page.click("#email"); await page.waitForSelector(".modal .mbody img");
  const txt = await page.$eval(".modal .mbody", m => m.innerText);
  assert.ok(txt.includes(`Topline: ${cat} total`), "topline is for the one category");
  assert.equal(await page.$$eval('.modal .mbody img[alt="Topline performance to forecast"]', is => is.length), 2, "one category keeps both tables");
  assert.doesNotMatch(txt, /All (categories|TPCs)/);
  assert.doesNotMatch(txt, /\bNaN\b|undefined/);
  await page.click("#emClose");
  await page.click('.fbtn[data-f="cat"]'); await page.waitForSelector("#popAll"); await page.click("#popAll"); await page.keyboard.press("Escape"); await page.waitForTimeout(300);
  assert.deepEqual(errors, []);
});

test("split build: style data loads from its own file when a style tab opens, plain and password-protected", async () => {
  const root = join(process.cwd(), OUT); let styleHits = 0;
  const srv = createServer((q, r) => {
    const u = decodeURIComponent(q.url.split("?")[0]); if (u.endsWith("styles.bin")) styleHits++;
    try { r.end(readFileSync(join(root, u.endsWith("/") ? u + "index.html" : u))); } catch { r.statusCode = 404; r.end(); }
  });
  await new Promise(ok => srv.listen(0, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${srv.address().port}`;
  try {
    assert.ok(statSync(`${OUT}/split/index.html`).size < statSync(`${OUT}/plain.html`).size - statSync(`${OUT}/split/styles.bin`).size, "the page is smaller without the style data");
    for (const dir of ["split", "split-locked"]) {
      styleHits = 0;
      const p = await browser.newPage(); const errs = []; p.on("pageerror", e => errs.push(e.message));
      await p.goto(`${base}/${dir}/`);
      if (dir === "split-locked") {
        assert.ok(!readFileSync(`${OUT}/${dir}/styles.bin`).includes(Buffer.from("Foxtrot")), "style file is encrypted");
        await p.fill("#gpw", PASSWORD); await p.click("#gate button");
      }
      await p.waitForSelector("#tabs a", { timeout: 60000 }); await p.waitForTimeout(500);
      assert.equal(styleHits, 0, `${dir}: style data is not fetched before a style tab opens`);
      for (const id of ["top-styles", "newness"]) {
        await tab(p, id);
        await p.waitForFunction(() => !document.querySelector("#main .loading"), null, { timeout: 30000 }); await p.waitForTimeout(300);
        const txt = await p.$eval("#main", m => m.innerText);
        assert.ok(txt.trim().length > 50 && !/could not be loaded|\bNaN\b|undefined/.test(txt), `${dir} ${id}: ${txt.slice(0, 200)}`);
      }
      assert.equal(styleHits, 1, `${dir}: style data fetched once`);
      assert.deepEqual(errs, []);
      await p.close();
    }
  } finally { srv.close(); }
});

for (const [file, what] of [["mixed-asr", "a style colour ASR file against style-level style data"], ["reverse-asr", "a style-level ASR file against style colour style data"]])
test(`Top styles: OOS % from ${what}`, async () => {
  const p = await browser.newPage(); const errs = []; p.on("pageerror", e => errs.push(e.message));
  await p.goto(`file://${process.cwd()}/${OUT}/${file}.html`); await p.waitForSelector("#tabs a", { timeout: 60000 });
  await tab(p, "top-styles"); await p.waitForTimeout(800);
  const head = await p.$$eval("#main thead tr.c th", t => t.map(x => x.textContent.trim()));
  const io = head.indexOf("OOS %"); assert.ok(io > 0, head.join("|"));
  const cells = await p.$$eval("#main tbody tr:not(.total)", (t, io) => t.map(x => x.cells[io] ? x.cells[io].textContent.trim() : ""), io);
  assert.ok(cells.some(c => /%/.test(c)), file + ": OOS % matched on the style number: " + cells.slice(0, 5).join("|"));
  assert.deepEqual(errs, []); await p.close();
});

test("style colour exports: the heading Style Colour replaces Style on the style pages and in ASR", async () => {
  const p = await browser.newPage(); const errs = []; p.on("pageerror", e => errs.push(e.message));
  await p.goto(`file://${process.cwd()}/${OUT}/stylecolour.html`); await p.waitForSelector("#tabs a", { timeout: 60000 });
  assert.equal(await p.$eval('#tabs a[href="#top-styles"]', a => a.textContent), "Top 100 style colours");
  await tab(p, "top-styles"); await p.waitForTimeout(800);
  const head = await p.$$eval("#main thead tr.c th", t => t.map(x => x.textContent.trim()));
  const ix = head.indexOf("Style colour"), io = head.indexOf("OOS %");
  assert.ok(ix > 0 && io > 0, head.join("|"));
  const rows = await p.$$eval("#main tbody tr:not(.total)", (t, ix) => t.map(x => [x.cells[ix[0]].textContent.trim(), x.cells[ix[1]].textContent.trim()]), [ix, io]);
  assert.ok(rows.length > 10 && rows.every(r => /^\d+-01$/.test(r[0])), rows.slice(0, 3).join("|"));
  assert.ok(rows.some(r => /%/.test(r[1])), "OOS % matched on the style colour codes");
  await tab(p, "asr"); await p.waitForTimeout(400);
  await p.click('[data-asrv="styles"]'); await p.waitForTimeout(600);
  assert.match(await p.$eval("#main", m => m.innerText), /\d+-01/, "ASR lists style colour codes");
  { // the ASR style colours join to the style data (STD units come from it)
    const h = await p.$$eval("table.asr thead tr.c", trs => [...trs[0].querySelectorAll("th")].map(t => t.textContent));
    const k = h.indexOf("Units"); assert.ok(k > 0, h.join("|"));
    const v = await p.$$eval("table.asr tbody tr", (t, k) => t.map(x => x.cells[k] ? x.cells[k].textContent.trim() : ""), k);
    assert.ok(v.some(x => /^[1-9]/.test(x)), v.slice(0, 5).join("|")); }
  await tab(p, "newness"); await p.waitForTimeout(600);
  assert.ok((await p.$$eval("#main thead th", t => t.map(x => x.textContent.trim()))).includes("New style colours"));
  assert.deepEqual(errs, []);
  await p.close();
});

test("BigQuery view layouts: GM Departments, and style pages say style colour, SKU or both by department", async () => {
  const p = await browser.newPage(); const errs = []; p.on("pageerror", e => errs.push(e.message));
  await p.goto(`file://${process.cwd()}/${OUT}/plan.html`); await p.waitForSelector("#tabs a", { timeout: 60000 });
  const only = async name => {
    await p.click('.fbtn[data-f="gmd"]'); await p.waitForSelector("#popList li");
    const i = await p.$$eval("#popList li", (ls, n) => ls.findIndex(l => l.textContent.includes(n)), name); assert.ok(i >= 0, name);
    await p.hover(`#popList li:nth-child(${i + 1})`); await p.click(`#popList li:nth-child(${i + 1}) .only`);
    await p.keyboard.press("Escape"); await p.waitForTimeout(400);
  };
  const styleTab = () => p.$eval('#tabs a[href="#top-styles"]', a => a.textContent);
  // the merchandise page has a GM Department view, subtotalled above TPC on the class group view
  await tab(p, "merchandise"); await p.waitForTimeout(400);
  assert.ok(await p.$('[data-view="gmd"]'), "GM Department view");
  assert.equal(await styleTab(), "Top 100 style colours / SKUs");
  await tab(p, "top-styles"); await p.waitForTimeout(800);
  assert.ok((await p.$$eval("#main thead tr.c th", t => t.map(x => x.textContent.trim()))).includes("Style colour / SKU"));
  await only("Cosmetics");
  assert.equal(await styleTab(), "Top 100 SKUs");
  assert.ok((await p.$$eval("#main thead tr.c th", t => t.map(x => x.textContent.trim()))).includes("SKU"));
  await only("Apparel");
  assert.equal(await styleTab(), "Top 100 style colours");
  // the location upload's Clearance Cycle (no NCV ID): no clearance cycle is full price, the colours are clearance
  await p.click("#resetAll"); await p.waitForTimeout(300);
  await tab(p, "ncv"); await p.waitForTimeout(500);
  await p.click('.fbtn[data-f="price"]'); await p.waitForSelector("#popList li");
  assert.deepEqual((await p.$$eval("#popList li", ls => ls.map(l => l.textContent))).map(t => /Full price/.test(t) ? "F" : /Clearance/.test(t) ? "C" : t).sort(), ["C", "F"]);
  await p.keyboard.press("Escape"); await p.waitForTimeout(200);
  await p.click('.fbtn[data-f="ncv"]'); await p.waitForSelector("#popList li");
  const cyc = await p.$$eval("#popList li", ls => ls.map(l => l.textContent));
  assert.ok(cyc.some(t => /No Clearance Cycle/.test(t)) && cyc.some(t => /Orange|Pink|Blue|Yellow/.test(t)), cyc.join("|"));
  await p.keyboard.press("Escape"); await p.waitForTimeout(200);
  // ASR descriptions come from the style data (the ASR view has none)
  await tab(p, "asr"); await p.waitForTimeout(400);
  await p.click('[data-asrv="styles"]'); await p.waitForTimeout(600);
  assert.match(await p.$eval("#main", m => m.innerText), /\d+-01/);
  assert.deepEqual(errs, []);
  await p.close();
});

test("TPC picker on open: loads only the TPCs ticked, Select all, change later, remembered, link skips it", async () => {
  const ctx = await rawContext({ viewport: { width: 1400, height: 1000 } }), p = await ctx.newPage(), errs = [];
  p.on("pageerror", e => errs.push(e.message));
  const url = `file://${process.cwd()}/${OUT}/plain.html`;
  await p.goto(url); await p.waitForSelector("#tpcPick", { timeout: 60000 });
  const boxes = () => p.$$eval('#tpcPick input[name="tpc"]', b => b.map(x => ({ v: x.value, on: x.checked })));
  const all = await boxes();
  const N = all.length; assert.ok(N > 2); assert.ok(all.every(b => !b.on), "nothing ticked the first time");
  assert.ok(await p.$('.tpcgmd[data-gmd="Apparel"]') || (await p.$$("#tpcPick fieldset")).length === 1, "grouped by GM Department");
  await p.click("#tpcGo"); assert.match(await p.$eval("#tpcErr", e => e.textContent), /at least one/);
  // one TPC
  const one = all[0].v;
  await p.check(`#tpcPick input[value="${one}"]`); assert.equal(await p.$eval("#tpcN", e => e.textContent), `1 of ${N} TPCs`);
  await p.click("#tpcGo"); await p.waitForSelector("#email", { timeout: 60000 });
  assert.equal(await p.$eval("#tpcBtn", b => b.textContent), "TPC: " + one);
  assert.ok((await p.$eval("#sub", e => e.textContent)).includes(`(1 of ${N} TPCs)`));
  await p.click('.fbtn[data-f="tpc"]'); await p.waitForSelector("#popList li");
  assert.deepEqual(await p.$$eval("#popList li", ls => ls.length), 1, "the TPC filter lists only the TPC loaded");
  await p.keyboard.press("Escape"); await p.waitForTimeout(200);
  await tab(p, "merchandise"); await p.waitForTimeout(500);
  const scoped = await p.$eval("#main tr.total", r => r.innerText);
  // same numbers as every TPC loaded with the TPC filter on that one
  const q = await browser.newPage(); await q.goto(url); await q.waitForSelector("#email", { timeout: 60000 });
  assert.ok(await q.$eval("#tpcBtn", b => b.hidden) === false && await q.$("#tpcPick") === null, "the link setting skips the picker");
  await tab(q, "merchandise"); await q.waitForTimeout(500);
  const whole = await q.$eval("#main tr.total", r => r.innerText);
  await q.click('.fbtn[data-f="tpc"]'); await q.waitForSelector("#popList li");
  const i = await q.$$eval("#popList li", (ls, n) => ls.findIndex(l => l.textContent.includes(n)), one);
  await q.hover(`#popList li:nth-child(${i + 1})`); await q.click(`#popList li:nth-child(${i + 1}) .only`); await q.keyboard.press("Escape"); await q.waitForTimeout(400);
  assert.equal(await q.$eval("#main tr.total", r => r.innerText), scoped); assert.notEqual(whole, scoped);
  await q.close();
  // change: the picker comes back with the choice ticked; Select all loads everything
  await p.click("#tpcBtn"); await p.waitForSelector("#tpcPick");
  assert.deepEqual((await boxes()).filter(b => b.on).map(b => b.v), [one]);
  await p.check("#tpcAll"); assert.match(await p.$eval("#tpcN", e => e.textContent), /All TPCs/);
  await p.click("#tpcGo"); await p.waitForSelector("#main tr.total");
  assert.equal(await p.$eval("#tpcBtn", b => b.textContent), "TPCs: All");
  assert.equal(await p.$eval("#main tr.total", r => r.innerText), whole);
  assert.doesNotMatch(await p.$eval("#sub", e => e.textContent), /TPCs\)/);
  // cancel leaves it as it was
  await p.click("#tpcBtn"); await p.waitForSelector("#tpcCancel"); await p.click("#tpcCancel"); await p.waitForSelector("#main tr.total");
  // the next open starts with the last choice ticked
  await p.reload(); await p.waitForSelector("#tpcPick", { timeout: 60000 });
  assert.ok((await boxes()).every(b => b.on)); assert.ok(await p.$eval("#tpcAll", b => b.checked));
  // a link with TPC codes skips the picker
  await p.goto(url + "?tpc=" + one.split(" ")[0]); await p.waitForSelector("#email", { timeout: 60000 });
  assert.equal(await p.$eval("#tpcBtn", b => b.textContent), "TPC: " + one);
  assert.deepEqual(errs, []);
  await ctx.close();
});

test("national OOS file: regions from the ASR style file, without LY; no store list on the Overview", async () => {
  const p = await browser.newPage(); const errs = []; p.on("pageerror", e => errs.push(e.message));
  await p.goto(`file://${process.cwd()}/${OUT}/national.html`); await p.waitForSelector("#tabs a", { timeout: 60000 });
  await tab(p, "asr"); await p.waitForTimeout(600);
  const t = await p.$eval("#main", m => m.innerText);
  assert.match(t, /vs LY/, "national tiles keep LY");
  assert.match(t, /Out of stock % by region and quintile/);
  assert.match(t, /no LY/);
  assert.ok((await p.$$("table.heat td.hm")).length >= 6, "heatmap from the style file");
  const heads = await p.$$eval("table.asr", ts => ts.map(t => [...t.querySelectorAll("thead th")].map(x => x.textContent.trim())));
  const reg = heads.find(h => h[0] === "Region"), sto = heads.find(h => h[0] === "Store"), q = heads.find(h => h[0] === "Quintile");
  assert.ok(reg && q && !sto, heads.map(h => h[0]).join("|"));
  assert.ok(!reg.includes("In stock % LY"), reg.join("|"));
  assert.ok(q.includes("In stock % LY"), "quintiles keep LY");
  // warehouses: one "Warehouses" line among the regions, not in the store list
  const firstCol = await p.$$eval("table.asr", ts => ts.map(t => [t.querySelector("thead th").textContent.trim(), [...t.querySelectorAll("tbody td.first")].map(x => x.textContent.trim())]));
  const regs = firstCol.find(x => x[0] === "Region")[1];
  assert.ok(regs.includes("Warehouses"), regs.join("|"));
  assert.match(t, /\d+\.\d wks/);
  assert.doesNotMatch(t, /NaN|undefined|Infinity/);
  await p.click('[data-asrv="alerts"]'); await p.waitForTimeout(600);
  assert.doesNotMatch(await p.$eval("#main", m => m.innerText), /NaN|undefined|Infinity|LY –/);
  assert.deepEqual(errs, []);
  await p.close();
});

test("OOS file by region (no locations): the Overview by region with LY, totals agree, store filter keeps the stores' regions", async () => {
  const p = await browser.newPage(); const errs = []; p.on("pageerror", e => errs.push(e.message));
  await p.goto(`file://${process.cwd()}/${OUT}/region.html`); await p.waitForSelector("#tabs a", { timeout: 60000 });
  await tab(p, "asr"); await p.waitForTimeout(600);
  const t = await p.$eval("#main", m => m.innerText);
  assert.match(t, /Out of stock % by region and quintile/);
  assert.match(t, /pts = vs LY/, "the heatmap has LY from the region file");
  assert.doesNotMatch(t, /By store|no LY/);
  assert.ok((await p.$$("table.heat td.hm")).length >= 10, "heatmap cells");
  const tables = await p.$$eval("table.asr", ts => ts.map(t => ({ first: t.querySelector("thead th").textContent.trim(), heads: [...t.querySelectorAll("thead th")].map(x => x.textContent.trim()),
    rows: [...t.querySelectorAll("tbody tr:not(.total) td.first")].map(x => x.textContent.trim()), tot: [...t.querySelectorAll("tbody tr.total td")].map(x => x.textContent.trim()) })));
  const reg = tables.find(x => x.first === "Region"), q = tables.find(x => x.first === "Quintile");
  assert.ok(reg && q && !tables.some(x => x.first === "Store"), tables.map(x => x.first).join("|"));
  assert.ok(reg.heads.includes("In stock % LY") && reg.heads.includes("OOS % LY"), reg.heads.join("|"));
  // region names spelt as the store index has them (the file has them in lower case)
  for (const r of ["VIC", "NSW", "QLD"]) assert.ok(reg.rows.includes(r), reg.rows.join("|"));
  const sl = x => x.tot[x.heads.indexOf("Sku/loc")];
  assert.equal(sl(reg), sl(q), "region and quintile totals agree");
  assert.doesNotMatch(t, /NaN|undefined|Infinity/);
  // the Region filter (a store filter) narrows the region list to that region
  await p.click('.fbtn[data-f="region"]'); await p.waitForSelector("#popList li");
  await p.hover("#popList li:nth-child(1)"); const one = await p.$eval("#popList li:nth-child(1) .only", b => b.dataset.only);
  await p.click("#popList li:nth-child(1) .only"); await p.keyboard.press("Escape"); await p.waitForTimeout(400);
  const regs = await p.$$eval("table.asr", ts => { const t = ts.find(x => x.querySelector("thead th").textContent.trim() === "Region"); return [...t.querySelectorAll("tbody tr:not(.total) td.first")].map(x => x.textContent.trim()); });
  assert.deepEqual(regs, [one]);
  await p.click("#resetAll"); await p.waitForTimeout(300);
  await p.click('[data-asrv="alerts"]'); await p.waitForTimeout(600);
  const al = await p.$eval("#main", m => m.innerText);
  assert.doesNotMatch(al, /NaN|undefined|Infinity/);
  assert.deepEqual(errs, []);
  await p.close();
});

test("password gate and Data refresh tab", async () => {
  const p = await browser.newPage(); const errs = []; p.on("pageerror", e => errs.push(e.message));
  await p.goto(`file://${process.cwd()}/${OUT}/locked.html`);
  const html = readFileSync(`${OUT}/locked.html`, "utf8");
  assert.ok(!html.includes("Foxtrot"), "data must not be readable in the encrypted file");
  await p.fill("#gpw", "wrong"); await p.click("#gate button");
  await p.waitForSelector("#gerr:has-text(\"isn't right\")");
  await p.fill("#gpw", PASSWORD); await p.click("#gate button");
  await p.waitForSelector('#tabs a[href="#refresh"]', { timeout: 60000 });
  await tab(p, "refresh"); await p.waitForTimeout(800);
  // no refresh service from file://, so the page explains instead of failing
  assert.match(await p.$eval("#main", m => m.innerText), /Data refresh/);
  assert.deepEqual(errs, []);
  await p.close();
});

test("Data refresh offers the latest index files, including ones only in the live build", async () => {
  const p = await browser.newPage({ acceptDownloads: true }); const errs = []; p.on("pageerror", e => errs.push(e.message));
  const html = readFileSync(`${OUT}/locked.html`, "utf8"), got = [];
  const F = { location: { name: "LOCATION INFO.xlsx", weekly: true }, class_index: { name: "Class Group Index.xlsx", weekly: false },
    store_index: { name: "Store Index.xlsx", weekly: false } };
  await p.route("https://dash.test/**", r => {
    const u = new URL(r.request().url());
    if (u.pathname === "/") return r.fulfill({ contentType: "text/html", body: html });
    if (u.pathname === "/api/refresh/status") return r.fulfill({ json: { files: F, outputs: {}, season: "Summer", week: "Week 18",
      current: { class_index: { name: "Class Group Index.xlsx", size: 5000, uploaded: "2026-11-01T00:00:00Z" } },
      live: { built: "2026-12-01T00:00:00Z", files: { class_index: 6000, store_index: 7000 } } } });
    if (u.pathname === "/api/refresh/download") { got.push(u.searchParams.get("file")); return r.fulfill({ body: "x", headers: { "content-disposition": `attachment; filename="${F[u.searchParams.get("file")].name}"` } }); }
    return r.fulfill({ status: 404, body: "" });
  });
  await p.goto("https://dash.test/");
  await p.fill("#gpw", PASSWORD); await p.click("#gate button");
  await p.waitForSelector('#tabs a[href="#refresh"]', { timeout: 60000 });
  await tab(p, "refresh"); await p.waitForSelector("#rfDlAll");
  assert.equal(await p.$$eval("[data-rfdl]", b => b.length), 2, "class group and store index, not the bridge that isn't anywhere");
  assert.match(await p.$eval("#main", m => m.innerText), /used by the live build/);
  const dls = []; p.on("download", d => dls.push(d.suggestedFilename()));
  await p.click("#rfDlAll"); await p.waitForTimeout(2000);
  assert.deepEqual(got, ["class_index", "store_index"]);
  assert.deepEqual(dls.sort(), ["Class Group Index.xlsx", "Store Index.xlsx"]);
  assert.deepEqual(errs, []);
  await p.close();
});

test("Data refresh downloads each weekly file's latest data as one table", async () => {
  const p = await browser.newPage({ acceptDownloads: true }); const errs = []; p.on("pageerror", e => errs.push(e.message));
  const html = readFileSync(`${OUT}/locked.html`, "utf8"), got = [];
  const F = { location: { name: "LOCATION INFO.xlsx", weekly: true }, style: { name: "STYLE INFO.xlsx", weekly: true }, promo: { name: "Promo.xlsx", weekly: true }, class_index: { name: "Class Group Index.xlsx", weekly: false } };
  const up = "2026-12-01T00:00:00Z", two = n => ({ v: "a", name: `${n} (1).xlsx`, size: 9, uploaded: up, more: [{ v: "b", name: `${n} (2).xlsx`, size: 4 }] });
  const data = { location: ["joined ", "table"], promo: ["promo"] };
  let short = false;
  await p.route("https://dash.test/**", r => {
    const u = new URL(r.request().url()), q = k => u.searchParams.get(k);
    if (u.pathname === "/") return r.fulfill({ contentType: "text/html", body: html });
    if (u.pathname === "/api/refresh/status") return r.fulfill({ json: { files: F, outputs: {}, season: "Summer", week: "Week 18", live: { built: up, files: {} },
      current: { location: two("LOCATION INFO"), style: two("STYLE INFO"), promo: { v: "c", name: "Promo.xlsx", size: 5, uploaded: up } },
      tables: { location: { from: 2, v: "a.b", parts: 2, size: 12, rows: 444129, sheets: 1 }, style: { from: 2, error: "different <headings>", files: [{ v: "a", parts: 1, size: 5, name: "STYLE INFO (1).xlsx" }, { v: "b", parts: 1, size: 4, name: "STYLE INFO (2).xlsx" }] }, promo: { from: 1, v: "c", parts: 1, size: 5 } } } });
    if (u.pathname === "/api/refresh/download") { got.push(`${q("file")}:${q("part")}:${q("v")}`); return r.fulfill({ body: short ? "" : q("file") === "style" ? { a: "first", b: "next" }[q("v")] : data[q("file")][+q("part")] }); }
    return r.fulfill({ status: 404, body: "" });
  });
  await p.goto("https://dash.test/");
  await p.fill("#gpw", PASSWORD); await p.click("#gate button");
  await p.waitForSelector('#tabs a[href="#refresh"]', { timeout: 60000 });
  await tab(p, "refresh"); await p.waitForSelector("[data-rftbl]");
  const card = id => p.$eval(`[data-rfdrop="${id}"]`, d => d.closest(".rf-card").innerText);
  assert.deepEqual(await p.$$eval("[data-rftbl]", b => b.map(x => x.dataset.rftbl)), ["location", "style", "promo"]);
  assert.match(await card("location"), /Consolidated table: 2 files joined · 444,129 rows/);
  assert.match(await card("style"), /couldn't join these 2 files \(different <headings>\)[\s\S]*Download latest data \(2 files\)/);
  assert.doesNotMatch(await card("promo"), /Consolidated/);
  const [d] = await Promise.all([p.waitForEvent("download"), p.click('[data-rftbl="location"]')]);
  assert.equal(d.suggestedFilename(), "LOCATION INFO.xlsx");
  assert.equal(readFileSync(await d.path(), "utf8"), "joined table");
  assert.deepEqual(got, ["location:0:a.b", "location:1:a.b"]);
  assert.match(await card("location"), /Downloaded LOCATION INFO\.xlsx/);
  // every table at once
  const dls = []; p.on("download", x => dls.push(x.suggestedFilename()));
  await p.click("#rfTblAll"); await p.waitForFunction(() => !document.querySelector("#rfTblAll").disabled);
  assert.deepEqual(dls.sort(), ["LOCATION INFO.xlsx", "Promo.xlsx", "STYLE INFO (1).xlsx", "STYLE INFO (2).xlsx"]);
  // a file that comes through short is reported, not saved
  short = true; await p.click('[data-rftbl="promo"]'); await p.waitForFunction(() => /incomplete/.test(document.querySelector('[data-rfmsg="promo"]').textContent));
  assert.equal(dls.length, 4);
  assert.deepEqual(errs, []);
  await p.close();
});

test("Data refresh deletes saved uploads, one file of a split report, picked files and unfinished uploads", async () => {
  const p = await browser.newPage(); const errs = []; p.on("pageerror", e => errs.push(e.message));
  const html = readFileSync(`${OUT}/locked.html`, "utf8"), posts = [];
  const F = { location: { name: "LOCATION INFO.xlsx", weekly: true }, oos_loc: { name: "MYER OOS LOCATION.xlsx", weekly: true, optional: true },
    class_index: { name: "Class Group Index.xlsx", weekly: false } };
  const cur = { location: { v: "a-location", name: "LOCATION INFO (1).xlsx", size: 3000, uploaded: "2026-12-01T00:00:00Z", more: [{ v: "b-location", name: "LOCATION INFO (2).xlsx", size: 1000 }] },
    oos_loc: { v: "c-oos", name: "MYER OOS LOCATION.xlsx", size: 500, uploaded: "2026-12-01T00:00:00Z" },
    class_index: { v: "d-ci", name: "Class Group Index.xlsx", size: 100, uploaded: "2026-12-01T00:00:00Z" } };
  let loose = 2;
  await p.route("https://dash.test/**", async r => {
    const u = new URL(r.request().url());
    if (u.pathname === "/") return r.fulfill({ contentType: "text/html", body: html });
    if (u.pathname === "/api/refresh/status") return r.fulfill({ json: { files: F, outputs: {}, season: "Summer", week: "Week 18", current: cur, loose, live: { built: "2026-12-01T00:00:00Z", files: {} } } });
    if (u.pathname === "/api/refresh/delete") {
      const b = JSON.parse(r.request().postData()); posts.push(b);
      if (b.file === "location" && b.part === 1) { delete cur.location.more; cur.location.size = 2000; return r.fulfill({ json: { ok: true, removed: ["LOCATION INFO (2).xlsx"], left: 1, needed: false } }); }
      if (b.file === "location") { delete cur.location; return r.fulfill({ json: { ok: true, removed: ["LOCATION INFO (1).xlsx"], left: 0, needed: true } }); }
      delete cur[b.file]; return r.fulfill({ json: { ok: true, removed: [F[b.file].name], left: 0, needed: !F[b.file].optional } });
    }
    if (u.pathname === "/api/refresh/cleanup") { posts.push("cleanup"); loose = 0; return r.fulfill({ json: { ok: true, removed: 2 } }); }
    return r.fulfill({ status: 404, body: "" });
  });
  await p.goto("https://dash.test/");
  await p.fill("#gpw", PASSWORD); await p.click("#gate button");
  await p.waitForSelector('#tabs a[href="#refresh"]', { timeout: 60000 });
  await tab(p, "refresh"); await p.waitForSelector("[data-rfdel]");
  const card = id => p.$eval(`[data-rfdrop="${id}"]`, d => d.closest(".rf-card").innerText);
  // the split report lists its files, each with its own delete, plus the whole report
  assert.deepEqual(await p.$$eval('[data-rfdel^="location"]', b => b.map(x => x.dataset.rfdel)), ["location:0", "location:1", "location"]);
  assert.match(await card("location"), /1\. LOCATION INFO \(1\)\.xlsx[\s\S]*2\. LOCATION INFO \(2\)\.xlsx/);
  // first click arms, the second deletes
  await p.click('[data-rfdel="location:1"]');
  assert.equal(await p.$eval('[data-rfdel="location:1"]', b => b.textContent), "Click again to delete");
  assert.equal(posts.length, 0);
  await p.click('[data-rfdel="location:1"]'); await p.waitForFunction(() => document.querySelectorAll('[data-rfdel^="location"]').length === 1);
  assert.deepEqual(posts[0], { file: "location", part: 1 });
  assert.match(await card("location"), /Deleted LOCATION INFO \(2\)\.xlsx\. 1 file left[\s\S]*doesn't change until the next rebuild/);
  // the whole location upload: the rebuild is blocked until a new one is dropped
  await p.click('[data-rfdel="location"]'); await p.click('[data-rfdel="location"]'); await p.waitForFunction(() => document.querySelector('[data-rfdrop="location"]') && !document.querySelector('[data-rfdel="location"]'));
  assert.deepEqual(posts[1], { file: "location" });
  assert.match(await card("location"), /Not uploaded yet[\s\S]*Upload a new LOCATION INFO\.xlsx before the next rebuild/);
  assert.ok(await p.$eval("#rfGo", b => b.disabled)); assert.match(await mainTextOf(p), /Upload LOCATION INFO\.xlsx before rebuilding/);
  // an optional file can go and the rebuild isn't asked for it
  await p.click('[data-rfdel="oos_loc"]'); await p.click('[data-rfdel="oos_loc"]'); await p.waitForFunction(() => document.querySelector('[data-rfdrop="oos_loc"]') && !document.querySelector('[data-rfdel="oos_loc"]'));
  assert.match(await card("oos_loc"), /Not uploaded yet \(optional\)/);
  // a picked file can be taken off again; picking the location file unblocks the rebuild
  await p.setInputFiles('[data-rfin="location"]', `${OUT}/fixtures/LOCATION INFO.xlsx`); await p.waitForSelector('[data-rfclear="location"]');
  await p.waitForFunction(() => !/before rebuilding/.test(document.querySelector("#main").innerText));
  await p.click('[data-rfclear="location"]'); await p.waitForFunction(() => !document.querySelector('[data-rfclear="location"]'));
  assert.match(await card("location"), /Drop the file here/);
  // unfinished uploads
  assert.match(await mainTextOf(p), /2 uploads stopped part-way/);
  await p.click("#rfLoose"); await p.waitForFunction(() => !document.querySelector("#rfLoose"));
  assert.equal(posts.at(-1), "cleanup");
  assert.deepEqual(errs, []);
  await p.close();
});

test("Data refresh checks each dropped file and blocks the rebuild only on failures", async () => {
  // broken copies of the fixtures: a heading with a stray space, and a style file whose headings moved to row 2
  // (row 1 is the BigQuery view layout, row 3 the cube export)
  execFileSync("python3", ["-c", `
import openpyxl, sys
src, out = sys.argv[1], sys.argv[2]
wb = openpyxl.load_workbook(src + "/LOCATION INFO.xlsx"); ws = wb.active
for c in ws[3]:
    if c.value == "Sales $": c.value = "Sales $ "
wb.save(out + "/bad-location.xlsx")
wb = openpyxl.load_workbook(src + "/STYLE INFO.xlsx"); ws = wb.active; ws.delete_rows(1, 1); wb.save(out + "/bad-style.xlsx")
wb = openpyxl.load_workbook(src + "/Customer Spend Report.xlsx"); ws = wb.active; ws.delete_cols(7); ws.delete_rows(50, ws.max_row); wb.save(out + "/cs-no-brand.xlsx")
`, `${OUT}/fixtures`, OUT]);
  const p = await browser.newPage(); const errs = []; p.on("pageerror", e => errs.push(e.message));
  const html = readFileSync(`${OUT}/locked.html`, "utf8");
  const F = { location: { name: "LOCATION INFO.xlsx", weekly: true }, style: { name: "STYLE INFO.xlsx", weekly: true },
    class_index: { name: "Class Group Index.xlsx", weekly: false }, store_index: { name: "Store Index.xlsx", weekly: false },
    cs: { name: "Customer Spend Report.xlsx", weekly: true } };
  await p.route("https://dash.test/**", r => {
    const u = new URL(r.request().url());
    if (u.pathname === "/") return r.fulfill({ contentType: "text/html", body: html });
    if (u.pathname === "/api/refresh/status") return r.fulfill({ json: { files: F, outputs: {}, season: "Summer", week: "Week 18",
      current: { location: { name: "LOCATION INFO.xlsx", size: 10, uploaded: "2026-11-01T00:00:00Z", rows: 100000 }, ...saved("style", "class_index", "store_index", "cs") }, live: { built: "2026-12-01T00:00:00Z", files: {} } } });
    return r.fulfill({ status: 404, body: "" });
  });
  await p.goto("https://dash.test/");
  await p.fill("#gpw", PASSWORD); await p.click("#gate button");
  await p.waitForSelector('#tabs a[href="#refresh"]', { timeout: 60000 });
  await tab(p, "refresh"); await p.waitForSelector('[data-rfin="location"]', { state: "attached" });
  const card = id => p.$eval(`[data-rfdrop="${id}"]`, e => e.closest(".rf-card").innerText);
  const settle = () => p.waitForFunction(() => !document.querySelector(".rf-chk .pend"), null, { timeout: 30000 });
  // good files pass; the location file is checked against the indexes and last week's row count
  await p.setInputFiles('[data-rfin="location"]', `${OUT}/fixtures/LOCATION INFO.xlsx`); await settle();
  let txt = await card("location");
  assert.match(txt, /All \d+ headings found/); assert.match(txt, /Every class group is in the Class Group Index|not in the Class Group Index/);
  assert.match(txt, /Every location is in the Store Index|not in the Store Index/);
  assert.match(txt, /Much (smaller|bigger) than last time \([\d,]+ rows vs 100,000\)/);
  assert.equal(await p.$eval("#rfGo", b => b.disabled), false, "warnings don't block");
  // a heading that differs by a space fails and blocks the rebuild
  await p.setInputFiles('[data-rfin="location"]', `${OUT}/bad-location.xlsx`); await settle();
  assert.match(await card("location"), /Heading "Sales \$ ?" doesn't match "Sales \$" exactly/);
  assert.equal(await p.$eval("#rfGo", b => b.disabled), true);
  assert.match(await p.$eval(".rf-foot", e => e.innerText), /failed the checks, so the rebuild is blocked/);
  // headings on the wrong row
  await p.setInputFiles('[data-rfin="location"]', `${OUT}/fixtures/LOCATION INFO.xlsx`);
  await p.setInputFiles('[data-rfin="style"]', `${OUT}/bad-style.xlsx`); await settle();
  assert.match(await card("style"), /The headings are on row 2; the build reads them from row [13]/);
  await p.setInputFiles('[data-rfin="style"]', `${OUT}/fixtures/STYLE INFO.xlsx`); await settle();
  assert.match(await card("style"), /All \d+ headings found/);
  assert.equal(await p.$eval("#rfGo", b => b.disabled), false);
  // an index file is read by position and its IDs are compared with the live mapping
  await p.setInputFiles('[data-rfin="class_index"]', `${OUT}/fixtures/Class Group Index.xlsx`); await settle();
  assert.match(await card("class_index"), /\d+ columns|mapped now/);
  // Customer Spend Report in the cube layout: Parent Brand after Weekday; without it, only a warning
  await p.setInputFiles('[data-rfin="cs"]', `${OUT}/fixtures/Customer Spend Report.xlsx`); await settle();
  txt = await card("cs");
  assert.match(txt, /All 6 headings found/); assert.match(txt, /"Parent Brand" found\./);
  await p.setInputFiles('[data-rfin="cs"]', `${OUT}/cs-no-brand.xlsx`); await settle();
  assert.match(await card("cs"), /No "Parent Brand" column: /);
  assert.equal(await p.$eval("#rfGo", b => b.disabled), false, "a missing Parent Brand doesn't block");
  await p.setInputFiles('[data-rfin="cs"]', `${OUT}/fixtures/Customer Spend Report.xlsx`); await settle();
  // the BigQuery view layouts (headings on row 1, IDs only, style colour) pass too
  await p.setInputFiles('[data-rfin="location"]', `${OUT}/plan/LOCATION INFO.xlsx`); await settle();
  txt = await card("location"); assert.match(txt, /All 29 headings found/); assert.match(txt, /Every class group is in the Class Group Index|not in the Class Group Index/);
  await p.setInputFiles('[data-rfin="style"]', `${OUT}/plan/STYLE INFO.xlsx`); await settle();
  txt = await card("style"); assert.match(txt, /All \d+ headings found/); assert.match(txt, /"Style Colour" found/);
  await p.setInputFiles('[data-rfin="cs"]', `${OUT}/plan/Customer Spend Report.xlsx`); await settle();
  assert.match(await card("cs"), /All 6 headings found/);
  assert.equal(await p.$eval("#rfGo", b => b.disabled), false);
  assert.deepEqual(errs, []);
  await p.close();
});

test("Data refresh takes a report in several files: checks every part, then uploads them all", async () => {
  const p = await browser.newPage(); const errs = []; p.on("pageerror", e => errs.push(e.message));
  const html = readFileSync(`${OUT}/locked.html`, "utf8"), S = `${OUT}/split`;
  const F = { location: { name: "LOCATION INFO.xlsx", weekly: true }, style: { name: "STYLE INFO.xlsx", weekly: true }, class_index: { name: "Class Group Index.xlsx", weekly: false } };
  let commit = null; const ups = new Set();
  await p.route("https://dash.test/**", async r => {
    const u = new URL(r.request().url());
    if (u.pathname === "/") return r.fulfill({ contentType: "text/html", body: html });
    if (u.pathname === "/api/refresh/status") return r.fulfill({ json: { files: F, outputs: {}, season: "Summer", week: "Week 18",
      current: { location: { name: "LOCATION INFO.xlsx", size: 10, uploaded: "2026-11-01T00:00:00Z", more: [{ name: "LOCATION INFO (2).xlsx", size: 5 }] }, ...saved("style", "class_index") }, live: { built: "2026-12-01T00:00:00Z", files: {} } } });
    if (u.pathname === "/api/refresh/upload") { ups.add(u.searchParams.get("file") + ":" + u.searchParams.get("v")); return r.fulfill({ json: { ok: true } }); }
    if (u.pathname === "/api/refresh/commit") { commit = JSON.parse(r.request().postData()); return r.fulfill({ json: { ok: true, batch: "b1", built: false } }); }
    return r.fulfill({ status: 404, body: "" });
  });
  await p.goto("https://dash.test/");
  await p.fill("#gpw", PASSWORD); await p.click("#gate button");
  await p.waitForSelector('#tabs a[href="#refresh"]', { timeout: 60000 });
  await tab(p, "refresh"); await p.waitForSelector('[data-rfin="location"]', { state: "attached" });
  const card = id => p.$eval(`[data-rfdrop="${id}"]`, e => e.closest(".rf-card").innerText);
  const settle = () => p.waitForFunction(() => !document.querySelector(".rf-chk .pend"), null, { timeout: 30000 });
  assert.match(await card("location"), /\+ 1 more file/, "the current upload's parts");
  assert.equal(await p.$eval('[data-rfin="location"]', i => i.multiple), true);
  assert.equal(await p.$eval('[data-rfin="class_index"]', i => i.multiple), false, "index files are one file");
  // two parts of one report: same layout, joined
  await p.setInputFiles('[data-rfin="location"]', [`${S}/LOCATION INFO (2).xlsx`, `${S}/LOCATION INFO (1).xlsx`]); await settle();
  let txt = await card("location");
  assert.match(txt, /2 files/); assert.match(txt, /2 files with the same layout; the build joins them/);
  const drop = await p.$eval('[data-rfdrop="location"]', d => d.innerText); // the picked files (the saved ones are listed above)
  assert.ok(drop.indexOf("LOCATION INFO (1).xlsx") < drop.indexOf("LOCATION INFO (2).xlsx"), "parts in name order");
  assert.match(txt, /Every class group is in the Class Group Index|not in the Class Group Index/);
  // style data in two files, one headed Style Colour and the other SKU: the same layout, joined
  execFileSync("python3", ["-c", `
import openpyxl, sys
S, out = sys.argv[1], sys.argv[2]
for part, key in ((1, "Style Colour"), (2, "SKU")):
    wb = openpyxl.load_workbook(f"{S}/STYLE INFO ({part}).xlsx"); ws = wb.active
    head = [c.value for c in ws[1]]
    for name in ("SKU description", "SKU"):  # one key column per file, as each export has
        ws.delete_cols(head.index(name) + 1); head = [c.value for c in ws[1]]
    ws.cell(1, head.index("Style Colour") + 1).value = key
    ws.cell(1, head.index("Style Colour description") + 1).value = key + " Description"
    wb.save(f"{out}/STYLE {key}.xlsx")
`, S, OUT]);
  await p.setInputFiles('[data-rfin="style"]', [`${OUT}/STYLE Style Colour.xlsx`, `${OUT}/STYLE SKU.xlsx`]); await settle();
  txt = await card("style");
  assert.doesNotMatch(txt, /different layout/); assert.match(txt, /2 files with the same layout; the build joins them/);
  await p.click('[data-rfclear="style"]');
  // a part in another layout blocks the rebuild
  await p.setInputFiles('[data-rfin="location"]', [`${S}/LOCATION INFO (1).xlsx`, `${OUT}/plan/LOCATION INFO.xlsx`]); await settle();
  assert.match(await card("location"), /has a different layout from LOCATION INFO \(1\)\.xlsx/);
  assert.equal(await p.$eval("#rfGo", b => b.disabled), true);
  // back to the matching parts: both upload, and the commit lists them in order
  await p.setInputFiles('[data-rfin="location"]', [`${S}/LOCATION INFO (1).xlsx`, `${S}/LOCATION INFO (2).xlsx`]); await settle();
  assert.match(await p.$eval("#rfGo", b => b.textContent), /Upload 2 files and rebuild/);
  await p.click("#rfGo");
  // the page re-renders while it uploads, so the message element can be missing for a moment
  await p.waitForFunction(() => /Files saved/.test(document.querySelector('[data-rfmsg="all"]')?.textContent || ""), null, { timeout: 30000 });
  assert.ok(Array.isArray(commit.files.location) && commit.files.location.length === 2, JSON.stringify(commit.files));
  assert.deepEqual(commit.files.location.map(f => f.name), ["LOCATION INFO (1).xlsx", "LOCATION INFO (2).xlsx"]);
  assert.ok(commit.files.location[0].rows > 0);
  assert.equal(new Set([...ups].filter(x => x.startsWith("location:"))).size, 2, "each part uploaded under its own version");
  assert.deepEqual(errs, []);
  await p.close();
});

test("a wide table's left-right scrollbar stays at the bottom of the window", async () => {
  const p = await browser.newPage({ viewport: { width: 700, height: 500 } }); const errs = []; p.on("pageerror", e => errs.push(e.message));
  await p.goto(`file://${process.cwd()}/${OUT}/plain.html`);
  await p.waitForSelector("#tabs a", { timeout: 60000 });
  await tab(p, "brand"); await p.waitForSelector(".tscroll table");
  await p.waitForTimeout(1500); // let the tab finish rendering, which replaces the table
  // find a wide table whose bottom is below the window, and bring its top into view
  const ok = await p.evaluate(() => {
    const s = [...document.querySelectorAll(".tscroll")].find(x => x.scrollWidth > x.clientWidth + 2);
    if (!s) return false;
    // put the table's top 200px above the bottom of the window, so its own scrollbar is off screen
    window.scrollBy(0, s.getBoundingClientRect().top - (innerHeight - 200)); return true;
  });
  assert.ok(ok, "a table wider than the window");
  await p.mouse.wheel(0, 1); // a real scroll, as a person would make
  await p.waitForFunction(() => getComputedStyle(document.getElementById("hbar")).display === "block", null, { timeout: 5000 })
    .catch(async () => assert.fail("pinned bar not shown: " + await p.evaluate(() => { const s = [...document.querySelectorAll(".tscroll")].find(x => x.scrollWidth > x.clientWidth + 2); const r = s.getBoundingClientRect(); return JSON.stringify({ top: r.top, bottom: r.bottom, vh: innerHeight, sw: s.scrollWidth, cw: s.clientWidth }); })));
  await p.waitForFunction(() => {
    const s = [...document.querySelectorAll(".tscroll")].find(x => x.scrollWidth > x.clientWidth + 2);
    if (s.scrollLeft > 100) return true;
    document.getElementById("hbar").scrollLeft = 150; // drag the pinned bar (again, if a re-render reset it)
    return false;
  }, null, { timeout: 5000, polling: 250 })
    .catch(async () => assert.fail("scrolling the bar didn't scroll the table: " + await p.evaluate(() => { const b = document.getElementById("hbar"), s = [...document.querySelectorAll(".tscroll")].find(x => x.scrollWidth > x.clientWidth + 2); return JSON.stringify({ bar: [b.scrollLeft, b.scrollWidth, b.clientWidth], table: [s.scrollLeft, s.scrollWidth, s.clientWidth] }); })));
  // once the table's own scrollbar is on screen the floating one goes away
  await p.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await p.waitForFunction(() => getComputedStyle(document.getElementById("hbar")).display === "none", null, { timeout: 5000 });
  assert.deepEqual(errs, []);
  await p.close();
});

test("WSSI: quarter, season to date, balance to achieve and LFL totals placed inline", async () => {
  await tab(page, "wssi"); await page.waitForTimeout(500);
  const labels = await page.$$eval("#main table.wssi tbody tr.wsum td.first", t => t.map(x => x.textContent));
  const all = await page.$$eval("#main table.wssi tbody tr td.first", t => t.map(x => x.textContent.trim()));
  const at = re => all.findIndex(l => re.test(l));
  // season to date and balance to achieve straight after the as-at week
  assert.ok(/as at$/.test(all[at(/^Season to date/) - 1]) && at(/^Balance to achieve/) === at(/^Season to date/) + 1, all.join(" / "));
  // each quarter after its last week or month; Winter LFL, then the Winter total, then Year LFL
  // (the fixture's quarters end mid-month, so a quarter follows its last week; real quarters end on a month total)
  for (let i = 0; i < all.length; i++) if (/^Qtr \d /.test(all[i])) assert.match(all[i - 1], / total$|^\w+ Wk\d+/, all[i]);
  const wt = all.findIndex(l => /^Winter .* total$/.test(l));
  assert.ok(wt > 0 && /^Winter LFL/.test(all[wt - 1]) && /^Year LFL/.test(all[wt + 1]), all.slice(wt - 2, wt + 2).join(" / "));
  assert.ok(labels.some(l => /^Qtr 1 /.test(l)) && labels.some(l => /^Qtr 4 /.test(l)), labels.join(" / "));
  assert.ok(labels.some(l => l.startsWith("Season to date")) && labels.some(l => l.startsWith("Balance to achieve")), labels.join(" / "));
  assert.ok(labels.some(l => l.startsWith("Winter LFL")) && labels.some(l => l.startsWith("Year LFL")), labels.join(" / "));
  assert.doesNotMatch(await page.$eval("#main table.wssi", e => e.innerText), /NaN|undefined|Infinity/);
  assert.deepEqual(errors, []);
});

test("Location: stock to demand columns (shares of SOH units and demand units, alignment, index)", async () => {
  await tab(page, "location"); await page.waitForTimeout(500);
  const heads = await page.$$eval("#main thead tr.c th", t => t.map(x => x.textContent));
  for (const h of ["% of SOH units", "% of demand units", "Stock:demand index"]) assert.ok(heads.includes(h), h);
  const g = await page.$$eval("#main thead tr.g th", t => t.map(x => x.textContent));
  assert.ok(g.some(x => x.includes("Stock to demand")));
  // the total row holds 100% of each share
  const tot = await page.$$eval("#main tbody tr.total td", t => t.map(x => x.textContent.trim()));
  const i = heads.indexOf("% of SOH units");
  assert.equal(tot[i], "100.0%"); assert.equal(tot[i + 1], "100.0%");
  await tab(page, "brand"); await page.waitForTimeout(300);
  assert.ok(!(await page.$$eval("#main thead tr.c th", t => t.map(x => x.textContent))).includes("% of demand units"));
  assert.deepEqual(errors, []);
});

test("Merchandise: Online mix then ASP $ inc GST after Sales $ (sales $ ÷ units × 1.1)", async () => {
  await tab(page, "merchandise"); await page.waitForTimeout(500);
  const g = await page.$$eval("#main thead tr.g th", t => t.map(x => x.textContent.trim()));
  const si = g.findIndex(x => x.startsWith("Sales $"));
  assert.deepEqual(g.slice(si + 1, si + 3), ["Online mix", "ASP $ inc GST"]);
  const heads = await page.$$eval("#main thead tr.c th", t => t.map(x => x.textContent));
  const i = heads.indexOf("Var %", heads.indexOf("Var %") + 1);
  const cells = await page.$$eval("#main tbody tr.total td", t => t.map(x => x.textContent.trim()));
  const num = s => parseFloat(s.replace(/[$,]/g, ""));
  const su = num(cells[heads.indexOf("TY")]), s = num(cells[heads.indexOf("TY", heads.indexOf("TY") + 1)]);
  const tyAt = n => { let i = -1; for (let k = 0; k < n; k++) i = heads.indexOf("TY", i + 1); return i; };
  const asp = num(cells[tyAt(4)]);
  const onl = num(cells[tyAt(3)]); assert.ok(onl > 0 && onl < 100, "online mix TY is a share");
  assert.ok(Math.abs(asp - (s * 1000 / su) * 1.1) / asp < 0.01, `${asp} vs ${s} / ${su}`);
  await tab(page, "brand"); await page.waitForTimeout(300);
  assert.ok(!(await page.$$eval("#main thead tr.g th", t => t.map(x => x.textContent.trim()))).includes("ASP $ inc GST"));
  assert.deepEqual(errors, []);
});

test("Category report and WSSI: six show toggles, variances to LY, Budget and CP by default", async () => {
  for (const id of ["category", "wssi"]) {
    await tab(page, id); await page.waitForTimeout(500);
    const heads = () => page.$$eval("#main thead tr.c th", t => t.map(x => x.textContent.trim()));
    assert.equal(await page.$$eval("[data-mval], [data-mvar]", b => b.length), 6, `${id}: six toggles`);
    let h = await heads();
    // default: TY plus the three variances, in the order LY, Budget, CP, and no LY / BD / CP value columns
    const sales = h.slice(1, 8);
    assert.deepEqual(sales, ["TY", "Var $ vs LY", "Var % vs LY", "Var $ vs BD", "Var % vs BD", "Var $ vs CP", "Var % vs CP"], `${id}: ${sales}`);
    // only Sell Thru % has LY / BD / CP value columns (it always shows all four), and forward cover always has LY
    assert.ok(["BD", "CP"].every(v => h.filter(x => x === v).length === 1) && h.filter(x => x === "LY").length === (id === "wssi" ? 3 : 2)); // the WSSI also has ASP LY
    // each toggle works on its own
    await page.click('[data-mval="bd"]'); await page.waitForTimeout(300);
    h = await heads(); assert.deepEqual(h.slice(1, 3), ["BD", "TY"]);
    await page.click('[data-mvar="ly"]'); await page.waitForTimeout(300);
    h = await heads(); assert.ok(!h.includes("Var $ vs LY") && h.includes("Var $ vs CP"));
    await page.click('[data-mval="bd"]'); await page.click('[data-mvar="ly"]'); await page.waitForTimeout(300);
    assert.doesNotMatch(await page.$eval("#main", e => e.innerText), /NaN|undefined|Infinity/);
  }
  assert.deepEqual(errors, []);
});

test("Category report and WSSI: Sell Thru % for LY, BD, CP and TY between Sales and Markdown, no variances, from summed cost values", async () => {
  for (const id of ["category", "wssi"]) {
    await tab(page, id); await page.waitForTimeout(500);
    const grps = await page.$$eval("#main thead tr.g th", t => t.map(x => x.textContent.trim()).filter(Boolean));
    assert.match(grps[0], /^Sales \$/); assert.deepEqual(grps.slice(1, 4), ["Sales units", "Sell Thru %", id === "wssi" ? "Wholesale ASP $ inc GST" : "Markdown %"], `${id}: ${grps}`);
    if (await page.$('[data-unit="$"]')) { await page.click('[data-unit="$"]'); await page.waitForTimeout(300); }
    // every column as "group|label", and the figures of the total row and the first few rows
    const T = await page.$eval("#main table", t => {
      const ids = [];
      for (const th of t.querySelectorAll("thead tr.g th:not(.first)")) for (let n = 0; n < (+th.getAttribute("colspan") || 1); n++) ids.push(th.textContent.trim().replace(/ \(\$000\)$|\$000$/, "").trim());
      const labs = [...t.querySelectorAll("thead tr.c th:not(.first)")].map(x => x.textContent.trim().replace(/ \(\$000\)$/, ""));
      const num = x => { const s = x.textContent.trim().replace(/[$,%]/g, ""); return s === "–" || s === "" ? null : (s.startsWith("(") ? -1 : 1) * parseFloat(s.replace(/[()−]/g, m => m === "−" ? "-" : "")); };
      const rows = [...t.querySelectorAll("tbody tr")].slice(0, 12).map(tr => [...tr.querySelectorAll("td:not(.first)")].map(num));
      return { ids: ids.map((g, i) => g + "|" + labs[i]), rows };
    });
    const at = k => T.ids.indexOf(k);
    assert.deepEqual(T.ids.filter(i => i.startsWith("Sell Thru")), ["LY", "BD", "CP", "TY"].map(v => "Sell Thru %|" + v), `${id}: all four values whatever the toggles`);
    // the fixture's class groups all hold stock, so Sell Thru % TY = cost of sales / (stock + that), per row and on the
    // total, with cost of sales the upload's Sls C (the fixture's is 0.97 x (sales - 2nd GP + deals))
    const sales = T.ids.find(i => /^Sales \$/.test(i) && i.endsWith("|TY"));
    for (const r of T.rows) {
      const cs = 0.97 * (r[at(sales)] - r[at("2nd GP $|TY")] + r[at("Deals $|TY")]), want = 100 * cs / (cs + r[at("Stock at cost|TY")]);
      assert.ok(Math.abs(r[at("Sell Thru %|TY")] - want) < 0.06, `${id}: ${r[at("Sell Thru %|TY")]} vs ${want}`);
    }
    assert.ok(T.rows[1][at("Sell Thru %|TY")] > 0 && T.rows[1][at("Sell Thru %|TY")] < 100);
    assert.doesNotMatch(await page.$eval("#main", e => e.innerText), /NaN|undefined|Infinity/);
  }
  assert.deepEqual(errors, []);
});

test("WSSI: wholesale ASP LY and TY after Sell Thru %, sales over units inc GST, with a Show / Hide toggle", async () => {
  await tab(page, "wssi"); await page.waitForTimeout(500);
  if (await page.$('[data-unit="$"]')) { await page.click('[data-unit="$"]'); await page.waitForTimeout(300); }
  await page.click('[data-mval="ly"]'); await page.waitForTimeout(300); // LY sales and units, to check ASP LY
  const read = () => page.$eval("#main table.wssi", t => {
    const ids = [];
    for (const th of t.querySelectorAll("thead tr.g th:not(.first)")) for (let n = 0; n < (+th.getAttribute("colspan") || 1); n++) ids.push(th.textContent.trim());
    const labs = [...t.querySelectorAll("thead tr.c th:not(.first)")].map(x => x.textContent.trim());
    const num = x => { const s = x.textContent.trim().replace(/[$,%]|wks/g, "").trim(); return s === "–" || s === "" ? null : parseFloat(s); };
    return { ids: ids.map((g, i) => g + "|" + labs[i]), rows: [...t.querySelectorAll("tbody tr")].map(tr => [...tr.querySelectorAll("td:not(.first)")].map(num)) };
  });
  const T = await read(), at = k => T.ids.indexOf(k), sales = T.ids[0].split("|")[0];
  assert.deepEqual(T.ids.slice(at("Sell Thru %|TY") + 1, at("Sell Thru %|TY") + 3), ["Wholesale ASP $ inc GST|LY", "Wholesale ASP $ inc GST|TY"], `${T.ids}`);
  let n = 0;
  for (const r of T.rows) for (const v of ["LY", "TY"]) { // every week, subtotal and total row
    const u = r[at("Sales units|" + v)]; if (!u) continue;
    // the fixture's wholesale sells at $45 a unit and its concessions at $20: the ASP is the wholesale one, 45 x 1.1
    const all = r[at(`${sales}|${v}`)] / u * 1.1, got = r[at("Wholesale ASP $ inc GST|" + v)];
    assert.ok(Math.abs(got - 49.5) < 0.05, `${v}: ${got}`); assert.ok(all < 45, `concessions are in the sales and units columns: ${all}`); n++;
  }
  assert.ok(n > 20);
  await page.click('[data-mval="ly"]'); await page.click('[data-wasp="0"]'); await page.waitForTimeout(300);
  assert.ok(!(await read()).ids.some(i => i.startsWith("Wholesale ASP")), "hidden");
  await page.click('[data-wasp="1"]'); await page.waitForTimeout(300);
  assert.equal((await read()).ids.filter(i => i.startsWith("Wholesale ASP")).length, 2, "shown again");
  await tab(page, "category"); await page.waitForTimeout(300);
  assert.equal(await page.$("[data-wasp]"), null, "WSSI only");
  assert.deepEqual(errors, []);
});

test("WSSI: wholesale ASP is blank when only concessions are picked", async () => {
  const p = await browser.newPage(); await p.goto(`file://${process.cwd()}/${OUT}/plain.html`); await p.waitForSelector("#email", { timeout: 60000 });
  await tab(p, "wssi"); await p.waitForTimeout(500);
  await p.click('.fbtn[data-f="mix"]'); await p.waitForSelector("#popList li");
  await p.$$eval("#popList li", ls => ls.find(l => /Concession/.test(l.textContent)).querySelector(".only").click()); await p.waitForTimeout(500);
  const v = await p.$eval("#main table.wssi", t => {
    const g = []; for (const th of t.querySelectorAll("thead tr.g th:not(.first)")) for (let i = 0; i < (+th.getAttribute("colspan") || 1); i++) g.push(th.textContent.trim());
    const k = g.indexOf("Wholesale ASP $ inc GST"), u = g.indexOf("Sales units");
    return [...t.querySelectorAll("tbody tr")].map(tr => { const c = [...tr.querySelectorAll("td:not(.first)")].map(x => x.textContent.trim()); return [c[u], c[k], c[k + 1]]; });
  });
  assert.ok(v.some(x => x[0] !== "–" && x[0] !== "0"), "concessions have units");
  assert.ok(v.every(x => x[1] === "–" && x[2] === "–"), JSON.stringify(v.slice(0, 5)));
  await p.context().close();
});

test("Category report and WSSI: sales units after Sales $, stock units after stock at cost, then 13 week forward cover", async () => {
  for (const id of ["category", "wssi"]) {
    await tab(page, id); await page.waitForTimeout(500);
    if (await page.$('[data-unit="$"]')) { await page.click('[data-unit="$"]'); await page.waitForTimeout(300); }
    const T = await page.$eval("#main table", t => {
      const ids = [];
      for (const th of t.querySelectorAll("thead tr.g th:not(.first)")) for (let n = 0; n < (+th.getAttribute("colspan") || 1); n++) ids.push(th.textContent.trim().replace(/ \(\$000\)$|\$000$/, "").trim());
      const labs = [...t.querySelectorAll("thead tr.c th:not(.first)")].map(x => x.textContent.trim());
      const num = x => { const s = x.textContent.trim().replace(/[$,%]|wks/g, "").trim(); return s === "–" || s === "" ? null : parseFloat(s); };
      const rows = [...t.querySelectorAll("tbody tr")].slice(0, 12).map(tr => [...tr.querySelectorAll("td:not(.first)")].map(num));
      return { ids: ids.map((g, i) => g + "|" + labs[i]), rows };
    });
    const grps = [...new Set(T.ids.map(i => i.split("|")[0]))];
    assert.equal(grps[1], "Sales units", `${id}: ${grps}`);
    assert.deepEqual(grps.slice(grps.indexOf("Stock at cost") + 1, grps.indexOf("Stock at cost") + 3), ["Stock units", "Forward cover (13 wks)"], `${id}: ${grps}`);
    // units are TY and LY only: the variance to LY, none to Budget or CP
    assert.deepEqual(T.ids.filter(i => i.startsWith("Sales units|")), ["Sales units|TY", "Sales units|Var vs LY", "Sales units|Var % vs LY"]);
    const at = k => T.ids.indexOf(k);
    // the fixture's units are sales / 45 (concessions / 20) and stock at cost / 30
    const r = T.rows.find(x => x[at("Stock at cost|TY")] > 0), sales = T.ids.find(i => /^Sales \$/.test(i) && i.endsWith("|TY"));
    const per = r[at(sales)] / r[at("Sales units|TY")]; assert.ok(per > 20 * 0.99 && per < 45 * 1.01, `${id}: units, ${per} a unit`);
    assert.ok(Math.abs(r[at("Stock units|TY")] / (r[at("Stock at cost|TY")] / 30) - 1) < 0.01, `${id}: stock units`);
    assert.ok(T.rows.some(x => x[at("Forward cover (13 wks)|TY")] > 0), `${id}: forward cover`);
    assert.deepEqual(T.ids.filter(i => i.startsWith("Forward cover")), ["Forward cover (13 wks)|LY", "Forward cover (13 wks)|TY"], `${id}: LY and TY cover`);
    assert.ok(T.rows.some(x => x[at("Forward cover (13 wks)|LY")] > 0), `${id}: LY forward cover`);
    assert.doesNotMatch(await page.$eval("#main", e => e.innerText), /NaN|undefined|Infinity/);
  }
  // WSSI forward cover = the week's stock at cost / (cost of sales of the next 13 weeks / 13). Each week's cost of sales
  // is read back from its Sell Thru % and stock (cs = st x str / (1 - str)), so the check is to the rounding of Sell Thru %
  const W = await page.$eval("#main table", t => {
    const ids = [];
    for (const th of t.querySelectorAll("thead tr.g th:not(.first)")) for (let n = 0; n < (+th.getAttribute("colspan") || 1); n++) ids.push(th.textContent.trim().replace(/ \(\$000\)$|\$000$/, "").trim());
    const labs = [...t.querySelectorAll("thead tr.c th:not(.first)")].map(x => x.textContent.trim());
    const col = k => ids.findIndex((g, i) => g + "|" + labs[i] === k);
    const num = x => { const s = x.textContent.trim().replace(/[$,%]|wks/g, "").trim(); return s === "–" || s === "" ? null : parseFloat(s); };
    const rows = [...t.querySelectorAll("tbody tr")].filter(tr => /^\S+ Wk\d+ · /.test(tr.querySelector("td.first").textContent)).map(tr => [...tr.querySelectorAll("td:not(.first)")].map(num));
    return rows.map(r => ({ st: r[col("Stock at cost|TY")], str: r[col("Sell Thru %|TY")] / 100, fc: r[col("Forward cover (13 wks)|TY")] }));
  });
  const cs = W.map(w => w.str === null || w.str >= 1 ? 0 : w.st * w.str / (1 - w.str));
  for (const k of [2, 6, 10]) {
    const want = W[k].st / (cs.slice(k + 1, k + 14).reduce((a, b) => a + b, 0) / 13);
    assert.ok(Math.abs(W[k].fc / want - 1) < 0.02, `week ${k + 1} forward cover ${W[k].fc} vs ${want}`);
  }
  assert.deepEqual(errors, []);
});

test("ASR: Overview (in stock vs LY, quintile chart with cover, region heatmap, TPC quintile mix), Style info, Alerts", async () => {
  await tab(page, "asr"); await page.waitForTimeout(300);
  assert.deepEqual(await page.$$eval("[data-asrv]", b => b.map(x => x.textContent)), ["Overview", "Style info", "Alerts", "Cover scenario"]);
  await page.click('[data-asrv="overview"]'); await page.waitForTimeout(500);
  const ov = await mainText();
  for (const t of ["In stock", "Out of stock % by quintile, TY vs LY", "Out of stock % by region and quintile", "Share of last 13 weeks sales by quintile, by TPC", "By quintile", "Drill down", "By region", "By category", "By supplier"])
    assert.ok(ov.toLowerCase().includes(t.toLowerCase()), t);
  assert.doesNotMatch(ov, /By store/, "the Overview is by region only");
  assert.equal(await page.$('.fbtn[data-f="loc"]'), null, "no Location filter on the Overview");
  assert.ok(await page.$('.fbtn[data-f="region"]'), "the Region filter stays");
  assert.match(ov, /\d+\.\d wks/, "weeks cover under the quintiles");
  assert.ok((await page.$$("table.heat td.hm")).length >= 10, "heatmap cells");
  assert.equal(await page.$$eval("figure.chart svg text.cl", t => t.filter(x => /Footwear|Intimate|Childrens|Menswear|Womens/.test(x.textContent)).length), 5, "one bar per TPC");
  assert.doesNotMatch(ov, /NaN|undefined|Infinity/);
  // style info: forecast styles that are No NCV only, by style / brand / product type, with totals that agree
  await page.click('[data-asrv="styles"]'); await page.waitForFunction(() => !document.querySelector("#main .loading")); await page.waitForTimeout(500);
  assert.deepEqual(await page.$$eval("[data-asrby]", b => b.map(x => x.textContent)), ["Brand", "Style", "Product type", "Supplier"]);
  assert.deepEqual(await page.$$eval("[data-asrsub]", b => b.map(x => x.textContent)), ["Supplier", "Brand", "Product type"]);
  const heads = await page.$$eval("table.asri thead tr.c th", t => t.map(x => x.textContent.replace(" ($000)", "")));
  assert.deepEqual(heads.slice(1, 6), ["Description", "Brand", "Product type", "Supplier", "Quintile"]);
  assert.deepEqual(heads.slice(6), ["Sales $", "Sales units", "Online sales $", "Sales $ vs LY %", "Units", "Units LY", "Units var %", "Sales $", "Sales $ LY", "Sales $ var %",
    "SOH units", "SOH units LY", "SOH units vs LY %", "SOH cost", "Inbound units", "Avg / wk, last 13 wks", "Fcst / wk, next 13 wks", "Weeks cover (fcst)", "Fwd cover incl inbound", "OOS %"]);
  const n = await page.$eval("#main", m => +m.innerText.match(/([\d,]+) styles/)[1].replace(/,/g, ""));
  assert.ok(n > 5 && n < 150, "only forecast, No NCV styles: " + n);
  // every listed style is No NCV only (fixture: clearance cycle colours are Orange / Red)
  const listed = await page.$$eval("table.asri tbody tr:not(.total)", t => t.filter(x => x.cells.length > 1).map(x => x.cells[0].textContent.trim()));
  const totOf = async () => page.$$eval("table.asri tbody tr.total td", t => t.map(x => x.textContent.trim()));
  const tStyle = await totOf();
  for (const by of ["brand", "pt", "sup"]) {
    await page.click(`[data-asrby="${by}"]`); await page.waitForTimeout(500);
    const h = await page.$$eval("table.asri thead tr.c th", t => t.map(x => x.textContent));
    assert.equal(h[0], { brand: "Brand", pt: "Product type", sup: "Supplier" }[by]);
    const tt = await totOf();
    assert.equal(tt[tt.length - 18], tStyle[tStyle.length - 18], "sales $ total agrees by " + by);
    assert.equal(tt[tt.length - 4], tStyle[tStyle.length - 4], "forecast total agrees by " + by);
    assert.equal(tt[tt.length - 6], tStyle[tStyle.length - 6], "inbound total agrees by " + by);
  }
  await page.click('[data-asrby="style"]'); await page.waitForTimeout(400);
  assert.ok(listed.length > 3);
  // subtotals: any mix of brand, product type and supplier; each level's subtotals add up to the total
  const salesCol = async () => (await page.$$eval("table.asri thead tr.c th", t => t.map(x => x.textContent))).findIndex(x => /^Sales \$/.test(x));
  const num = v => +String(v).replace(/[^\d.-]/g, "") || 0;
  for (const subs of [["brand"], ["pt", "sup"], ["brand", "pt", "sup"]]) {
    for (const k of subs) await page.click(`[data-asrsub="${k}"]`);
    await page.waitForTimeout(500);
    for (let i = 0; i < 50 && await page.$("#moreRows"); i++) { await page.click("#moreRows"); await page.waitForTimeout(100); }
    const ci = await salesCol();
    const r = await page.$$eval("table.asri tbody tr", (t, ci) => t.map(x => ({ cls: x.className, v: x.cells[ci] ? x.cells[ci].textContent : "" })), ci);
    const tot = num(r.find(x => /total/.test(x.cls)).v), top = r.filter(x => /asub/.test(x.cls) && /\bd0\b/.test(x.cls));
    assert.ok(top.length > 1, subs.join("+") + " subtotal rows");
    assert.ok(Math.abs(top.reduce((a, x) => a + num(x.v), 0) - tot) <= top.length, subs.join("+") + ": subtotals add to the total " + tot + " vs " + top.map(x => x.v).join(","));
    if (subs.length > 1) assert.ok(r.some(x => /asub/.test(x.cls) && /\bd1\b/.test(x.cls)), "nested level");
    if (subs.length === 3) {
      // nested supplier > brand > product type: the first rows are one of each level
      assert.deepEqual(r.slice(1, 4).map(x => (x.cls.match(/\bd(\d)\b/) || [])[1]), ["0", "1", "2"]);
      // hide the styles: only subtotal rows (and the total) remain
      await tap(page, '[data-asrleaf="0"]'); await page.waitForTimeout(400);
      const hid = await page.$$eval("table.asri tbody tr", t => t.map(x => x.className));
      assert.ok(hid.length > 3 && hid.every(c => /total|asub|more/.test(c)), "styles hidden");
      const ci2 = await salesCol();
      assert.equal(num(await page.$eval("table.asri tbody tr.total", (t, ci) => t.cells[ci].textContent, ci2)), tot, "total unchanged with the styles hidden");
      await tap(page, '[data-asrleaf="1"]'); await page.waitForTimeout(400);
      const [d] = await Promise.all([page.waitForEvent("download"), xlsClick(page)]);
      const buf = readFileSync(await d.path()); assert.ok(isXlsx(buf));
      assert.ok(buf.includes(Buffer.from(" total")), "subtotal rows in the export");
    }
    for (const k of subs) await page.click(`[data-asrsub="${k}"]`);
    await page.waitForTimeout(300);
  }
  // subtotals in a grouped view: product types under brands
  await page.click('[data-asrby="pt"]'); await page.click('[data-asrsub="brand"]'); await page.waitForTimeout(500);
  assert.ok((await page.$$("table.asri tr.asub")).length > 1);
  assert.equal(await page.$eval('[data-asrsub="pt"]', b => b.disabled), true, "the view's own dim can't subtotal");
  await page.click('[data-asrsub="brand"]'); await page.click('[data-asrby="style"]'); await page.waitForTimeout(400);
  await page.fill("#asrSq", "Style 1"); await page.waitForTimeout(700);
  assert.ok((await page.$$eval("table.asri tbody tr:not(.total)", t => t.filter(x => x.cells.length > 1).map(x => x.cells[1].textContent))).every(x => /Style 1/.test(x)));
  await page.fill("#asrSq", ""); await page.waitForTimeout(700);
  assert.doesNotMatch(await mainText(), /NaN|undefined|Infinity/);
  // brands sharing a first word in a class group merge (Calvin Klein Jeans / Women into Calvin Klein); The ... never merge
  const brandCol = async () => (await page.$$eval("table.asri thead tr.c th", t => t.map(x => x.textContent))).indexOf("Brand");
  const bc = await brandCol();
  const shown = await page.$$eval("table.asri tbody tr:not(.total)", (t, bc) => t.filter(x => x.cells.length > bc).map(x => x.cells[bc].textContent), bc);
  assert.ok(shown.includes("Calvin Klein"), "merged brand shown");
  assert.ok(!shown.some(b => /Calvin Klein (Jeans|Women)/.test(b)), "Calvin Klein Jeans / Women merged");
  assert.ok(shown.includes("The Grinch") || shown.includes("The Lion King"), "brands sharing only 'The' stay apart");
  assert.match(await mainText(), /merged here/);
  const tStyleM = await totOf();
  await page.click('[data-asrby="brand"]'); await page.waitForTimeout(500);
  const bnames = await page.$$eval("table.asri tbody tr:not(.total) td.first", t => t.map(x => x.textContent.trim()));
  assert.ok(bnames.includes("Calvin Klein") && !bnames.some(b => /Calvin Klein (Jeans|Women)/.test(b)), "brand view merged: " + bnames);
  const tBrandM = await totOf(); assert.equal(tBrandM[tBrandM.length - 18], tStyleM[tStyleM.length - 18], "merged brand total agrees");
  await page.click('[data-asrby="style"]'); await page.waitForTimeout(400);
  await page.fill("#asrSq", "calvin klein jeans"); await page.waitForTimeout(700);
  const found = await page.$$eval("table.asri tbody tr:not(.total)", (t, bc) => t.filter(x => x.cells.length > bc).map(x => x.cells[bc].textContent), bc);
  assert.ok(found.length && found.every(b => b === "Calvin Klein"), "search finds the original brand name");
  await page.fill("#asrSq", ""); await page.waitForTimeout(700);
  // alerts
  await page.click('[data-asrv="alerts"]'); await page.waitForTimeout(500);
  const al = await mainText();
  for (const t of ["Out of stock alerts", "opportunities", "overages"]) assert.ok(al.toLowerCase().includes(t.toLowerCase()), t);
  assert.match(al, /quintiles A and B 5(\.0)?%, C, D, E and NA 10(\.0)?%, everything else 7(\.0)?%/);
  assert.doesNotMatch(al, /NaN|undefined|Infinity/);
  await page.click('[data-asrv="overview"]'); await page.waitForTimeout(300);
  assert.deepEqual(errors, []);
});

test("Data refresh templates match the build's checks: every template passes with no missing or optional headings", async () => {
  const p = await browser.newPage({ acceptDownloads: true }); const errs = []; p.on("pageerror", e => errs.push(e.message));
  const html = readFileSync(`${OUT}/locked.html`, "utf8");
  const ids = ["location", "style", "mfp", "aged", "asr", "oos_loc", "promo", "cs"];
  const F = { ...Object.fromEntries(ids.map(id => [id, { name: id + ".xlsx", weekly: true }])),
    class_index: { name: "Class Group Index.xlsx", weekly: false }, store_index: { name: "Store Index.xlsx", weekly: false } };
  await p.route("https://dash.test/**", r => {
    const u = new URL(r.request().url());
    if (u.pathname === "/") return r.fulfill({ contentType: "text/html", body: html });
    if (u.pathname === "/api/refresh/status") return r.fulfill({ json: { files: F, outputs: {}, season: "Summer", week: "Week 18",
      current: saved(...ids, "class_index", "store_index"), live: { built: "2026-12-01T00:00:00Z", files: {} } } });
    return r.fulfill({ status: 404, body: "" });
  });
  await p.goto("https://dash.test/");
  await p.fill("#gpw", PASSWORD); await p.click("#gate button");
  await p.waitForSelector('#tabs a[href="#refresh"]', { timeout: 60000 });
  await tab(p, "refresh"); await p.waitForSelector('[data-rfin="location"]', { state: "attached" });
  const settle = () => p.waitForFunction(() => !document.querySelector(".rf-chk .pend"), null, { timeout: 30000 });
  const bad = {};
  for (const id of ids) {
    const [dl] = await Promise.all([p.waitForEvent("download"), p.click(`[data-rftpl="${id}"]`)]);
    const f = `${OUT}/template-${id}.xlsx`; await dl.saveAs(f);
    // one row of figures under the headings, as an export would have
    execFileSync("python3", ["-c", "import openpyxl,sys; wb=openpyxl.load_workbook(sys.argv[1]); ws=wb.active; ws.append([1]*ws.max_column); wb.save(sys.argv[1])", f]);
    await p.setInputFiles(`[data-rfin="${id}"]`, f); await settle();
    bad[id] = await p.$eval(`[data-rfdrop="${id}"]`, e => [...e.closest(".rf-card").querySelectorAll(".rf-chk li.warn, .rf-chk li.fail")].map(li => li.innerText));
  }
  // only the headings count here: the size and ID comparisons with the saved files don't apply to a one-row template
  const other = /than last time|not in the (Class Group|Store) Index/;
  for (const id of ids) assert.deepEqual(bad[id].filter(m => !other.test(m)), [], `${id} template`);
  assert.deepEqual(errs, []);
  await p.close();
});

test("ASR Sku list detail: builds from one row per SKU, and the Data refresh page takes it and the older layouts", async () => {
  const p = await (await browser.newContext({ acceptDownloads: true })).newPage(); const errs = []; p.on("pageerror", e => errs.push(e.message));
  const html = readFileSync(`${OUT}/skulist.html`, "utf8"), name = "ASR Sku list detail.xlsx";
  await p.route("https://dash.test/**", r => {
    const u = new URL(r.request().url());
    if (u.pathname === "/") return r.fulfill({ contentType: "text/html", body: html });
    if (u.pathname === "/api/refresh/status") return r.fulfill({ json: { files: { asr: { name, weekly: true } }, outputs: {}, season: "Summer", week: "Week 18", current: saved("asr"), live: { built: "2026-12-01T00:00:00Z", files: {} } } });
    return r.fulfill({ status: 404, body: "" });
  });
  await p.goto("https://dash.test/");
  await p.fill("#gpw", PASSWORD); await p.click("#gate button");
  await p.waitForSelector('#tabs a[href="#asr"]', { timeout: 60000 });
  await tab(p, "asr"); await p.waitForTimeout(400);
  await p.click('[data-asrv="styles"]'); await p.waitForTimeout(600);
  assert.match(await mainTextOf(p), /\d+-01/, "style colours listed");
  // the regions still come from the OOS by location file
  await p.click('[data-asrv="overview"]'); await p.waitForTimeout(400);
  assert.ok((await p.$$eval("table.asr thead th:first-child", t => t.map(x => x.textContent.trim()))).includes("Region"));
  await p.click('[data-asrv="scenario"]'); await p.waitForTimeout(400);
  const txt = await mainTextOf(p);
  assert.match(txt, /every SKU \(national\) of the ASR file/); assert.match(txt, /SKUs adjusted/i); assert.doesNotMatch(txt, /style\/locs/i);
  const card = () => p.$eval('[data-rfdrop="asr"]', e => e.closest(".rf-card").innerText);
  const settle = () => p.waitForFunction(() => !document.querySelector(".rf-chk .pend"), null, { timeout: 30000 });
  await tab(p, "refresh"); await p.waitForSelector('[data-rfin="asr"]', { state: "attached" });
  assert.match(await card(), /ASR Sku list detail\.xlsx/);
  await p.setInputFiles('[data-rfin="asr"]', `${OUT}/sc/${name}`); await settle();
  assert.match(await card(), /All 13 headings found/); assert.doesNotMatch(await card(), /Location|Missing|this is the right file/);
  for (const f of ["fixtures/ASR OOS.xlsx", "sc/ASR OOS.xlsx", "plan/ASR OOS.xlsx"]) {
    await p.setInputFiles('[data-rfin="asr"]', `${OUT}/${f}`); await settle();
    assert.match(await card(), /All 1[23] headings found/, f); assert.doesNotMatch(await card(), /Missing/, f);
  }
  assert.deepEqual(errs, []); await p.close();
});

test("campaigns: Consumer Spend Days out lists them as dates; the marketing calendar picks one or more", async () => {
  await tab(page, "consumer-spend"); await page.waitForTimeout(400);
  await page.click('[data-csv="days"]'); await page.waitForTimeout(500);
  const camp = (await page.$$eval("#csDoP option", o => o.map(x => x.value))).find(v => v.startsWith("camp:"));
  assert.ok(camp, "campaigns in the Days out date list");
  await page.selectOption("#csDoP", camp); await page.waitForTimeout(500);
  assert.match(await page.$eval("#main .toolbar h2", h => h.textContent), /Days out to .+ · /);
  await page.click('[data-csv="week"]'); await page.waitForTimeout(400);
  assert.ok(await page.$("#csCamp"), "the week view keeps its campaign picker");
  await tab(page, "marketing-calendar"); await page.waitForTimeout(600);
  const named = () => page.$$eval(".mkbar b", b => [...new Set(b.map(x => x.textContent.trim()))].sort());
  const all = await named();
  assert.ok(all.length >= 2, `campaigns on the calendar: ${all}`);
  await page.click(".mkcamp .ddb"); await page.click('[data-mkca="none"]'); await page.waitForTimeout(300);
  assert.deepEqual(await named(), [], "Clear leaves no campaign bars");
  assert.equal(await page.$eval(".mkcm", m => m.hidden), false, "the menu stays open while picking");
  const boxes = await page.$$eval("[data-mkc]", b => b.map(x => x.parentElement.textContent.trim()));
  await page.check(`[data-mkc] >> nth=0`); await page.waitForTimeout(300);
  assert.deepEqual(await named(), [boxes[0]]);
  assert.match(await page.$eval(".mkcamp .ddb", b => b.textContent), new RegExp(boxes[0]));
  await page.click('[data-mkca="all"]'); await page.waitForTimeout(300);
  assert.deepEqual(await named(), all);
  await page.keyboard.press("Escape");
});

test("opens on the executive summary even when the address names another page", async () => {
  const p = await browser.newPage();
  await p.goto(`file://${process.cwd()}/${OUT}/plain.html#brand`); await p.waitForSelector("#tabs a", { timeout: 60000 });
  await p.waitForSelector("#email", { timeout: 60000 });
  assert.equal(await p.evaluate(() => location.hash), "");
  assert.match(await p.$eval('#tabs a[aria-current="page"]', a => a.textContent), /Executive summary/);
  await p.close();
});

test("columns resize by dragging a heading's right edge; the width holds across redraws and the drag doesn't sort", async () => {
  await tab(page, "top-styles"); await page.waitForSelector("#main table.t thead tr.c th");
  const desc = () => page.evaluateHandle(() => [...document.querySelectorAll("#main table.t thead tr.c th")].find(t => t.textContent.trim() === "Description"));
  const sorted = () => page.$eval("#main table.t thead th.sorted", t => t.textContent);
  const s0 = await sorted(), r = await (await desc()).boundingBox();
  await page.mouse.move(r.x + r.width - 2, r.y + r.height / 2); await page.mouse.down();
  await page.mouse.move(r.x + r.width + 200, r.y + r.height / 2, { steps: 4 }); await page.mouse.up();
  const w = async () => page.evaluate(th => { const col = [...th.parentNode.cells].indexOf(th), row = th.closest("table").tBodies[0].rows[1];
    return [Math.round(th.getBoundingClientRect().width), Math.round(row.cells[col].getBoundingClientRect().width)]; }, await desc());
  const [thW, tdW] = await w();
  assert.ok(Math.abs(thW - (r.width + 200)) < 4, `heading ${thW} vs ${r.width + 200}`); assert.equal(tdW, thW);
  assert.equal(await sorted(), s0);
  await page.evaluate(() => [...document.querySelectorAll("#main table.t thead tr.c th")].find(t => t.textContent.trim() === "Brand").click());
  assert.equal((await w())[0], thW);
  await page.evaluate(() => localStorage.removeItem("wtdColW"));
});

test("Merchandise KPI check: sheet layout, gaps highlighted, top 10 brands by TPC, Excel export", async () => {
  const p = await browser.newPage({ viewport: { width: 1600, height: 1000 }, acceptDownloads: true }), errs = []; p.on("pageerror", e => errs.push(e.message));
  await p.goto(`file://${process.cwd()}/${OUT}/kpi.html`); await p.waitForSelector("#email", { timeout: 60000 });
  await tab(p, "kpi-check"); await p.waitForSelector("table.kpit");
  const read = () => p.$$eval("table.kpit tbody tr:not(.ksp)", rs => rs.map(r => [...r.cells].map(c => c.classList.contains("khat") ? "//" : c.textContent.trim())));
  const num = s => { const v = parseFloat(s.replace(/[(),%]/g, "")); return s.startsWith("(") ? -v : v; };
  let R = await read(); const at = (rows, l, n = 0) => rows.filter(r => r[0] === l)[n];
  assert.deepEqual(R.filter(r => /^(Total|GP2|Stock Health|Stream Mix$|Channel)/.test(r[0])).map(r => r[0]), ["Total Sales $'M", "GP2 $'M", "GP2 %", "Total Markdowns", "Total Closing SOH (Cost) $'M", "Total Intake $'M", "Stock Health", "Stream Mix", "Channel Mix"]);
  assert.ok(R.every(r => r.length === 18));
  // streams add up to the total and the variances follow from the figures shown
  const T = at(R, "Total Sales $'M");
  for (const j of [1, 2, 3, 8, 9, 10, 15, 16]) {
    const parts = ["MEB", "NB", "Concession"].map(l => num(at(R, l)[j])).reduce((a, b) => a + b, 0) + (at(R, "Unmapped") ? num(at(R, "Unmapped")[j]) : 0);
    assert.ok(Math.abs(parts - num(T[j])) < 0.25, `column ${j}: ${parts} vs ${T[j]}`);
  }
  assert.ok(Math.abs(num(T[8]) - num(T[9]) - num(T[11])) < 0.11);
  // the same sales as the Category report, YTD
  await tab(p, "category"); await p.waitForTimeout(300); await tap(p, '[data-mper="ytd"]'); await p.waitForTimeout(300);
  const cat = num(await p.$eval("#main tr.total td:nth-child(2)", e => e.textContent)) / 1000; // Sales $000, TY
  await tab(p, "kpi-check"); await p.waitForSelector("table.kpit");
  assert.ok(Math.abs(cat - num(T[8])) < 0.06);
  // what the uploads can't give is highlighted, not blank or zero
  assert.equal(at(R, "Stockturn p.a. (rolling 52 weeks)")[2], "No data"); assert.ok(num(at(R, "Stockturn p.a. (rolling 52 weeks)")[1]) > 0); assert.ok(num(at(R, "GMROI (rolling 52 weeks)")[15]) > 0);
  const onl = at(R, "Online Sales $'M"), bm = at(R, "B&M Sales $'M");
  assert.equal(onl[9], "No data"); assert.ok(Math.abs(num(onl[8]) + num(bm[8]) - num(T[8])) < 0.11);
  assert.match(await p.$eval("#kpiGaps", e => e.innerText), /budget by channel[\s\S]*no budget or forecast by brand/);
  // an earlier month: a full month, with no online history
  const opts = await p.$$eval("#kpiM option", o => o.map(x => x.value)); assert.ok(opts.length > 2);
  await p.selectOption("#kpiM", opts[1]); await p.waitForTimeout(300); R = await read();
  assert.equal(at(R, "Online Sales $'M")[8], "No data"); assert.ok(num(at(R, "Total Sales $'M")[8]) < num(T[8]));
  await p.selectOption("#kpiM", opts[0]); await p.waitForTimeout(300);
  // brands: three streams, ranked, narrowed by the TPC picked
  const brands = () => p.$$eval(".kbr", ss => ss.map(s => ({ h: s.querySelector("h3").firstChild.textContent, v: [...s.querySelectorAll("tbody tr:not(.total)")].map(r => +r.cells[1].textContent.replace(/[$,]/g, "")), all: +[...s.querySelectorAll("tr.total")].pop().cells[1].textContent.replace(/[$,]/g, "") })));
  const b0 = await brands(); assert.deepEqual(b0.map(b => b.h), ["Top 10 National Brands", "Top 10 MEBs", "Top 10 Concessions"]);
  for (const b of b0) { assert.ok(b.v.length > 0 && b.v.length <= 10); assert.deepEqual(b.v, [...b.v].sort((x, y) => y - x)); }
  await p.selectOption("#kpiT", { index: 1 }); await p.waitForTimeout(300);
  const b1 = await brands(); assert.ok(b1.every((b, i) => b.all < b0[i].all));
  await tap(p, "#xls"); const [d] = await Promise.all([p.waitForEvent("download"), p.click("#xlsGo")]);
  const x = readFileSync(await d.path()); assert.ok(isXlsx(x)); const s = x.toString("latin1");
  assert.match(s, /Top 10 National Brands/); assert.match(s, /FFFFD966/); assert.match(s, /No data/);
  assert.doesNotMatch(await mainTextOf(p), /NaN|undefined|Infinity/); assert.deepEqual(errs, []);
  await p.context().close();
});

test("Merchandise KPI check: a part-year MFP doesn't pass as a full year target", async () => {
  await tab(page, "kpi-check"); await page.waitForSelector("table.kpit");
  const r = await page.$eval("table.kpit tbody tr", r => [...r.cells].map(c => c.textContent.trim()));
  assert.deepEqual(r.slice(15), ["No data", "No data", "No data"]); assert.notEqual(r[1], "No data");
});
