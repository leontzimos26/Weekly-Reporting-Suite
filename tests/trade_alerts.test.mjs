// The trade alert scoring on its own (the pure functions between the trade-score markers in dashboard/template.html).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../dashboard/template.html", import.meta.url), "utf8");
const TA = new Function(`return ${src.match(/^const TA = (\{.*\});$/m)[1]}`)();
const { taSpread, taScore, taFlag, taAgrees, taForecast } = new Function(src.split("// trade-score:start")[1].split("// trade-score:end")[0].replace(/^[^\n]*\n/, "") + "return { taSpread, taScore, taFlag, taAgrees, taForecast };")();
const rows = growth => growth.map(x => ({ ly: 100000, ty: 100000 * (1 + x) }));
const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} vs ${b}`);

test("the agreed thresholds", () => {
  assert.deepEqual([TA.z, TA.zRun, TA.runN, TA.runOf, TA.floor], [2, 1.5, 2, 3, 10000]);
});

test("spread is the median absolute deviation x 1.4826, and one huge outlier doesn't move it", () => {
  const base = [-0.2, -0.15, -0.1, -0.05, 0, 0.05, 0.1, 0.15, 0.2];
  near(taSpread(rows(base), 10000, TA), 1.4826 * 0.1);
  near(taSpread(rows([...base.slice(0, 8), 30]), 10000, TA), 1.4826 * 0.1);
});

test("spread leaves out rows under the LY floor and exits, and needs enough peers", () => {
  const base = rows([-0.2, -0.15, -0.1, -0.05, 0, 0.05, 0.1, 0.15, 0.2]);
  near(taSpread([...base, { ly: 500, ty: 90000 }, { ly: 80000, ty: 100 }], 10000, TA), 1.4826 * 0.1);
  assert.equal(taSpread(base.slice(0, TA.minPeers - 1), 10000, TA), null);
  assert.equal(taSpread(rows(Array(12).fill(0.1)), 10000, TA), null, "no spread at all");
});

test("score is the gap to topline over the spread, with the $ that gap is worth", () => {
  const x = taScore({ ly: 200000, ty: 140000 }, -0.1, 0.1, TA); // -30% in a -10% week
  near(x.gap, -0.2); near(x.z, -2); near(x.d, -40000);
  near(taScore({ ly: 200000, ty: 184000 }, -0.06, 0.1, TA).z, -0.2); // -8% in a -6% week is normal
  assert.equal(taScore({ ly: 0, ty: 5000 }, 0, 0.1, TA), null, "no LY sales");
  assert.equal(taScore({ ly: 100000, ty: 2000 }, 0, 0.1, TA), null, "range exit");
  assert.equal(taScore({ ly: 100, ty: 80000 }, 0, 0.1, TA), null, "new range");
});

test("red and green: 2 or more, or 1.5 in 2 of the last 3 weeks, over the $ floor", () => {
  const f = (z, d, run = []) => taFlag({ z, d }, run, 10000, TA);
  assert.equal(f(-2, -20000), "high"); assert.equal(f(2, 20000), "good");
  assert.equal(f(-1.9, -20000), null); assert.equal(f(-5, -9999), null, "under the $ floor");
  assert.equal(f(-1.6, -20000, [-1.5, 0, -1.6]), "high"); assert.equal(f(1.6, 20000, [1.7, null, 1.6]), "good");
  assert.equal(f(-1.6, -20000, [0, 0, -1.6]), null, "one week only");
  assert.equal(f(-1.6, -20000, [1.8, 1.9, -1.6]), null, "earlier weeks the other way don't count");
});

test("red has to be behind forecast or LY, and green ahead of one of them", () => {
  assert.equal(taAgrees("good", { ty: 96, ly: 100 }, null), false, "down on LY, only better than topline");
  assert.equal(taAgrees("good", { ty: 96, ly: 100 }, { ty: 96, cp: 90 }), true, "ahead of forecast");
  assert.equal(taAgrees("high", { ty: 102, ly: 100 }, null), false, "up on LY");
  assert.equal(taAgrees("high", { ty: 102, ly: 100 }, { ty: 102, cp: 120 }), true, "behind forecast");
});

test("forecast shows only where the MFP holds the item with the same sales", () => {
  assert.deepEqual(taForecast({ ty: 100 }, { s_ty: 98, s_cp: 120 }), { ty: 98, cp: 120 });
  assert.equal(taForecast({ ty: 100 }, { s_ty: 60, s_cp: 120 }), null, "the MFP covers only part of it");
  assert.equal(taForecast({ ty: 100 }, { s_ty: 0, s_cp: 0 }), null, "not in the MFP");
});
