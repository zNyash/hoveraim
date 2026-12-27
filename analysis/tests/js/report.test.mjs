import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const HA = createRequire(import.meta.url)("../../hoveraim/report_assets/report.js");

test("ticks cover the range with nice steps", () => { assert.deepEqual(HA.ticks(0, 52, 5), [0, 10, 20, 30, 40, 50, 60]); });
test("ticks handle negative ranges", () => { assert.deepEqual(HA.ticks(-25, 25, 5), [-30, -20, -10, 0, 10, 20, 30]); });
test("ticks use 2 and 5 steps", () => {
	assert.deepEqual(HA.ticks(0, 9, 5), [0, 2, 4, 6, 8, 10]);
	assert.deepEqual(HA.ticks(0, 0.9, 4), [0, 0.2, 0.4, 0.6, 0.8, 1]);
});
test("ticks survive an empty range", () => { assert.ok(HA.ticks(5, 5, 5).length >= 2); });
test("nearest finds the closest point within reach", () => {
	assert.equal(HA.nearest([[0, 0], [10, 0]], 8, 1, 24), 1);
	assert.equal(HA.nearest([[0, 0]], 100, 100, 24), -1);
});
test("fmt shows a dash for missing values", () => { assert.equal(HA.fmt(null, 1), "–"); assert.equal(HA.fmt(3.14159, 2), "3.14"); });
test("pen height puts closer lower", () => {
	assert.ok(HA.penY(31, true) < HA.penY(12, true));
	assert.ok(HA.penY(31, false) > HA.penY(12, false));
});
test("pen height keeps unknown out", () => { assert.equal(HA.penY(null, true), null); assert.equal(HA.penY(255, true), null); });
test("inside tells points in a polygon from points outside", () => {
	const sq = [[0, 0], [10, 0], [10, 10], [0, 10]];
	assert.equal(HA.inside(sq, 5, 5), true);
	assert.equal(HA.inside(sq, 15, 5), false);
});
