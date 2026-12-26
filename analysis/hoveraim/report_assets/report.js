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
		t.hidden = false;
		var w = t.offsetWidth, h = t.offsetHeight, vw = document.documentElement.clientWidth, vh = window.innerHeight;
		var left = x + 14, top = y + 14;
		if (left + w > vw - 8) left = x - w - 14;
		if (top + h > vh - 8) top = y - h - 14;
		left = Math.max(8, Math.min(left, vw - w - 8));
		top = Math.max(8, Math.min(top, vh - h - 8));
		t.style.transform = "translate(" + Math.round(left) + "px," + Math.round(top) + "px)";
		t.classList.add("on");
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

/* ---- Do you overshoot or fall short? ---------------------------------------------------------------- */
HA.aimChart = function (data) {
	var sec = HA.section("aim");
	if (!sec) return;
	var node = sec.chart("aim"), a = data.aim, maps = data.maps || [];
	if (!a.total) { HA.empty(node, "No jumps measured yet."); return; }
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
		var f = HA.frame(node, function (w) { return Math.round(Math.max(280, Math.min(440, w * 0.5))); }, true);
		var m = { l: 56, r: 92, t: 12, b: 48 }, W = f.w, H = f.h;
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
		g.appendChild(HA.s("text", { x: x1 + 6, y: zero + 4 }, "circle centre"));
		if (r && r < ylim * 1.2) {
			[r, -r].forEach(function (v) {
				if (y(v) < top || y(v) > bot) return;
				g.appendChild(HA.s("line", { "class": "edge", x1: x0, x2: x1, y1: y(v), y2: y(v) }));
				g.appendChild(HA.s("text", { x: x1 + 6, y: y(v) + 4 }, "circle edge"));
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
			line.appendChild(HA.s("text", { "class": "label-strong", x: Math.min(last[0] + 8, x1 + 6), y: ly }, "typical miss"));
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
	if (!kinds.length) { nodes.forEach(function (n) { if (n) HA.empty(n, "No hits measured yet."); }); return; }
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

HA.boot = function () {
	var blob = document.getElementById("hoveraim-data");
	if (!blob) return;
	var data = JSON.parse(blob.textContent);
	HA.data = data;
	HA.tiles(data);
	[HA.aimChart, HA.circleChart].forEach(function (make) {
		try {
			var draw = make(data);
			if (draw) { HA.register(draw); draw(); }
		} catch (e) { if (typeof console !== "undefined") console.error(e); }
	});
	var lastW = document.documentElement.clientWidth, timer = null;
	window.addEventListener("resize", function () {
		clearTimeout(timer);
		timer = setTimeout(function () {
			var w = document.documentElement.clientWidth;
			if (w === lastW) return;
			lastW = w;
			HA.tooltip.hide();
			HA.charts.forEach(function (d) { try { d(); } catch (e) { console.error(e); } });
		}, 150);
	});
};
if (typeof document !== "undefined") {
	if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", HA.boot);
	else HA.boot();
}
if (typeof module !== "undefined") module.exports = HA;
