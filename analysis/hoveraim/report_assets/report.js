/* HoverAim report: draws every chart from the data blob. No libraries, nothing loaded from the network.
   Untrusted text (map names) only ever goes into the page through textContent. */
"use strict";
var HA = {};

HA.fmt = function (v, digits) {
	if (v === null || v === undefined || !isFinite(v)) return "\u2013";
	return Number(v).toFixed(digits === undefined ? 1 : digits);
};

HA.SVGNS = "http://www.w3.org/2000/svg";
HA.KINDS = ["jump", "stream", "spaced_stream", "slider", "other"];
HA.LABELS = { jump: "jumps", stream: "streams", spaced_stream: "spaced streams", slider: "after sliders", other: "other" };
HA.COLOR_VARS = { jump: "--s-jump", stream: "--s-stream", spaced_stream: "--s-spaced", slider: "--s-slider", other: "--s-other" };

/* Nice tick values (steps of 1, 2 or 5 times a power of ten) covering [min, max]. */
HA.ticks = function (min, max, count) {
	if (!isFinite(min) || !isFinite(max)) return [0, 1];
	if (max < min) { var t = min; min = max; max = t; }
	if (max === min) { var pad = Math.abs(min) * 0.5 || 1; min -= pad; max += pad; }
	var rough = (max - min) / Math.max(count || 5, 1);
	var mag = Math.pow(10, Math.floor(Math.log10(rough)));
	var norm = rough / mag;
	var step = (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag;
	var lo = Math.floor(min / step + 1e-9), hi = Math.ceil(max / step - 1e-9);
	var out = [];
	for (var i = lo; i <= hi; i++) out.push(parseFloat((i * step).toFixed(10)) + 0);
	return out.map(function (v) { return v === 0 ? 0 : v; });
};

/* Index of the point closest to (x, y) within maxDist, or -1. */
HA.nearest = function (points, x, y, maxDist) {
	var best = -1, bd = maxDist * maxDist;
	for (var i = 0; i < points.length; i++) {
		var p = points[i];
		if (!p) continue;
		var dx = p[0] - x, dy = p[1] - y, d = dx * dx + dy * dy;
		if (d <= bd) { bd = d; best = i; }
	}
	return best;
};

HA.scale = function (d0, d1, r0, r1) {
	var k = (r1 - r0) / ((d1 - d0) || 1);
	var f = function (v) { return r0 + (v - d0) * k; };
	f.invert = function (px) { return d0 + (px - r0) / k; };
	f.domain = [d0, d1];
	f.range = [r0, r1];
	return f;
};

HA.quantile = function (values, q) {
	var v = values.filter(function (x) { return x !== null && isFinite(x); }).sort(function (a, b) { return a - b; });
	if (!v.length) return null;
	var i = (v.length - 1) * q, lo = Math.floor(i), hi = Math.ceil(i);
	return v[lo] + (v[hi] - v[lo]) * (i - lo);
};

HA.signed = function (v, digits) {
	if (v === null || v === undefined || !isFinite(v)) return "\u2013";
	return (v > 0 ? "+" : v < 0 ? "\u2212" : "") + Math.abs(v).toFixed(digits === undefined ? 1 : digits);
};

HA.el = function (tag, attrs, text) {
	var e = document.createElement(tag);
	if (attrs) for (var k in attrs) if (attrs[k] !== undefined && attrs[k] !== null) e.setAttribute(k, attrs[k]);
	if (text !== undefined && text !== null) e.textContent = String(text);
	return e;
};

HA.s = function (tag, attrs, text) {
	var e = document.createElementNS(HA.SVGNS, tag);
	if (attrs) for (var k in attrs) if (attrs[k] !== undefined && attrs[k] !== null) e.setAttribute(k, attrs[k]);
	if (text !== undefined && text !== null) e.textContent = String(text);
	return e;
};

HA.css = function (name) {
	return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
};

HA.color = function (kind) { return HA.css(HA.COLOR_VARS[kind] || "--s-other"); };

HA.reduced = function () {
	return typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;
};

/* The one floating tooltip. rows: [{value, label, color}], all set with textContent. */
HA.tooltip = {
	node: null,
	get: function () { return this.node || (this.node = document.getElementById("tooltip")); },
	show: function (x, y, title, rows) {
		var t = this.get();
		if (!t) return;
		t.textContent = "";
		if (title) t.appendChild(HA.el("div", { "class": "tt-title" }, title));
		(rows || []).forEach(function (r) {
			var row = HA.el("div", { "class": "tt-row" });
			if (r.color) { var k = HA.el("span", { "class": "tt-key" }); k.style.background = r.color; row.appendChild(k); }
			row.appendChild(HA.el("span", { "class": "tt-value" }, r.value));
			if (r.label) row.appendChild(HA.el("span", { "class": "tt-label" }, r.label));
			t.appendChild(row);
		});
		var first = t.hidden;
		t.hidden = false;
		var w = t.offsetWidth, h = t.offsetHeight, vw = document.documentElement.clientWidth, vh = window.innerHeight;
		var left = x + 14, top = y + 14;
		if (left + w > vw - 8) left = x - w - 14;
		if (top + h > vh - 8) top = y - h - 14;
		left = Math.max(8, Math.min(left, vw - w - 8));
		top = Math.max(8, Math.min(top, vh - h - 8));
		t.style.transform = "translate(" + Math.round(left) + "px," + Math.round(top) + "px)";
		if (first) requestAnimationFrame(function () { t.classList.add("on"); });  // let the first fade start from 0
		else t.classList.add("on");
	},
	hide: function () {
		var t = this.get();
		if (t) t.classList.remove("on");
	}
};

/* Legend toggles: buttons with aria-pressed; colour fixed per series. series: [{id, label, color, on}] */
HA.legend = function (container, series, onToggle, label) {
	var group = HA.el("div", { "class": "ctl-group", role: "group", "aria-label": label || "Show" });
	if (label) group.appendChild(HA.el("span", { "class": "ctl-label" }, label));
	series.forEach(function (s) {
		var b = HA.el("button", { type: "button", "class": "toggle", "aria-pressed": s.on ? "true" : "false" });
		var k = HA.el("span", { "class": "key", "aria-hidden": "true" });
		k.style.setProperty("--c", s.color);
		b.appendChild(k);
		b.appendChild(document.createTextNode(s.label));
		b.addEventListener("click", function () {
			s.on = !s.on;
			b.setAttribute("aria-pressed", s.on ? "true" : "false");
			onToggle(s);
		});
		group.appendChild(b);
	});
	container.appendChild(group);
	return group;
};

/* A segmented switch: options [{id, label}], one pressed. */
HA.segmented = function (container, label, options, current, onPick) {
	var group = HA.el("div", { "class": "ctl-group", role: "group", "aria-label": label });
	group.appendChild(HA.el("span", { "class": "ctl-label" }, label));
	var seg = HA.el("div", { "class": "seg" });
	options.forEach(function (o) {
		var b = HA.el("button", { type: "button", "aria-pressed": o.id === current ? "true" : "false" }, o.label);
		b.addEventListener("click", function () {
			Array.prototype.forEach.call(seg.children, function (c) { c.setAttribute("aria-pressed", "false"); });
			b.setAttribute("aria-pressed", "true");
			onPick(o.id);
		});
		seg.appendChild(b);
	});
	group.appendChild(seg);
	container.appendChild(group);
	return group;
};

/* Whether (x, y) is inside a polygon of [x, y] points (even-odd rule). */
HA.inside = function (poly, x, y) {
	var hit = false;
	for (var i = 0, j = poly.length - 1; i < poly.length; j = i++) {
		var a = poly[i], b = poly[j];
		if ((a[1] > y) !== (b[1] > y) && x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]) hit = !hit;
	}
	return hit;
};

/* Hover-to-front: raise one series group and dim its siblings (CSS does the 150 ms fade). */
HA.front = function (svg, group) {
	if (!group) {
		svg.classList.remove("has-front");
		Array.prototype.forEach.call(svg.querySelectorAll(".series.front"), function (g) { g.classList.remove("front"); });
		return;
	}
	Array.prototype.forEach.call(svg.querySelectorAll(".series.front"), function (g) { if (g !== group) g.classList.remove("front"); });
	group.classList.add("front");
	if (group.parentNode && group.parentNode.lastElementChild !== group) {
		var top = group.parentNode.querySelector(".top-layer");
		group.parentNode.insertBefore(group, top || null);
	}
	svg.classList.add("has-front");
};

/* The "Show numbers" table: headers and rows of plain values (textContent only). */
HA.numbers = function (detailsEl, headers, rows, caption) {
	if (!detailsEl) return;
	var box = detailsEl.querySelector("div") || detailsEl;
	var wrap = HA.el("div", { "class": "table-wrap" });
	var table = HA.el("table");
	if (caption) table.appendChild(HA.el("caption", { "class": "sr-only" }, caption));
	var thead = HA.el("thead"), tr = HA.el("tr");
	headers.forEach(function (h, i) { tr.appendChild(HA.el("th", { scope: "col", "class": i ? "num" : null }, h)); });
	thead.appendChild(tr);
	table.appendChild(thead);
	var tbody = HA.el("tbody");
	rows.forEach(function (r) {
		var row = HA.el("tr");
		r.forEach(function (c, i) { row.appendChild(HA.el(i ? "td" : "th", { "class": i ? "num" : null, scope: i ? null : "row" }, c)); });
		tbody.appendChild(row);
	});
	table.appendChild(tbody);
	wrap.appendChild(table);
	if (caption) box.appendChild(HA.el("h3", null, caption));
	box.appendChild(wrap);
};

/* A section with nothing to draw: its answer line already says so; the chart, guide and table are hidden. */
HA.emptySection = function (sec) { sec.sec.classList.add("is-empty"); };

HA.empty = function (node, text) {
	node.textContent = "";
	node.appendChild(HA.el("p", { "class": "empty" }, text));
};

/* An SVG sized to its container in real pixels, plus an optional canvas under it for dense marks. */
HA.frame = function (node, height, withCanvas) {
	node.textContent = "";
	var w = Math.max(240, Math.floor(node.clientWidth || node.getBoundingClientRect().width || 600));
	var h = typeof height === "function" ? height(w) : height;
	var f = { w: w, h: h, node: node };
	if (withCanvas) {
		var c = HA.el("canvas");
		var dpr = window.devicePixelRatio || 1;
		c.width = Math.round(w * dpr); c.height = Math.round(h * dpr);
		c.style.width = w + "px"; c.style.height = h + "px";
		node.appendChild(c);
		f.canvas = c;
		f.ctx = c.getContext("2d");
		f.ctx.scale(dpr, dpr);
	}
	var svg = HA.s("svg", { viewBox: "0 0 " + w + " " + h, width: w, height: h, tabindex: "0", role: "img" });
	node.appendChild(svg);
	f.svg = svg;
	return f;
};

