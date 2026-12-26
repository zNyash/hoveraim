/* HoverAim report: draws every chart from the data blob. No libraries, nothing loaded from the network.
   Untrusted text (map names) only ever goes into the page through textContent. */
"use strict";
var HA = {};

HA.fmt = function (v, digits) {
	if (v === null || v === undefined || !isFinite(v)) return "\u2013";
	return Number(v).toFixed(digits === undefined ? 1 : digits);
};

HA.el = function (tag, attrs, text) {
	var e = document.createElement(tag);
	if (attrs) for (var k in attrs) if (attrs[k] !== undefined && attrs[k] !== null) e.setAttribute(k, attrs[k]);
	if (text !== undefined && text !== null) e.textContent = String(text);
	return e;
};

HA.tiles = function (data) {
	var s = data.summary, box = document.getElementById("tiles");
	if (!box) return;
	var pen = data.pen || {};
	var hasPen = pen.has_hover && (s.pen_jump !== null || s.pen_stream !== null);
	var tiles = [
		["#details", "Plays used", HA.fmt(s.plays, 0), "", s.flagged ? s.flagged + " left out for bad sync" : "all synced"],
		["#details", "Hours logged", HA.fmt(s.hours, 1), "h", HA.fmt(s.movements, 0) + " notes measured"],
		["#aim", "Typical miss on jumps", HA.fmt(s.jump_centre_osupx, 1), "osu!px", "distance from circle centre"],
		["#aim", s.jump_along_osupx === null ? "Overshoot or short" : (s.jump_along_osupx >= 0 ? "Overshoot" : "Short"),
			s.jump_along_osupx === null ? "\u2013" : HA.fmt(Math.abs(s.jump_along_osupx), 1), "osu!px", "typical, on jumps"],
		["#pen", "Pen height, jumps / streams", hasPen ? HA.fmt(s.pen_jump, 0) + " / " + HA.fmt(s.pen_stream, 0) : "\u2013", "",
			hasPen ? "tablet steps, " + (pen.larger_is_closer ? "higher = closer" : "higher = farther") : "not reported by your tablet"],
		["#presets", "Hand shake on circles", HA.fmt(s.shake_hold_mm, 3), "mm", "while hovering a circle"],
		["#presets", "Hand shake in streams", HA.fmt(s.shake_stream_mm, 3), "mm", "sideways, during streams"]
	];
	var hasPresets = !!document.getElementById("presets");
	tiles.forEach(function (t) {
		var href = t[0] === "#presets" && !hasPresets ? null : t[0];
		var tile = HA.el(href ? "a" : "div", { "class": "tile", href: href });
		tile.appendChild(HA.el("span", { "class": "tile-label" }, t[1]));
		var v = HA.el("span", { "class": "tile-value" }, t[2]);
		if (t[3] && t[2] !== "\u2013") v.appendChild(HA.el("small", null, t[3]));
		tile.appendChild(v);
		tile.appendChild(HA.el("span", { "class": "tile-sub" }, t[4]));
		box.appendChild(tile);
	});
};

HA.boot = function () {
	var blob = document.getElementById("hoveraim-data");
	if (!blob) return;
	var data = JSON.parse(blob.textContent);
	HA.data = data;
	HA.tiles(data);
};

if (typeof document !== "undefined") {
	if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", HA.boot);
	else HA.boot();
}
if (typeof module !== "undefined") module.exports = HA;