HA.axisX = function (g, x, ticks, y0, y1, fmt, title, f) {
	var grid = HA.s("g", { "class": "grid" });
	ticks.forEach(function (t) {
		var px = x(t);
		if (px < x.range[0] - 0.5 || px > x.range[1] + 0.5) return;
		grid.appendChild(HA.s("line", { x1: px, x2: px, y1: y0, y2: y1 }));
		g.appendChild(HA.s("text", { x: px, y: y1 + 16, "text-anchor": "middle" }, fmt ? fmt(t) : t));
	});
	g.insertBefore(grid, g.firstChild);
	if (title) g.appendChild(HA.s("text", { "class": "axis-title", x: (x.range[0] + x.range[1]) / 2, y: y1 + 34, "text-anchor": "middle" }, title));
};

HA.axisY = function (g, y, ticks, x0, x1, fmt, title) {
	var grid = HA.s("g", { "class": "grid" });
	ticks.forEach(function (t) {
		var py = y(t);
		if (py < Math.min(y.range[0], y.range[1]) - 0.5 || py > Math.max(y.range[0], y.range[1]) + 0.5) return;
		grid.appendChild(HA.s("line", { x1: x0, x2: x1, y1: py, y2: py }));
		g.appendChild(HA.s("text", { x: x0 - 8, y: py + 4, "text-anchor": "end" }, fmt ? fmt(t) : t));
	});
	g.insertBefore(grid, g.firstChild);
	if (title) {
		var cy = (y.range[0] + y.range[1]) / 2;
		g.appendChild(HA.s("text", { "class": "axis-title", transform: "translate(" + 14 + "," + cy + ") rotate(-90)", "text-anchor": "middle" }, title));
	}
};

/* Pointer + keyboard wiring shared by every chart. pick(px, py) -> {title, rows} or null, in SVG coords.
   keys: [{x, y, title, rows}] stepped through with the arrow keys while the chart has focus. */
HA.interact = function (f, pick, keys, onLeave) {
	var svg = f.svg, idx = 0;
	function local(ev) {
		var r = svg.getBoundingClientRect();
		return [(ev.clientX - r.left) * f.w / r.width, (ev.clientY - r.top) * f.h / r.height];
	}
	function move(ev) {
		var p = local(ev), got = pick(p[0], p[1]);
		if (got) HA.tooltip.show(ev.clientX, ev.clientY, got.title, got.rows);
		else HA.tooltip.hide();
	}
	svg.addEventListener("pointermove", move);
	svg.addEventListener("pointerdown", function (ev) { if (ev.pointerType !== "mouse") move(ev); });
	svg.addEventListener("pointerleave", function (ev) {
		if (ev.pointerType === "mouse") { HA.tooltip.hide(); if (onLeave) onLeave(); }
	});
	function showKey() {
		var list = typeof keys === "function" ? keys() : keys;
		if (!list || !list.length) return;
		idx = (idx + list.length) % list.length;
		var k = list[idx], r = svg.getBoundingClientRect();
		if (k.onFocus) k.onFocus();
		HA.tooltip.show(r.left + k.x * r.width / f.w, r.top + k.y * r.height / f.h, k.title, k.rows);
	}
	svg.addEventListener("focus", function () { idx = 0; showKey(); });
	svg.addEventListener("blur", function () { HA.tooltip.hide(); if (onLeave) onLeave(); });
	svg.addEventListener("keydown", function (ev) {
		if (ev.key === "ArrowRight" || ev.key === "ArrowDown") { idx++; showKey(); ev.preventDefault(); }
		else if (ev.key === "ArrowLeft" || ev.key === "ArrowUp") { idx--; showKey(); ev.preventDefault(); }
		else if (ev.key === "Escape") { HA.tooltip.hide(); if (onLeave) onLeave(); }
	});
};

HA.section = function (sid) {
	var sec = document.getElementById(sid);
	return sec && {
		sec: sec,
		controls: sec.querySelector('.controls[data-for="' + sid + '"]'),
		numbers: sec.querySelector('details.numbers[data-for="' + sid + '"]'),
		chart: function (cid) { return sec.querySelector('[data-chart="' + cid + '"]'); }
	};
};

/* Charts register here; boot draws them and redraws on width changes. */
HA.charts = [];
HA.register = function (draw) { HA.charts.push(draw); };

HA.tiles = function (data) {
	var s = data.summary, box = document.getElementById("tiles");
	if (!box) return;
	var pen = data.pen || {};
	var hasPen = pen.has_hover && (s.pen_jump !== null || s.pen_stream !== null);
	var tiles = [
		["#details", "Plays used", HA.fmt(s.plays, 0), "", s.flagged ? s.flagged + " left out for bad sync" : (s.plays ? "all synced" : "no synced plays yet")],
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

/* ---- Do you overshoot or fall short? ---------------------------------------------------------------- */
HA.aimChart = function (data) {
	var sec = HA.section("aim");
	if (!sec) return;
	var node = sec.chart("aim"), a = data.aim, maps = data.maps || [];
	if (!a.total) { HA.emptySection(sec); return; }
	var mode = "distance";
	HA.segmented(sec.controls, "Across", [{ id: "distance", label: "Jump length" }, { id: "speed", label: "Jump speed" }],
		mode, function (m) { mode = m; draw(); });
	var bandRows = function (bands, unit, digits) {
		return bands.map(function (b) {
			return [HA.fmt(b[5], digits) + "\u2013" + HA.fmt(b[6], digits) + " " + unit, HA.signed(b[1], 1),
				HA.signed(b[2], 1) + " to " + HA.signed(b[3], 1), String(b[4])];
		});
	};
	HA.numbers(sec.numbers, ["Jump length", "Typical miss (osu!px)", "Middle half of jumps", "Jumps"],
		bandRows(a.bands.distance, "osu!px", 0), "By jump length");
	HA.numbers(sec.numbers, ["Jump speed", "Typical miss (osu!px)", "Middle half of jumps", "Jumps"],
		bandRows(a.bands.speed, "osu!px/s", 0), "By jump speed");
	sec.numbers.querySelector("div").appendChild(HA.el("p", { "class": "note" },
		"Positive is past the circle centre (overshoot), negative is short. Middle half: half of the jumps in that group miss by an amount in this range."));

	function draw() {
		var f = HA.frame(node, function (w) { return Math.round(Math.max(w < 520 ? 320 : 280, Math.min(440, w * 0.5))); }, true);
		var narrow = f.w < 520, m = { l: 56, r: narrow ? 8 : 92, t: 12, b: 48 }, W = f.w, H = f.h;
		var edgeLabel = function (yy, text) {
			return narrow ? HA.s("text", { "class": "halo", x: W - m.r - 4, y: yy - 5, "text-anchor": "end" }, text) : HA.s("text", { x: W - m.r + 6, y: yy + 4 }, text);
		};
		var xi = mode === "distance" ? 0 : 1, bands = a.bands[mode];
		var pts = a.points.filter(function (p) { return p[xi] !== null && p[2] !== null; });
		var xs = pts.map(function (p) { return p[xi]; });
		var xmax = Math.max(HA.quantile(xs, 0.99) || 1, bands.length ? bands[bands.length - 1][0] : 0);
		var xt = HA.ticks(0, xmax, W < 500 ? 4 : 7);
		var x = HA.scale(0, xt[xt.length - 1], m.l, W - m.r);
		var r = a.radius || 0;
		var ylim = Math.max(r * 1.35, HA.quantile(pts.map(function (p) { return Math.abs(p[2]); }), 0.97) || 1,
			Math.max.apply(null, bands.map(function (b) { return Math.abs(b[1]) * 1.6; }).concat([1])));
		var yt = HA.ticks(-ylim, ylim, H < 340 ? 6 : 8);
		var y = HA.scale(yt[0], yt[yt.length - 1], H - m.b, m.t);
		var g = HA.s("g");
		f.svg.setAttribute("aria-label", "Scatter of " + a.total + " jumps: miss along the jump against jump " +
			(mode === "distance" ? "length" : "speed") + ", with the typical miss per group as a line. Use the arrow keys to step through the groups.");
		var x0 = m.l, x1 = W - m.r, top = y(yt[yt.length - 1]), bot = y(yt[0]), zero = y(0);
		g.appendChild(HA.s("rect", { x: x0, y: top, width: x1 - x0, height: zero - top, fill: "var(--over)", opacity: 0.08 }));
		g.appendChild(HA.s("rect", { x: x0, y: zero, width: x1 - x0, height: bot - zero, fill: "var(--short)", opacity: 0.08 }));
		HA.axisY(g, y, yt, x0, x1, function (v) { return HA.signed(v, 0).replace("+", "+"); }, "miss along the jump (osu!px)");
		HA.axisX(g, x, xt, top, bot, null, mode === "distance" ? "jump length (osu!px)" : "jump speed (osu!px/s)");
		g.appendChild(HA.s("text", { "class": "label-strong", x: x0 + 8, y: top + 16 }, "overshoot \u2191"));
		g.appendChild(HA.s("text", { "class": "label-strong", x: x0 + 8, y: bot - 8 }, "short \u2193"));
		g.appendChild(HA.s("line", { "class": "zero", x1: x0, x2: x1, y1: zero, y2: zero }));
		g.appendChild(edgeLabel(zero, "circle centre"));
		if (r && r < ylim * 1.2) {
			[r, -r].forEach(function (v) {
				if (y(v) < top || y(v) > bot) return;
				g.appendChild(HA.s("line", { "class": "edge", x1: x0, x2: x1, y1: y(v), y2: y(v) }));
				g.appendChild(edgeLabel(y(v), "circle edge"));
			});
		}
		// faint dots, on the canvas
		var ctx = f.ctx;
		ctx.fillStyle = HA.color("jump");
		ctx.globalAlpha = 0.25;
		var scr = [];
		pts.forEach(function (p, i) {
			var px = x(p[xi]), py = y(p[2]);
			if (px < x0 || px > x1 || py < top || py > bot) { scr.push(null); return; }
			ctx.beginPath(); ctx.arc(px, py, 2, 0, 6.2832); ctx.fill();
			scr.push([px, py]);
		});
		ctx.globalAlpha = 1;
		// median line on top
		var line = HA.s("g", { "class": "series top-layer" });
		var bpts = bands.map(function (b) { return [x(b[0]), y(b[1])]; });
		if (bpts.length) {
			line.appendChild(HA.s("path", { d: "M" + bpts.map(function (p) { return p[0].toFixed(1) + "," + p[1].toFixed(1); }).join("L"),
				fill: "none", stroke: "var(--surface)", "stroke-width": 6, "stroke-linejoin": "round", opacity: 0.8 }));
			line.appendChild(HA.s("path", { d: "M" + bpts.map(function (p) { return p[0].toFixed(1) + "," + p[1].toFixed(1); }).join("L"),
				fill: "none", stroke: "var(--text)", "stroke-width": 2.5, "stroke-linejoin": "round" }));
			bpts.forEach(function (p) { line.appendChild(HA.s("circle", { cx: p[0], cy: p[1], r: 4, fill: "var(--text)", stroke: "var(--layer-1)", "stroke-width": 1.5 })); });
			var last = bpts[bpts.length - 1];
			var ly = Math.min(Math.max(last[1] - 10, top + 12), bot - 4);
			if (Math.abs(ly - zero) < 12) ly = last[1] < zero ? zero - 14 : zero + 18;
			line.appendChild(narrow ? HA.s("text", { "class": "label-strong halo", x: last[0], y: last[1] + 18, "text-anchor": "end" }, "typical miss")
				: HA.s("text", { "class": "label-strong", x: Math.min(last[0] + 8, x1 + 6), y: ly }, "typical miss"));
		}
		g.appendChild(line);
		f.svg.appendChild(g);
		var unit = mode === "distance" ? "osu!px" : "osu!px/s";
		function bandTip(i) {
			var b = bands[i];
			return { title: (mode === "distance" ? "Jumps " : "Jumps at ") + HA.fmt(b[5], 0) + "\u2013" + HA.fmt(b[6], 0) + " " + unit,
				rows: [{ value: HA.signed(b[1], 1) + " osu!px", label: "typical miss", color: HA.css("--text") },
					{ value: HA.signed(b[2], 1) + " to " + HA.signed(b[3], 1), label: "middle half of jumps" },
					{ value: String(b[4]), label: "jumps" }] };
		}
		HA.interact(f, function (px, py) {
			var bi = HA.nearest(bpts, px, py, 16);
			if (bi >= 0) return bandTip(bi);
			var di = HA.nearest(scr, px, py, 24);
			if (di < 0) return null;
			var p = pts[di], name = maps[p[3]];
			return { title: name || "Jump", rows: [
				{ value: HA.signed(p[2], 1) + " osu!px", label: p[2] >= 0 ? "past the centre" : "short of the centre", color: HA.color("jump") },
				{ value: HA.fmt(p[0], 0) + " osu!px", label: "jump length" },
				{ value: HA.fmt(p[1], 0) + " osu!px/s", label: "jump speed" }] };
		}, function () {
			return bpts.map(function (p, i) { var t = bandTip(i); t.x = p[0]; t.y = p[1]; return t; });
		});
		if (a.total > a.points.length) {
			node.appendChild(HA.el("p", { "class": "note" }, "Showing " + a.points.length + " of " + a.total + " jumps as dots; the line uses all of them."));
		}
	}
	return draw;
};

/* ---- Where in the circle do you hit? ------------------------------------------------------------------ */
HA.circleChart = function (data) {
	var sec = HA.section("circle");
	if (!sec) return;
	var c = data.circle, kinds = ["jump", "stream", "spaced_stream"].filter(function (k) { return c[k] && c[k].total; });
	var nodes = [sec.chart("circle-along"), sec.chart("circle-screen")];
	if (!kinds.length) { HA.emptySection(sec); return; }
	var series = kinds.map(function (k, i) { return { id: k, label: HA.LABELS[k], color: HA.color(k), on: k === "jump" || (i === 0) }; });
	HA.legend(sec.controls, series, function () { draw(); }, "Show");
	var pct = function (v) { return v === null ? "\u2013" : HA.signed(v * 100, 0) + "%"; };
	HA.numbers(sec.numbers, ["Kind", "Hits", "Along the jump", "Beside the path", "Screen x", "Screen y"],
		kinds.map(function (k) {
			var d = c[k];
			return [HA.LABELS[k], String(d.total), pct(d.mean_along[0]), pct(d.mean_along[1]), pct(d.mean_screen[0]), pct(d.mean_screen[1])];
		}), "Average hit point, as a share of the circle's radius");
	sec.numbers.querySelector("div").appendChild(HA.el("p", { "class": "note" },
		"Along the jump: positive is past the centre, negative is short. Beside the path: positive is to the right of the direction you were moving. Screen: positive is right and down."));
	var LIM = 1.8, CELLS = 18;

	function view(node, which) {
		var f = HA.frame(node, function (w) { return Math.min(w, 440); }, true);
		var S = Math.min(f.w, f.h), pad = 28, ox = (f.w - S) / 2;
		var sx = HA.scale(-LIM, LIM, ox + pad, ox + S - pad), sy = HA.scale(-LIM, LIM, pad, S - pad);
		// along view: up = along the jump, right = right of the path; screen view: as on screen (y down)
		var px = function (p) { return which === "along" ? sx(p[1]) : sx(p[2]); };
		var py = function (p) { return which === "along" ? sy(-p[0]) : sy(p[3]); };
		var on = series.filter(function (s) { return s.on; });
		var ctx = f.ctx, total = 0, grid = [];
		for (var i = 0; i < CELLS * CELLS; i++) grid.push(0);
		on.forEach(function (s) { total += c[s.id].points.length; });
		var alpha = Math.max(0.05, Math.min(0.55, 120 / Math.max(total, 1)));
		ctx.save();
		ctx.beginPath(); ctx.rect(sx.range[0], sy.range[0], sx.range[1] - sx.range[0], sy.range[1] - sy.range[0]); ctx.clip();
		on.forEach(function (s) {
			ctx.fillStyle = s.color; ctx.globalAlpha = alpha;
			c[s.id].points.forEach(function (p) {
				var X = px(p), Y = py(p);
				ctx.beginPath(); ctx.arc(X, Y, 1.8, 0, 6.2832); ctx.fill();
				var gx = Math.floor((X - sx.range[0]) / (sx.range[1] - sx.range[0]) * CELLS),
					gy = Math.floor((Y - sy.range[0]) / (sy.range[1] - sy.range[0]) * CELLS);
				if (gx >= 0 && gx < CELLS && gy >= 0 && gy < CELLS) grid[gy * CELLS + gx]++;
			});
		});
		ctx.restore();
		var g = HA.s("g"), cx = sx(0), cy = sy(0), rr = sx(1) - sx(0);
		g.appendChild(HA.s("rect", { x: sx.range[0], y: sy.range[0], width: sx.range[1] - sx.range[0], height: sy.range[1] - sy.range[0],
			fill: "none", stroke: "var(--layer-3)" }));
		g.appendChild(HA.s("circle", { cx: cx, cy: cy, r: rr, fill: "none", stroke: "var(--text)", "stroke-width": 1.5, opacity: 0.85 }));
		g.appendChild(HA.s("line", { x1: cx - 8, x2: cx + 8, y1: cy, y2: cy, stroke: "var(--text)", "stroke-width": 1.5 }));
		g.appendChild(HA.s("line", { x1: cx, x2: cx, y1: cy - 8, y2: cy + 8, stroke: "var(--text)", "stroke-width": 1.5 }));
		g.appendChild(HA.s("text", { x: cx + rr * 0.72 + 4, y: cy - rr * 0.72 - 4 }, "circle edge"));
		var lab = which === "along" ? ["overshoot \u2191", "short \u2193", "\u2190 left of path", "right of path \u2192"] : ["up", "down", "\u2190 left", "right \u2192"];
		g.appendChild(HA.s("text", { "class": "label-strong", x: cx, y: sy.range[0] - 10, "text-anchor": "middle" }, lab[0]));
		g.appendChild(HA.s("text", { "class": "label-strong", x: cx, y: sy.range[1] + 18, "text-anchor": "middle" }, lab[1]));
		g.appendChild(HA.s("text", { "class": "label-strong", x: sx.range[0] + 6, y: cy - 8 }, lab[2]));
		g.appendChild(HA.s("text", { "class": "label-strong", x: sx.range[1] - 6, y: cy - 8, "text-anchor": "end" }, lab[3]));
		var marks = [];
		on.forEach(function (s) {
			var d = c[s.id], m = which === "along" ? d.mean_along : d.mean_screen;
			if (m[0] === null) return;
			var p = which === "along" ? [m[0], m[1], 0, 0] : [0, 0, m[0], m[1]];
			var X = px(p), Y = py(p);
			g.appendChild(HA.s("circle", { cx: X, cy: Y, r: 9, fill: "none", stroke: "var(--text)", "stroke-width": 1.5 }));
			g.appendChild(HA.s("circle", { cx: X, cy: Y, r: 5, fill: s.color, stroke: "var(--layer-1)", "stroke-width": 1.5 }));
			var words = which === "along"
				? [HA.signed(m[0] * 100, 0) + "% of the radius", m[0] >= 0 ? "past the centre" : "short", HA.signed(m[1] * 100, 0) + "%", m[1] >= 0 ? "to the right of the path" : "to the left of the path"]
				: [HA.signed(m[0] * 100, 0) + "% of the radius", m[0] >= 0 ? "right" : "left", HA.signed(m[1] * 100, 0) + "%", m[1] >= 0 ? "down" : "up"];
			marks.push({ x: X, y: Y, title: "Average hit, " + s.label, rows: [
				{ value: words[0], label: words[1], color: s.color }, { value: words[2], label: words[3] },
				{ value: String(d.total), label: "hits" }] });
		});
		f.svg.appendChild(g);
		f.svg.setAttribute("aria-label", (which === "along" ? "Hits inside the circle, turned so the jump goes up" : "Hits inside the circle as seen on screen") +
			". Use the arrow keys to read each average hit.");
		HA.interact(f, function (X, Y) {
			var mi = HA.nearest(marks.map(function (k) { return [k.x, k.y]; }), X, Y, 12);
			if (mi >= 0) return marks[mi];
			var gx = Math.floor((X - sx.range[0]) / (sx.range[1] - sx.range[0]) * CELLS),
				gy = Math.floor((Y - sy.range[0]) / (sy.range[1] - sy.range[0]) * CELLS);
			if (gx < 0 || gx >= CELLS || gy < 0 || gy >= CELLS || !total) return null;
			var n = grid[gy * CELLS + gx];
			var dist = Math.hypot(sx.invert(X), sy.invert(Y));
			return { title: dist <= 1 ? "Inside the circle" : "Outside the circle", rows: [
				{ value: String(n), label: n === 1 ? "hit in this spot" : "hits in this spot" },
				{ value: (100 * n / total).toFixed(1) + "%", label: "of the hits shown" }] };
		}, function () { return marks; });
	}
	function draw() {
		if (nodes[0]) view(nodes[0], "along");
		if (nodes[1]) view(nodes[1], "screen");
	}
	return draw;
};

/* Pen height: a value plotted so that up = higher above the tablet. With larger_is_closer the tablet's number
   grows as the pen gets closer, so it is turned around. 255 (unknown) and missing values give null. */
HA.penY = function (value, largerIsCloser) {
	if (value === null || value === undefined || !isFinite(value) || value === 255) return null;
	return largerIsCloser ? -value : value;
};

/* Direct labels at line ends, pushed apart so they never overlap. items: [{y, ...}] */
HA.spread = function (items, gap, lo, hi) {
	items.sort(function (a, b) { return a.y - b.y; });
	for (var i = 1; i < items.length; i++) if (items[i].y - items[i - 1].y < gap) items[i].y = items[i - 1].y + gap;
	var over = items.length ? items[items.length - 1].y - hi : 0;
	if (over > 0) for (var j = items.length - 1; j >= 0; j--) {
		items[j].y -= over;
		if (j > 0 && items[j].y - items[j - 1].y >= gap) break;
		if (j > 0) over = items[j - 1].y - (items[j].y - gap); else break;
		if (over <= 0) break;
	}
	items.forEach(function (it) { it.y = Math.max(lo, it.y); });
	return items;
};

/* ---- Do you drift sideways? ------------------------------------------------------------------------- */
HA.sidewaysChart = function (data) {
	var sec = HA.section("sideways");
	if (!sec) return;
	var node = sec.chart("sideways"), sw = data.sideways;
	var kinds = ["stream", "spaced_stream", "jump"].filter(function (k) { return sw[k]; });
	if (!kinds.length) { HA.emptySection(sec); return; }
	var series = kinds.map(function (k) { return { id: k, label: HA.LABELS[k], color: HA.color(k), on: true }; });
	HA.legend(sec.controls, series, function () { draw(); }, "Show");
	HA.numbers(sec.numbers, ["Kind", "Notes", "Typical drift (osu!px)", "Middle half of notes (osu!px)", "Width (osu!px)"],
		kinds.map(function (k) {
			var d = sw[k];
			return [HA.LABELS[k], String(d.n), HA.signed(d.median, 1), HA.signed(d.q1, 1) + " to " + HA.signed(d.q3, 1), HA.fmt(d.q3 - d.q1, 1)];
		}));
	sec.numbers.querySelector("div").appendChild(HA.el("p", { "class": "note" }, "Negative is to the left of the line from the previous note, positive to the right."));

	function draw() {
		var on = series.filter(function (s) { return s.on; });
		var f = HA.frame(node, function (w) { return Math.round(Math.max(260, Math.min(360, w * 0.36))) + on.length * 22; });
		var m = { l: 16, r: 16, t: 24, b: 48 }, W = f.w, H = f.h;
		var bandsH = on.length * 22, plotB = H - m.b - bandsH - 8;
		var xs = sw[kinds[0]].xs, lim = Math.abs(xs[0]);
		var xt = HA.ticks(-lim, lim, W < 500 ? 4 : 8);
		var x = HA.scale(-lim, lim, m.l, W - m.r);
		var ymax = 0;
		on.forEach(function (s) { sw[s.id].density.forEach(function (v) { if (v > ymax) ymax = v; }); });
		var y = HA.scale(0, ymax * 1.08 || 1, plotB, m.t);
		var g = HA.s("g");
		var grid = HA.s("g", { "class": "grid" });
		xt.forEach(function (t) {
			if (x(t) < m.l - 0.5 || x(t) > W - m.r + 0.5) return;
			grid.appendChild(HA.s("line", { x1: x(t), x2: x(t), y1: m.t, y2: H - m.b }));
			g.appendChild(HA.s("text", { x: x(t), y: H - m.b + 16, "text-anchor": "middle" }, HA.signed(t, 0)));
		});
		g.appendChild(grid);
		g.appendChild(HA.s("text", { "class": "axis-title", x: W / 2, y: H - m.b + 34, "text-anchor": "middle" }, "osu!px to the side of the path"));
		g.appendChild(HA.s("text", { "class": "label-strong", x: m.l, y: m.t - 8 }, "\u2190 left of the path"));
		g.appendChild(HA.s("text", { "class": "label-strong", x: W - m.r, y: m.t - 8, "text-anchor": "end" }, "right of the path \u2192"));
		g.appendChild(HA.s("line", { "class": "zero", x1: x(0), x2: x(0), y1: m.t, y2: H - m.b }));
		g.appendChild(HA.s("text", { x: x(0), y: m.t - 8, "text-anchor": "middle" }, "on the path"));
		var r = sw.radius;
		if (r && r < lim) [r, -r].forEach(function (v) {
			g.appendChild(HA.s("line", { "class": "edge", x1: x(v), x2: x(v), y1: m.t, y2: plotB }));
			g.appendChild(HA.s("text", { x: x(v) + (v > 0 ? 6 : -6), y: m.t + 12, "text-anchor": v > 0 ? "start" : "end" }, "circle edge"));
		});
		g.appendChild(HA.s("line", { x1: m.l, x2: W - m.r, y1: plotB, y2: plotB, stroke: "var(--layer-4)" }));
		var curves = HA.s("g"), groups = {};
		on.forEach(function (s) {
			var d = sw[s.id], gs = HA.s("g", { "class": "series", "data-kind": s.id });
			var pts = d.xs.map(function (xv, i) { return x(xv).toFixed(1) + "," + y(d.density[i]).toFixed(1); });
			gs.appendChild(HA.s("path", { d: "M" + x(d.xs[0]) + "," + plotB + "L" + pts.join("L") + "L" + x(d.xs[d.xs.length - 1]) + "," + plotB + "Z",
				fill: s.color, opacity: 0.12 }));
			gs.appendChild(HA.s("path", { d: "M" + pts.join("L"), fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round" }));
			curves.appendChild(gs);
			groups[s.id] = gs;
		});
		g.appendChild(curves);
		// one "most notes land here" bar per kind, under the curves
		on.forEach(function (s, i) {
			var d = sw[s.id], yy = plotB + 14 + i * 22;
			g.appendChild(HA.s("line", { x1: m.l, x2: W - m.r, y1: yy, y2: yy, stroke: "var(--layer-2)", "stroke-width": 1 }));
			g.appendChild(HA.s("rect", { x: x(d.q1), y: yy - 4, width: Math.max(2, x(d.q3) - x(d.q1)), height: 8, rx: 2, fill: s.color }));
			g.appendChild(HA.s("circle", { cx: x(d.median), cy: yy, r: 3.5, fill: "var(--text)", stroke: "var(--layer-1)", "stroke-width": 1 }));
			var txt = (i === 0 ? "most notes land here, " : "") + HA.fmt(d.q3 - d.q1, 0) + " osu!px wide (" + s.label + ")";
			var right = x(d.q3) + 8, anchor = "start", tx = right;
			if (right + txt.length * 6 > W - m.r) { tx = x(d.q1) - 8; anchor = "end"; }
			g.appendChild(HA.s("text", { x: tx, y: yy + 4, "text-anchor": anchor }, txt));
		});
		f.svg.appendChild(g);
		f.svg.setAttribute("aria-label", "Where notes land to the side of the path, one curve per kind of note. Use the arrow keys to read each kind.");
		function tip(k) {
			var d = sw[k], s = series.filter(function (q) { return q.id === k; })[0];
			return { title: HA.LABELS[k].charAt(0).toUpperCase() + HA.LABELS[k].slice(1), rows: [
				{ value: HA.signed(d.median, 1) + " osu!px", label: "typical drift" + (Math.abs(d.median) < 0.5 ? " (on the path)" : d.median > 0 ? " (right)" : " (left)"), color: s.color },
				{ value: HA.fmt((d.q3 - d.q1) / 2, 1) + " osu!px", label: "to either side for the middle half" },
				{ value: String(d.n), label: "notes" }] };
		}
		HA.interact(f, function (px, py) {
			if (px < m.l || px > W - m.r || py > H - m.b) { HA.front(f.svg, null); return null; }
			var xv = x.invert(px), best = null, bd = 1e9;
			on.forEach(function (s, i) {
				var d = sw[s.id];
				var yy = py > plotB + 4 ? Math.abs(py - (plotB + 14 + i * 22)) :
					Math.abs(py - y(d.density[Math.max(0, Math.min(100, Math.round((xv + lim) / (2 * lim) * 100)))]));
				if (yy < bd) { bd = yy; best = s.id; }
			});
			if (best === null || bd > 28) { HA.front(f.svg, null); return null; }
			HA.front(f.svg, groups[best]);
			return tip(best);
		}, function () {
			return on.map(function (s) {
				var d = sw[s.id], i = d.density.indexOf(Math.max.apply(null, d.density)), t = tip(s.id);
				t.x = x(d.xs[i]); t.y = y(d.density[i]);
				t.onFocus = function () { HA.front(f.svg, groups[s.id]); };
				return t;
			});
		}, function () { HA.front(f.svg, null); });
	}
	return draw;
};

/* ---- How close to the tablet do you hold the pen? ----------------------------------------------------- */
HA.penCharts = function (data) {
	var sec = HA.section("pen");
	if (!sec) return;
	var p = data.pen, close = p.larger_is_closer;
	var nodes = { main: sec.chart("pen"), acc: sec.chart("pen-accuracy"), shake: sec.chart("pen-shake") };
	if (!p.has_hover) {
		HA.emptySection(sec);
		return;
	}
	var kinds = HA.KINDS.filter(function (k) { return p.kinds[k]; });
	var line = function (k) { return p.kinds[k].mean || p.kinds[k].median; };
	var series = kinds.map(function (k) { return { id: k, label: HA.LABELS[k], color: HA.color(k), on: true }; });
	var mode = "all", pick = [kinds[0], kinds[1] || kinds[0]];
	if (kinds.length) {
		HA.legend(sec.controls, series, function () { draw(); }, "Show");
		if (kinds.length > 1) {
			var cmp = HA.el("div", { "class": "ctl-group" });
			HA.segmented(cmp, "View", [{ id: "all", label: "All lines" }, { id: "compare", label: "Compare two" }], mode, function (v) {
				mode = v; selects.hidden = v !== "compare"; draw();
			});
			var selects = HA.el("div", { "class": "ctl-group compare-picks" });
			selects.hidden = true;
			[0, 1].forEach(function (i) {
				var sel = HA.el("select", { "aria-label": i ? "Second line" : "First line" });
				kinds.forEach(function (k) { var o = HA.el("option", { value: k }, HA.LABELS[k]); if (k === pick[i]) o.selected = true; sel.appendChild(o); });
				sel.addEventListener("change", function () { pick[i] = sel.value; draw(); });
				if (i) selects.appendChild(HA.el("span", { "class": "ctl-label" }, "vs"));
				selects.appendChild(sel);
			});
			cmp.appendChild(selects);
			sec.controls.appendChild(cmp);
		}
		HA.numbers(sec.numbers, ["ms from the hit"].concat(kinds.map(function (k) { return HA.LABELS[k]; })),
			p.offsets.map(function (o, i) { return [String(o)].concat(kinds.map(function (k) { return HA.fmt(line(k)[i], 1); })); }),
			"Average pen height (tablet steps" + (close ? ", higher number = closer to the tablet)" : ")"));
	}
	if (p.accuracy.length) HA.numbers(sec.numbers, ["Pen height (steps)", "Typical distance from centre (osu!px)", "Middle half of hits", "Hits"],
		p.accuracy.map(function (b) { return [b[0] + "\u2013" + b[1], HA.fmt(b[2], 1), HA.fmt(b[3], 1) + " to " + HA.fmt(b[4], 1), String(b[5])]; }), "Accuracy by pen height");
	if (p.shake.length) HA.numbers(sec.numbers, ["Pen height (steps)", "Hand shake (mm)"],
		p.shake.map(function (b) { return [b[0] + "\u2013" + (b[0] + 1), HA.fmt(b[1], 4)]; }), "Hand shake by pen height");

	var limitRaw = p.limit !== undefined ? p.limit : null; // the closest reading the tablet gave: its limit near the surface
	if (limitRaw === null) kinds.forEach(function (k) { p.kinds[k].q3.concat(line(k)).forEach(function (v) {
		var h = HA.penY(v, close); if (h !== null && (limitRaw === null || HA.penY(limitRaw, close) > h)) limitRaw = v; }); });

	var steps = function (h) { return String(Math.abs(Math.round(h))); };

	function drawMain() {
		var node = nodes.main;
		if (!kinds.length) { HA.empty(node, "Not enough pen height data around notes yet."); return; }
		var shown = mode === "compare" ? series.filter(function (s) { return s.id === pick[0] || s.id === pick[1]; }) : series.filter(function (s) { return s.on; });
		var f = HA.frame(node, function (w) { return Math.round(Math.max(260, Math.min(400, w * 0.42))); });
		var narrow = f.w < 560, m = { l: 56, r: narrow ? 12 : 112, t: 16, b: 48 }, W = f.w, H = f.h, off = p.offsets;
		var lo = HA.penY(limitRaw, close), hi = lo + 2;
		shown.forEach(function (s) { line(s.id).forEach(function (v) { var h = HA.penY(v, close); if (h !== null) hi = Math.max(hi, h); }); });
		hi = Math.ceil(hi + 0.5);
		var x = HA.scale(off[0], off[off.length - 1], m.l, W - m.r), y = HA.scale(lo, hi, H - m.b, m.t);
		var yt = HA.ticks(lo, hi, 5).filter(function (t) { return t >= lo - 1e-9 && t <= hi + 1e-9 && Math.round(t) === t; });
		var g = HA.s("g");
		HA.axisY(g, y, yt, m.l, W - m.r, steps, "pen height above the tablet (steps)");
		HA.axisX(g, x, HA.ticks(off[0], off[off.length - 1], W < 500 ? 4 : 6), m.t, H - m.b, function (t) { return (t > 0 ? "+" : "") + t; }, "ms from the moment you hit the note");
		g.appendChild(HA.s("line", { "class": "zero", x1: x(0), x2: x(0), y1: m.t, y2: H - m.b }));
		g.appendChild(HA.s("text", { "class": "label-strong", x: x(0) + 6, y: m.t + 12 }, "hit"));
		g.appendChild(HA.s("line", { x1: m.l, x2: W - m.r, y1: y(lo), y2: y(lo), stroke: "var(--layer-5)", "stroke-width": 1.5 }));
		g.appendChild(HA.s("text", { x: m.l + 6, y: y(lo) - 6 }, "near the surface (the tablet's limit)"));
		g.appendChild(narrow ? HA.s("text", { x: W - m.r - 4, y: m.t + 12, "text-anchor": "end" }, "\u2191 higher")
			: HA.s("text", { x: W - m.r + 8, y: m.t + 4 }, "\u2191 higher"));
		var lines = HA.s("g"), groups = {}, path = {};
		var pointsOf = function (k) { return off.map(function (o, i) { var h = HA.penY(line(k)[i], close); return h === null ? null : [x(o), y(h)]; }); };
		var dpath = function (pts) { var d = "", pen = false; pts.forEach(function (q) { if (!q) { pen = false; return; } d += (pen ? "L" : "M") + q[0].toFixed(1) + "," + q[1].toFixed(1); pen = true; }); return d; };
		if (mode === "compare" && shown.length === 2) {
			var a = pointsOf(shown[0].id), b = pointsOf(shown[1].id), d = "";
			var both = a.map(function (q, i) { return q && b[i] ? [q, b[i]] : null; }).filter(Boolean);
			if (both.length > 1) {
				d = "M" + both.map(function (q) { return q[0][0].toFixed(1) + "," + q[0][1].toFixed(1); }).join("L") + "L" +
					both.slice().reverse().map(function (q) { return q[1][0].toFixed(1) + "," + q[1][1].toFixed(1); }).join("L") + "Z";
				lines.appendChild(HA.s("path", { d: d, fill: "var(--text)", opacity: 0.12 }));
			}
		}
		shown.forEach(function (s) {
			var gs = HA.s("g", { "class": "series", "data-kind": s.id });
			var q1 = off.map(function (o, i) { var h = HA.penY(p.kinds[s.id].q1[i], close); return h === null ? null : [x(o), y(Math.max(lo, Math.min(hi, h)))]; });
			var q3 = off.map(function (o, i) { var h = HA.penY(p.kinds[s.id].q3[i], close); return h === null ? null : [x(o), y(Math.max(lo, Math.min(hi, h)))]; });
			var band = q1.filter(Boolean).length > 1 && q3.filter(Boolean).length > 1 ?
				"M" + q1.filter(Boolean).map(function (q) { return q[0].toFixed(1) + "," + q[1].toFixed(1); }).join("L") + "L" +
				q3.filter(Boolean).reverse().map(function (q) { return q[0].toFixed(1) + "," + q[1].toFixed(1); }).join("L") + "Z" : "";
			if (band) gs.appendChild(HA.s("path", { "class": "band", d: band, fill: s.color, opacity: 0 }));
			path[s.id] = pointsOf(s.id);
			gs.appendChild(HA.s("path", { d: dpath(path[s.id]), fill: "none", stroke: "var(--layer-1)", "stroke-width": 5, "stroke-linejoin": "round" }));
			// after sliders is dashed: orange and yellow sit close, so it never rests on colour alone
			gs.appendChild(HA.s("path", { d: dpath(path[s.id]), fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round",
				"stroke-dasharray": s.id === "slider" ? "6 3" : null }));
			lines.appendChild(gs);
			groups[s.id] = gs;
		});
		g.appendChild(lines);
		// direct labels at the right end, spread so none overlap
		var labels = shown.map(function (s) {
			var pts = path[s.id].filter(Boolean), last = pts[pts.length - 1];
			return last ? { y: last[1] + 4, x: last[0], s: s } : null;
		}).filter(Boolean);
		if (narrow) labels = [];
		HA.spread(labels, 14, m.t + 10, H - m.b);
		labels.forEach(function (l) { g.appendChild(HA.s("text", { x: l.x + 8, y: l.y, fill: l.s.color, style: "fill:" + l.s.color + ";font-weight:600" }, l.s.label)); });
		var cross = HA.s("line", { "class": "crosshair", y1: m.t, y2: H - m.b, x1: -10, x2: -10, opacity: 0 });
		g.appendChild(cross);
		f.svg.appendChild(g);
		f.svg.setAttribute("aria-label", "Pen height from 150 ms before to 150 ms after each hit, one line per kind of note. Use the arrow keys to move along the time axis.");
		function at(i, front) {
			cross.setAttribute("x1", x(off[i])); cross.setAttribute("x2", x(off[i])); cross.setAttribute("opacity", 0.6);
			var rows = shown.map(function (s) {
				var v = line(s.id)[i];
				return { value: v === null ? "\u2013" : HA.fmt(v, 1) + " steps", label: s.label + " (average)", color: s.color, h: HA.penY(v, close) };
			}).sort(function (a, b) { return (b.h === null ? -1e9 : b.h) - (a.h === null ? -1e9 : a.h); });
			if (front) {
				var k = p.kinds[front];
				rows.push({ value: HA.fmt(k.q1[i], 0) + "\u2013" + HA.fmt(k.q3[i], 0), label: "middle half, " + HA.LABELS[front] });
			}
			return { title: (off[i] === 0 ? "At the hit" : (off[i] < 0 ? -off[i] + " ms before the hit" : off[i] + " ms after the hit")), rows: rows };
		}
		function setFront(k) {
			Array.prototype.forEach.call(f.svg.querySelectorAll(".band"), function (b) { b.setAttribute("opacity", 0); });
			if (!k) { HA.front(f.svg, null); return; }
			HA.front(f.svg, groups[k]);
			var b = groups[k].querySelector(".band");
			if (b) b.setAttribute("opacity", 0.14);
		}
		HA.interact(f, function (px, py) {
			if (px < m.l - 4 || px > W - m.r + 4) { cross.setAttribute("opacity", 0); setFront(null); return null; }
			var i = Math.max(0, Math.min(off.length - 1, Math.round((x.invert(px) - off[0]) / (off[1] - off[0]))));
			var near = null, bd = 12;
			shown.forEach(function (s) { var q = path[s.id][i]; if (q && Math.abs(q[1] - py) < bd) { bd = Math.abs(q[1] - py); near = s.id; } });
			setFront(near);
			return at(i, near);
		}, function () {
			return off.map(function (o, i) { var t = at(i, null); t.x = x(o); t.y = m.t + 20; t.onFocus = function () { at(i, null); }; return t; });
		}, function () { cross.setAttribute("opacity", 0); setFront(null); });
	}

	function bandChart(node, rows, valueOf, rangeOf, yTitle, digits, tipOf, empty) {
		if (!rows.length) { HA.empty(node, empty); return; }
		var f = HA.frame(node, function (w) { return Math.round(Math.max(220, Math.min(300, w * 0.55))); });
		var m = { l: 56, r: 16, t: 28, b: 48 }, W = f.w, H = f.h;
		var hs = rows.map(function (b) { return HA.penY(b[0], close); });
		var lo = Math.min.apply(null, hs) - 1, hi = Math.max.apply(null, hs) + 1;
		var x = HA.scale(lo, hi, m.l, W - m.r);
		var top = 0;
		rows.forEach(function (b) { var r = rangeOf ? rangeOf(b) : [valueOf(b), valueOf(b)]; top = Math.max(top, r[1] || 0, valueOf(b) || 0); });
		var vals = rows.map(valueOf), cap = 4 * (HA.quantile(vals, 0.5) || 0);
		if (cap > 0 && top > cap) top = Math.max(cap, HA.quantile(vals, 0.75) * 1.5);
		var yt = HA.ticks(0, top * 1.1 || 1, 4);
		var y = HA.scale(0, yt[yt.length - 1], H - m.b, m.t);
		var g = HA.s("g");
		HA.axisY(g, y, yt, m.l, W - m.r, function (v) { return HA.fmt(v, digits); }, yTitle);
		var xt = rows.map(function (b) { return HA.penY(b[0], close); });
		var every = Math.ceil(xt.length / Math.max(2, Math.floor((W - m.l - m.r) / 44)));
		rows.forEach(function (b, i) { if (i % every === 0) g.appendChild(HA.s("text", { x: x(xt[i]), y: H - m.b + 16, "text-anchor": "middle" }, b[0] + (b[1] !== undefined && rangeOf ? "\u2013" + b[1] : ""))); });
		g.appendChild(HA.s("text", { "class": "axis-title", x: (m.l + W - m.r) / 2, y: H - m.b + 34, "text-anchor": "middle" }, "pen height (steps), higher \u2192"));
		var pts = [];
		rows.forEach(function (b, i) {
			var px = x(xt[i]);
			if (rangeOf) { var r = rangeOf(b); g.appendChild(HA.s("line", { x1: px, x2: px, y1: y(r[0]), y2: y(r[1]), stroke: HA.color("jump"), "stroke-width": 3, "stroke-linecap": "round", opacity: 0.45 })); }
			var v = valueOf(b), off = v > yt[yt.length - 1], py = y(Math.min(v, yt[yt.length - 1]));
			if (rangeOf) {
				var rr = rangeOf(b);
				if (rr[1] > yt[yt.length - 1]) g.lastChild.setAttribute("y2", y(yt[yt.length - 1]));
			}
			if (off) {
				g.appendChild(HA.s("path", { d: "M" + (px - 5) + "," + (py + 4) + "L" + px + "," + (py - 4) + "L" + (px + 5) + "," + (py + 4) + "Z", fill: "var(--text)" }));
				var nearRight = px > (m.l + W - m.r) / 2;
				g.appendChild(HA.s("text", { x: nearRight ? px - 8 : px + 8, y: py + 4, "text-anchor": nearRight ? "end" : "start" }, HA.fmt(v, digits + 1) + " (off the scale)"));
			} else g.appendChild(HA.s("circle", { cx: px, cy: py, r: 4.5, fill: "var(--text)", stroke: "var(--layer-1)", "stroke-width": 1.5 }));
			pts.push([px, py]);
		});
		// a small key in words
		var kx = m.l + 4;
		g.appendChild(HA.s("circle", { cx: kx + 4, cy: 10, r: 4, fill: "var(--text)" }));
		g.appendChild(HA.s("text", { x: kx + 12, y: 14 }, "typical"));
		if (rangeOf) {
			g.appendChild(HA.s("line", { x1: kx + 70, x2: kx + 70, y1: 4, y2: 16, stroke: HA.color("jump"), "stroke-width": 3, "stroke-linecap": "round", opacity: 0.6 }));
			g.appendChild(HA.s("text", { x: kx + 78, y: 14 }, "most hits (middle half)"));
		}
		f.svg.appendChild(g);
		f.svg.setAttribute("aria-label", yTitle + " at each pen height. Use the arrow keys to read each height.");
		HA.interact(f, function (px, py) {
			var i = HA.nearest(pts.map(function (q) { return [q[0], py]; }), px, py, 18);
			return i < 0 ? null : tipOf(rows[i]);
		}, function () { return rows.map(function (b, i) { var t = tipOf(b); t.x = pts[i][0]; t.y = pts[i][1]; return t; }); });
	}

	function draw() {
		drawMain();
		if (nodes.acc) bandChart(nodes.acc, p.accuracy, function (b) { return b[2]; }, function (b) { return [b[3], b[4]]; },
			"distance from centre (osu!px)", 0, function (b) {
				return { title: "Pen at " + b[0] + "\u2013" + b[1] + " steps", rows: [
					{ value: HA.fmt(b[2], 1) + " osu!px", label: "typical distance from centre" },
					{ value: HA.fmt(b[3], 1) + " to " + HA.fmt(b[4], 1), label: "most hits (middle half)" },
					{ value: String(b[5]), label: "hits" }] };
			}, "Not enough hits at any one height yet.");
		if (nodes.shake) bandChart(nodes.shake, p.shake.filter(function (b) { return b[1] !== null; }), function (b) { return b[1]; }, null,
			"hand shake (mm)", 3, function (b) {
				return { title: "Pen at " + b[0] + "\u2013" + (b[0] + 1) + " steps", rows: [{ value: HA.fmt(b[1], 4) + " mm", label: "hand shake" }] };
			}, "Not enough shake data at any one height yet.");
	}
	return draw;
};

/* ---- Heatmaps ------------------------------------------------------------------------------------------- */
HA.ramp = function () {
	if (HA._ramp) return HA._ramp;
	var c = document.createElement("canvas");
	c.width = 256; c.height = 1;
	var ctx = c.getContext("2d"), gr = ctx.createLinearGradient(0, 0, 256, 0);
	gr.addColorStop(0, "oklch(29% 0.035 355)");
	gr.addColorStop(0.55, "oklch(60% 0.13 355)");
	gr.addColorStop(1, "oklch(90% 0.08 355)");
	ctx.fillStyle = gr; ctx.fillRect(0, 0, 256, 1);
	HA._ramp = ctx.getImageData(0, 0, 256, 1).data;
	return HA._ramp;
};

/* A grid of counts painted into a cols x rows image (zero cells left clear). */
HA.heatImage = function (grid) {
	var rows = grid.length, cols = rows ? grid[0].length : 0, max = 0;
	grid.forEach(function (r) { r.forEach(function (v) { if (v > max) max = v; }); });
	var c = document.createElement("canvas");
	c.width = cols; c.height = rows;
	var ctx = c.getContext("2d"), img = ctx.createImageData(cols, rows), ramp = HA.ramp();
	for (var j = 0; j < rows; j++) for (var i = 0; i < cols; i++) {
		var v = grid[j][i], o = (j * cols + i) * 4;
		if (!v) continue;
		var t = Math.round(255 * Math.sqrt(v / max)) * 4;
		img.data[o] = ramp[t]; img.data[o + 1] = ramp[t + 1]; img.data[o + 2] = ramp[t + 2]; img.data[o + 3] = 255;
	}
	ctx.putImageData(img, 0, 0);
	return { canvas: c, max: max, total: grid.reduce(function (s, r) { return s + r.reduce(function (a, b) { return a + b; }, 0); }, 0) };
};

/* The heat scale in words: rarely -> often, drawn from the same ramp. */
HA.heatKey = function (g, x, y) {
	var id = "heat-ramp-" + (HA._keys = (HA._keys || 0) + 1), defs = HA.s("defs"), lg = HA.s("linearGradient", { id: id });
	[["0%", "oklch(29% 0.035 355)"], ["55%", "oklch(60% 0.13 355)"], ["100%", "oklch(90% 0.08 355)"]].forEach(function (st) {
		lg.appendChild(HA.s("stop", { offset: st[0], "stop-color": st[1] }));
	});
	defs.appendChild(lg);
	g.appendChild(defs);
	g.appendChild(HA.s("text", { x: x, y: y + 4, "text-anchor": "end" }, "rarely"));
	g.appendChild(HA.s("rect", { x: x + 6, y: y - 4, width: 64, height: 8, rx: 2, fill: "url(#" + id + ")" }));
	g.appendChild(HA.s("text", { x: x + 76, y: y + 4 }, "often"));
};

HA.handCharts = function (data) {
	var sec = HA.section("hand");
	if (!sec) return;
	var tabs = data.tablet || [], pf = data.playfield || {}, cur = 0, pfMode = "cursor", tView = "hand";
	var tNode = sec.chart("tablet"), pNode = sec.chart("playfield");
	if (!tabs.length && !(pf.cursor && pf.cursor.some(function (r) { return r.some(function (v) { return v > 0; }); }))) { HA.emptySection(sec); return; }
	if (tabs.length > 1) HA.segmented(sec.controls, "Tablet", tabs.map(function (t, i) { return { id: i, label: t.name }; }), 0,
		function (i) { cur = i; drawTablet(); });
	if (tabs.length) HA.segmented(sec.controls, "Tablet view", [{ id: "hand", label: "Where your hand goes" }, { id: "spots", label: "Aim by spot" },
		{ id: "suggest", label: "Suggested area" }], tView, function (v) { tView = v; HA.tooltip.hide(); drawTablet(); });
	var hasPf = pf.cursor && pf.cursor.some(function (r) { return r.some(function (v) { return v > 0; }); });
	if (hasPf) HA.segmented(sec.controls, "Playfield shows", [{ id: "cursor", label: "Your cursor" }, { id: "circles", label: "The circles" }],
		pfMode, function (v) { pfMode = v; drawPlayfield(); });
	tabs.forEach(function (t) {
		HA.numbers(sec.numbers, ["Play area", "Centre (mm)", "Turned", "Plays"], t.areas.map(function (a) {
			return [HA.fmt(a.w, 1) + " \u00d7 " + HA.fmt(a.h, 1) + " mm", HA.fmt(a.x, 1) + ", " + HA.fmt(a.y, 1), HA.fmt(a.rotation, 0) + "\u00b0", String(a.plays)];
		}), t.name + " (" + HA.fmt(t.w_mm, 0) + " \u00d7 " + HA.fmt(t.h_mm, 0) + " mm)" +
			(t.area_used !== null ? ", " + Math.round(t.area_used * 100) + "% of the play area used" : ""));
		if (t.spots && t.spots.some(function (r) { return r.some(function (c) { return c.n; }); }))
			HA.numbers(sec.numbers, ["Playfield", "Left", "Centre", "Right"], ["Top", "Middle", "Bottom"].map(function (n, j) {
				return [n].concat(t.spots[j].map(function (c) { return c.n ? HA.signed(c.err_mm, 2) + " mm (" + c.n + ")" : "–"; }));
			}), "Reach on jumps by spot, " + t.name + " (mm on the tablet, minus = short; jumps in brackets)");
	});
	if (hasPf) {
		var thirds = [[0, 0, 0], [0, 0, 0], [0, 0, 0]], tot = 0;
		pf.cursor.forEach(function (r, j) { r.forEach(function (v, i) { thirds[Math.min(2, Math.floor(j / 16))][Math.min(2, Math.floor(i / 21.34))] += v; tot += v; }); });
		HA.numbers(sec.numbers, ["Playfield", "Left", "Centre", "Right"], ["Top", "Middle", "Bottom"].map(function (n, j) {
			return [n].concat(thirds[j].map(function (v) { return tot ? (100 * v / tot).toFixed(1) + "%" : "\u2013"; }));
		}), "Share of cursor time in each third of the playfield");
	}

	function drawTablet() {
		var t = tabs[cur];
		if (!t) { HA.empty(tNode, "No tablet data yet."); return; }
		var main = t.areas[0], rot = main ? main.rotation : 0, q = ((Math.round(rot / 90) % 4) + 4) % 4;
		var VW = q % 2 ? t.h_mm : t.w_mm, VH = q % 2 ? t.w_mm : t.h_mm;
		var others = t.areas.slice(1), shown = others.slice(0, 3), sg = main ? t.suggested : null;
		var lines = [t.name + ", active surface " + HA.fmt(t.w_mm, 0) + " \u00d7 " + HA.fmt(t.h_mm, 0) + " mm"];
		if (q) lines.push("Drawn as you hold it (turned " + (q * 90) + "\u00b0)");
		if (tView === "hand") {
			shown.forEach(function (a, i) { lines.push((i ? "" : "Dashed: ") + (a.label || HA.fmt(a.w, 1) + " \u00d7 " + HA.fmt(a.h, 1) + " mm")); });
			if (others.length > shown.length) lines.push("and " + (others.length - shown.length) + " more (Show numbers lists them)");
		}
		var f = HA.frame(tNode, function (w) { return Math.round((w - 16) * VH / VW) + 48 + 16 * (lines.length - 1); }, true);
		var pad = 8, k = (f.w - 2 * pad) / VW, top = 8;
		var th = -q * Math.PI / 2, ct = Math.cos(th), st = Math.sin(th);
		var T = function (x, y) { var dx = x - t.w_mm / 2, dy = y - t.h_mm / 2; return [pad + (ct * dx - st * dy + VW / 2) * k, top + (st * dx + ct * dy + VH / 2) * k]; };
		var Tinv = function (X, Y) { var u = (X - pad) / k - VW / 2, v = (Y - top) / k - VH / 2; return [ct * u + st * v + t.w_mm / 2, -st * u + ct * v + t.h_mm / 2]; };
		// a point given in mm from an area's centre, along that area's own axes (as you hold it), on the picture
		var L = function (a, u, v) { var r = a.rotation * Math.PI / 180, c = Math.cos(r), s = Math.sin(r); return T(a.x + c * u - s * v, a.y + s * u + c * v); };
		var box = function (a, cx, cy, w, h) {
			var b = { x: cx, y: cy, rotation: a.rotation };
			return [[-w / 2, -h / 2], [w / 2, -h / 2], [w / 2, h / 2], [-w / 2, h / 2]].map(function (p) { return L(b, p[0], p[1]); });
		};
		var pts = function (ps) { return ps.map(function (p) { return p[0].toFixed(1) + "," + p[1].toFixed(1); }).join(" "); };
		var heat = HA.heatImage(t.grid), ctx = f.ctx;
		if (tView !== "spots") {
			ctx.save();
			ctx.imageSmoothingEnabled = false;
			if (tView === "suggest") ctx.globalAlpha = 0.35;  // only for where you are: the boxes are what matters here
			var o = T(0, 0);
			ctx.translate(o[0], o[1]);
			ctx.rotate(th);
			ctx.scale(k * t.w_mm / t.grid[0].length, k * t.h_mm / t.grid.length);
			ctx.drawImage(heat.canvas, 0, 0);
			ctx.restore();
		}
		var g = HA.s("g");
		g.appendChild(HA.s("rect", { x: pad, y: top, width: VW * k, height: VH * k, rx: 4, fill: "none", stroke: "var(--layer-4)", "stroke-width": 1.5 }));
		(tView === "hand" ? t.areas : t.areas.slice(0, 1)).forEach(function (a, i) {
			var corners = box(a, a.x, a.y, a.w, a.h);
			g.appendChild(HA.s("polygon", { points: pts(corners),
				fill: "none", stroke: i === 0 ? "var(--text)" : "var(--text-muted)", "stroke-width": i === 0 ? 1.75 : 1.25, "stroke-dasharray": i === 0 ? null : "5 4" }));
			if (i) return;  // other areas are named under the picture, so labels never pile up
			var minX = Math.min.apply(null, corners.map(function (p) { return p[0]; })), minY = Math.min.apply(null, corners.map(function (p) { return p[1]; }));
			var maxY = Math.max.apply(null, corners.map(function (p) { return p[1]; }));
			// above the area; with no room there, under it on the spots view (the spots fill the inside), else inside
			var ly = minY - top >= 20 ? minY - 6 : tView === "spots" && top + VH * k - maxY >= 20 ? maxY + 16 : minY + 16;
			g.appendChild(HA.s("text", { "class": "halo label-strong", x: minX + 2, y: ly },
				"play area " + HA.fmt(a.w, 1) + " \u00d7 " + HA.fmt(a.h, 1) + " mm" + (tView === "hand" && others.length ? ", " + a.plays + " play" + (a.plays === 1 ? "" : "s") : "")));
		});
		var notes = [], keys = [], cells = [];
		if (tView === "spots" && main) drawSpots(t, main, g, L, cells, keys, notes);
		if (tView === "suggest" && main) {
			if (sg) {
				var sp = box(main, sg.x, sg.y, sg.w, sg.h);
				g.appendChild(HA.s("polygon", { points: pts(sp), fill: "none", stroke: "var(--accent-color)", "stroke-width": 1.75, "stroke-dasharray": "6 4" }));
				var sMinX = Math.min.apply(null, sp.map(function (p) { return p[0]; })), sMaxY = Math.max.apply(null, sp.map(function (p) { return p[1]; }));
				g.appendChild(HA.s("text", { "class": "halo label-strong", x: sMinX + 2, y: Math.min(sMaxY + 16, top + VH * k - 6), fill: "var(--accent-color)" },
					"suggested " + HA.fmt(sg.w, 1) + " \u00d7 " + HA.fmt(sg.h, 1) + " mm"));
				var c0 = T(sg.x, sg.y);
				keys.push({ x: c0[0], y: c0[1], title: "Suggested area", rows: [
					{ value: HA.fmt(sg.w, 1) + " \u00d7 " + HA.fmt(sg.h, 1) + " mm", label: "size" },
					{ value: "X " + HA.fmt(sg.x, 1) + ", Y " + HA.fmt(sg.y, 1), label: "centre in OTD (mm)" }] });
			}
			var pl = t.placement || {};
			notes.push(pl.words || "Your area's placement looks fine.");
			if (pl.note && !pl.fine) notes.push(pl.note);
			if (sg && sg.jumps) notes.push("The size comes from " + sg.jumps + " jumps: smaller if you stop short, bigger if you overshoot.");
			else if (sg) notes.push("The size stays yours: there aren't enough jumps yet to suggest one.");
			if (pl.check) notes.push(pl.check);
		}
		var y = top + VH * k + 18;
		lines.forEach(function (ln, i) { g.appendChild(HA.s("text", { x: pad, y: y + 16 * i }, ln)); });
		var keyY = y + 16 * (lines.length - 1) + 16;
		if (tView === "hand") HA.heatKey(g, pad + VW * k - 110, keyY);
		else if (tView === "spots") spotKey(g, pad + VW * k - 150, keyY);
		else {
			g.appendChild(HA.s("line", { x1: pad + VW * k - 168, x2: pad + VW * k - 150, y1: keyY, y2: keyY, stroke: "var(--accent-color)", "stroke-width": 1.75, "stroke-dasharray": "6 4" }));
			g.appendChild(HA.s("text", { x: pad + VW * k - 144, y: keyY + 4 }, "suggested area"));
		}
		f.svg.appendChild(g);
		f.svg.setAttribute("aria-label", tView === "spots" ? "Your play area cut into nine spots, each showing how far you go on jumps to circles there." :
			tView === "suggest" ? "Your play area and the area your jumps suggest, drawn on your tablet." :
			"Heatmap of where the pen was on your tablet during plays, with your play area drawn on it.");
		notes.forEach(function (n) { tNode.appendChild(HA.el("p", { "class": "note" }, n)); });
		var rows = t.grid.length, cols = t.grid[0].length;
		if (tView === "spots") {
			HA.interact(f, function (X, Y) {
				var hit = cells.filter(function (c) { return HA.inside(c.poly, X, Y); })[0];
				return hit ? { title: hit.title, rows: hit.rows } : null;
			}, keys);
			return;
		}
		HA.interact(f, function (X, Y) {
			var p = Tinv(X, Y), i = Math.floor(p[0] / t.w_mm * cols), j = Math.floor(p[1] / t.h_mm * rows);
			if (i < 0 || j < 0 || i >= cols || j >= rows) return null;
			var v = t.grid[j][i];
			return { title: "Tablet at " + i + ", " + j + " mm", rows: [
				{ value: heat.total ? (100 * v / heat.total).toFixed(2) + "%" : "\u2013", label: "of the time (1 mm square)" },
				{ value: String(v), label: "pen reports" }] };
		}, (main ? [{ x: T(main.x, main.y)[0], y: T(main.x, main.y)[1], title: "Play area", rows: [
			{ value: HA.fmt(main.w, 1) + " \u00d7 " + HA.fmt(main.h, 1) + " mm", label: "size" },
			{ value: t.area_used !== null ? Math.round(t.area_used * 100) + "%" : "\u2013", label: "of it used" }] }] : []).concat(keys));
	}

	// the playfield's part of the area in 3 x 3 spots: colour and number = how far you go on jumps to circles there
	function drawSpots(t, main, g, L, cells, keys, notes) {
		var pf = t.playfield_mm || [-main.w / 2, -main.h / 2, main.w / 2, main.h / 2], spots = t.spots || [];
		var cw = (pf[2] - pf[0]) / 3, chh = (pf[3] - pf[1]) / 3, any = false;
		var names = [["Top-left", "Top", "Top-right"], ["Left", "Middle", "Right"], ["Bottom-left", "Bottom", "Bottom-right"]];
		for (var r = 0; r < 3; r++) for (var c = 0; c < 3; c++) {
			var sp = (spots[r] || [])[c] || { n: 0, err_mm: null };
			var u0 = pf[0] + c * cw, v0 = pf[1] + r * chh;
			var poly = [[u0, v0], [u0 + cw, v0], [u0 + cw, v0 + chh], [u0, v0 + chh]].map(function (p) { return L(main, p[0], p[1]); });
			var ok = sp.n >= 10 && sp.err_mm !== null;
			any = any || ok;
			var cell = HA.s("polygon", { points: poly.map(function (p) { return p[0].toFixed(1) + "," + p[1].toFixed(1); }).join(" "),
				fill: ok ? (sp.err_mm < 0 ? "var(--short)" : "var(--over)") : "none", "fill-opacity": ok ? Math.min(0.8, 0.15 + Math.abs(sp.err_mm) / 1.5).toFixed(2) : null,
				stroke: "var(--layer-4)", "stroke-width": 1 });
			g.appendChild(cell);
			var cx = (poly[0][0] + poly[2][0]) / 2, cy = (poly[0][1] + poly[2][1]) / 2, ch = Math.abs(poly[2][1] - poly[0][1]);
			var cwp = Math.abs(poly[2][0] - poly[0][0]);
			// the number only where it fits: without "mm" in narrow spots, none in tiny ones (the tooltip has it)
			if (cwp >= 30 && ch >= 16) g.appendChild(HA.s("text", { "class": "halo label-strong", x: cx, y: cy + (ch > 40 ? 0 : 4), "text-anchor": "middle" },
				ok ? HA.signed(sp.err_mm, 1) + (cwp >= 60 ? " mm" : "") : "\u2013"));
			var land = sp.land || [null, null];
			if (ok && ch > 40 && cwp >= 30 && land[0] !== null && land[1] !== null && Math.hypot(land[0], land[1]) > 0.5) {
				// where you land on average: osu!px on the screen are the area's axes as you hold it
				var a = L(main, 0, 0), b = L(main, land[0], land[1]), dx = b[0] - a[0], dy = b[1] - a[1], n = Math.hypot(dx, dy) || 1;
				var ux = dx / n, uy = dy / n, x0 = cx - ux * 7, y0 = cy + 12 - uy * 7, x1 = cx + ux * 7, y1 = cy + 12 + uy * 7;
				g.appendChild(HA.s("path", { d: "M" + x0.toFixed(1) + "," + y0.toFixed(1) + "L" + x1.toFixed(1) + "," + y1.toFixed(1) +
					"M" + (x1 - ux * 4 - uy * 3).toFixed(1) + "," + (y1 - uy * 4 + ux * 3).toFixed(1) + "L" + x1.toFixed(1) + "," + y1.toFixed(1) +
					"L" + (x1 - ux * 4 + uy * 3).toFixed(1) + "," + (y1 - uy * 4 - ux * 3).toFixed(1),
					fill: "none", stroke: "var(--text)", "stroke-width": 1.25, "stroke-linecap": "round" }));
			}
			var info = { poly: poly, title: names[r][c] + " of the playfield", rows: [
				{ value: ok ? HA.signed(sp.err_mm, 2) + " mm" : "\u2013", label: ok ? (sp.err_mm < 0 ? "stopped short on average" : "overshot on average") : "not enough jumps" },
				{ value: String(sp.n), label: "jump" + (sp.n === 1 ? "" : "s") }] };
			cells.push(info);
			keys.push({ x: cx, y: cy, title: info.title, rows: info.rows });
		}
		notes.push(any ? "Each spot is where on the playfield the circle was. The number is how far you go on jumps to it, in mm on your tablet: minus is stopping short, plus is overshooting. The arrow shows where you land on average." :
			"Not enough jumps on this area yet: each spot needs 10.");
		var pl = t.placement || {};
		if (any) notes.push(pl.words || "Your area's placement looks fine.");
	}

	function spotKey(g, x, y) {
		[["var(--short)", "short"], ["var(--over)", "over"]].forEach(function (kv, i) {
			g.appendChild(HA.s("rect", { x: x + i * 70, y: y - 5, width: 10, height: 10, rx: 2, fill: kv[0], "fill-opacity": 0.7 }));
			g.appendChild(HA.s("text", { x: x + i * 70 + 15, y: y + 4 }, kv[1]));
		});
	}

	function drawPlayfield() {
		if (!hasPf) { HA.empty(pNode, "No cursor data yet."); return; }
		var grid = pf[pfMode];
		var f = HA.frame(pNode, function (w) { return Math.round((w - 16) * 384 / 512) + 48; }, true);
		var pad = 8, k = (f.w - 2 * pad) / 512, top = 8;
		var heat = HA.heatImage(grid), ctx = f.ctx;
		ctx.save(); ctx.imageSmoothingEnabled = false;
		ctx.drawImage(heat.canvas, pad, top, 512 * k, 384 * k);
		ctx.restore();
		var g = HA.s("g");
		g.appendChild(HA.s("rect", { x: pad, y: top, width: 512 * k, height: 384 * k, rx: 4, fill: "none", stroke: "var(--layer-4)", "stroke-width": 1.5 }));
		g.appendChild(HA.s("text", { x: pad, y: top + 384 * k + 18 }, "osu! playfield, 512 \u00d7 384 osu!px"));
		HA.heatKey(g, pad + 512 * k - 110, top + 384 * k + 30);
		f.svg.appendChild(g);
		f.svg.setAttribute("aria-label", "Heatmap of " + (pfMode === "cursor" ? "where your cursor was" : "where the circles were") + " on the osu! playfield.");
		HA.interact(f, function (X, Y) {
			var i = Math.floor((X - pad) / (512 * k) * 64), j = Math.floor((Y - top) / (384 * k) * 48);
			if (i < 0 || j < 0 || i >= 64 || j >= 48) return null;
			var v = grid[j][i];
			return { title: "Playfield " + (i * 8) + "\u2013" + (i * 8 + 8) + ", " + (j * 8) + "\u2013" + (j * 8 + 8) + " osu!px", rows: [
				{ value: heat.total ? (100 * v / heat.total).toFixed(2) + "%" : "\u2013", label: pfMode === "cursor" ? "of the cursor time" : "of the circles" }] };
		}, []);
	}
	return function () { drawTablet(); drawPlayfield(); };
};

/* Section links: mark the one whose section is on screen. */
HA.navSpy = function () {
	// the chip of the part of the page you are reading is lit: "Summary" while the summary tiles still show
	// under the sticky nav, after that the last section whose top has passed a third of the way down
	var links = Array.prototype.slice.call(document.querySelectorAll(".sections a"));
	if (!links.length) return;
	var nav = document.querySelector(".sections"), tiles = document.getElementById("tiles");
	var parts = links.map(function (a) { return { a: a, el: document.getElementById(a.getAttribute("href").slice(1)) }; })
		.filter(function (p) { return p.el; });
	var lit = null, queued = false;
	var update = function () {
		queued = false;
		var navBottom = nav.getBoundingClientRect().bottom, line = window.innerHeight * 0.35;
		var pick = parts[0];
		if (!(tiles && tiles.getBoundingClientRect().bottom > navBottom + 8)) {
			parts.forEach(function (p) { if (p.el.id !== "top" && p.el.getBoundingClientRect().top <= line) pick = p; });
		}
		if (pick === lit) return;
		if (lit) { lit.a.classList.remove("current"); lit.a.removeAttribute("aria-current"); }
		pick.a.classList.add("current"); pick.a.setAttribute("aria-current", "true");
		lit = pick;
	};
	var queue = function () { if (!queued) { queued = true; requestAnimationFrame(update); } };
	window.addEventListener("scroll", queue, { passive: true });
	window.addEventListener("resize", queue);
	update();
};


HA.boot = function () {
	var blob = document.getElementById("hoveraim-data");
	if (!blob) return;
	var data = JSON.parse(blob.textContent);
	HA.data = data;
	HA.tiles(data);
	[HA.aimChart, HA.circleChart, HA.sidewaysChart, HA.penCharts, HA.handCharts].forEach(function (make) {
		try {
			var draw = make(data);
			if (draw) { HA.register(draw); draw(); }
		} catch (e) { if (typeof console !== "undefined") console.error(e); }
	});
	HA.navSpy();
	// redraw when a chart's box changes width (window resize, fonts arriving, the pane opening), so marks
	// are always drawn at the size they are shown
	var timer = null;
	var redraw = function () {
		clearTimeout(timer);
		timer = setTimeout(function () {
			var stale = Array.prototype.some.call(document.querySelectorAll(".chart"), function (n) {
				var svg = n.querySelector("svg");
				return svg && Math.abs(svg.getAttribute("width") - Math.max(240, Math.floor(n.clientWidth))) > 1;
			});
			if (!stale) return;
			HA.tooltip.hide();
			HA.charts.forEach(function (d) { try { d(); } catch (e) { console.error(e); } });
		}, 120);
	};
	if (typeof ResizeObserver !== "undefined") {
		var ro = new ResizeObserver(redraw);
		Array.prototype.forEach.call(document.querySelectorAll(".chart"), function (n) { ro.observe(n); });
	}
	window.addEventListener("resize", redraw);
	// a tooltip is pinned to where it was opened: once the page scrolls it no longer points at anything
	window.addEventListener("scroll", function () { HA.tooltip.hide(); }, { passive: true });
};
if (typeof document !== "undefined") {
	if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", HA.boot);
	else HA.boot();
}
if (typeof module !== "undefined") module.exports = HA;
