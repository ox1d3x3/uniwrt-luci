'use strict';
'require view';
'require rpc';
'require poll';
'require uci';

/*
 * UniWRT Traffic Map (Full edition)
 *
 * Shows which countries this router is talking to right now. The router
 * only reads its connection table (one small ubus call, only while this
 * page is open and visible); the country lookup, the world map and all
 * animation run in the browser. The country database is downloaded once
 * per browser session and kept in memory.
 *
 * Country data: IP Geolocation by DB-IP (CC BY 4.0), https://db-ip.com
 * Map: Natural Earth (public domain).
 */

var callFlows = rpc.declare({ object: 'uniwrt.traffic', method: 'flows', expect: { '': {} } });

var BASE = String(L.env.resource || '/luci-static/resources').replace(/\/resources\/?$/, '') + '/uniwrt/geo/';
var SVGNS = 'http://www.w3.org/2000/svg';
var MAX_ARCS = 14;

/* ------------------------------------------------------------ geo data */

var geoCache = null;

function fetchJSON(name) {
	return fetch(BASE + name, { credentials: 'same-origin' }).then(function(r) {
		if (!r.ok) throw new Error(name + ': HTTP ' + r.status);
		return r.json();
	});
}

function fetchGeo() {
	if (typeof DecompressionStream != 'function')
		return Promise.resolve(null);
	return fetch(BASE + 'geo.bin.gz', { credentials: 'same-origin' }).then(function(r) {
		if (!r.ok) return null;
		/* window.Response: inside a LuCI view, Response is LuCI's own class */
		return new window.Response(r.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer().then(parseGeo);
	}).catch(function(e) { console.warn('UniWRT Traffic Map: country database', e); return null; });
}

function parseGeo(buf) {
	var dv = new DataView(buf), u8 = new Uint8Array(buf), o = 0;
	if (String.fromCharCode(u8[0], u8[1], u8[2], u8[3]) != 'UGEO' || u8[4] != 1)
		return null;
	var month = String.fromCharCode.apply(null, u8.subarray(5, 12));
	var ncc = u8[12], ccs = [ '' ];
	o = 13;
	for (var i = 0; i < ncc; i++, o += 2)
		ccs.push(String.fromCharCode(u8[o], u8[o + 1]));
	o += (4 - o % 4) % 4;
	var n4 = dv.getUint32(o), n6 = dv.getUint32(o + 4);
	o += 8;
	var s4 = new Uint32Array(n4);
	for (i = 0; i < n4; i++, o += 4) s4[i] = dv.getUint32(o);
	var c4 = u8.slice(o, o + n4); o += n4;
	o += (4 - o % 4) % 4;
	var h6 = new Uint32Array(n6), l6 = new Uint32Array(n6);
	for (i = 0; i < n6; i++, o += 8) { h6[i] = dv.getUint32(o); l6[i] = dv.getUint32(o + 4); }
	var c6 = u8.slice(o, o + n6);
	return { month: month, ccs: ccs, s4: s4, c4: c4, h6: h6, l6: l6, c6: c6 };
}

/* last range whose start <= key */
function search(n, le) {
	var lo = 0, hi = n - 1, best = -1;
	while (lo <= hi) {
		var mid = (lo + hi) >> 1;
		if (le(mid)) { best = mid; lo = mid + 1; } else hi = mid - 1;
	}
	return best;
}

function lookup(geo, addr) {
	var i;
	if (addr.indexOf('.') > 0) {
		var p = addr.split('.'), v = ((+p[0] << 24) >>> 0) + (+p[1] << 16) + (+p[2] << 8) + (+p[3]);
		i = search(geo.s4.length, function(m) { return geo.s4[m] <= v; });
		return i < 0 ? '' : geo.ccs[geo.c4[i]];
	}
	if (addr.length != 32) return '';
	var hi = parseInt(addr.substr(0, 8), 16) >>> 0, lo = parseInt(addr.substr(8, 8), 16) >>> 0;
	i = search(geo.h6.length, function(m) { return geo.h6[m] < hi || (geo.h6[m] == hi && geo.l6[m] <= lo); });
	return i < 0 ? '' : geo.ccs[geo.c6[i]];
}

/* ------------------------------------------------------------- helpers */

var regionNames = null;
try { regionNames = new Intl.DisplayNames([ document.documentElement.lang || 'en', 'en' ], { type: 'region' }); } catch (e) {}

function countryName(cc) {
	if (!cc) return _('Unknown');
	try { return (regionNames && regionNames.of(cc)) || cc; } catch (e) { return cc; }
}

function flag(cc) {
	if (!/^[A-Z]{2}$/.test(cc || '')) return '\u{1F310}';
	return String.fromCodePoint(0x1F1A5 + cc.charCodeAt(0), 0x1F1A5 + cc.charCodeAt(1));
}

function fmtRate(bps) {
	var u = [ 'bit/s', 'kbit/s', 'Mbit/s', 'Gbit/s' ], v = bps * 8, i = 0;
	while (v >= 1000 && i < u.length - 1) { v /= 1000; i++; }
	return (v >= 100 || i == 0 ? v.toFixed(0) : v.toFixed(1)) + ' ' + u[i];
}

function fmtBytes(b) {
	var u = [ 'B', 'KB', 'MB', 'GB', 'TB' ], i = 0;
	while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
	return (b >= 100 || i == 0 ? b.toFixed(0) : b.toFixed(1)) + ' ' + u[i];
}

function svg(tag, attrs) {
	var el = document.createElementNS(SVGNS, tag);
	for (var k in attrs) el.setAttribute(k, attrs[k]);
	return el;
}

function motionOn() {
	var m = document.documentElement.getAttribute('data-uniwrt-motion');
	if (m == '0') return false;
	try { if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return false; } catch (e) {}
	return true;
}

var CSS = [
	'.u-tm-stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin-bottom:14px}',
	'.u-tm-stats .u-card{margin:0}',
	'.u-tm-stat{font-size:22px;font-weight:600;color:var(--u-text);font-variant-numeric:tabular-nums}',
	'.u-tm-lbl{font-size:12px;color:var(--u-text-3);text-transform:uppercase;letter-spacing:.04em;margin-bottom:6px}',
	'.u-tm-map{position:relative;padding:8px;margin:0 0 14px}',
	'.u-tm-map svg{display:block;width:100%;height:auto}',
	'.u-tm-land{fill:var(--u-surface-2);stroke:var(--u-line);stroke-width:.4;transition:fill .8s var(--u-ease,ease)}',
	'.u-tm-land.on{fill:var(--u-accent)}',
	'.u-tm-land.home{fill:var(--u-accent-soft);stroke:var(--u-accent)}',
	'.u-tm-arc{fill:none;stroke:var(--u-accent);stroke-linecap:round;opacity:.75}',
	'.u-tm-arc.flow{stroke-dasharray:4 7;animation:u-tm-flow 1.6s linear infinite}',
	'@keyframes u-tm-flow{to{stroke-dashoffset:-22}}',
	'.u-tm-dot{fill:var(--u-accent)}',
	'.u-tm-home{fill:var(--u-ok,#2fb67c);stroke:var(--u-surface);stroke-width:1.5}',
	'.u-tm-tip{position:absolute;pointer-events:none;background:var(--u-surface);border:1px solid var(--u-line);border-radius:var(--u-radius-sm,6px);padding:6px 9px;font-size:12px;box-shadow:var(--u-shadow-pop);white-space:nowrap;display:none}',
	'.u-tm-table td.num,.u-tm-table th.num{text-align:right;font-variant-numeric:tabular-nums}',
	'.u-tm-bar{height:4px;border-radius:2px;background:var(--u-accent);opacity:.7;transition:width 1.2s cubic-bezier(.22,.61,.36,1)}',
	'.u-tm-note{color:var(--u-text-2);font-size:13px;padding:10px 12px;border:1px dashed var(--u-line);border-radius:var(--u-radius-sm,6px);margin-bottom:14px}',
	'.u-tm-foot{color:var(--u-text-3);font-size:11px;margin-top:8px}',
	'.u-tm-foot a{color:inherit}',
	'@media (max-width:900px){.u-tm-stats{grid-template-columns:repeat(2,minmax(0,1fr))}}'
].join('\n');

/* ---------------------------------------------------------------- view */

return view.extend({
	load: function() {
		var geoP = geoCache ? Promise.resolve(geoCache) : fetchGeo().then(function(g) { return (geoCache = g); });
		return Promise.all([
			fetchJSON('worldmap.json'),
			fetchJSON('tz.json').catch(function() { return {}; }),
			geoP,
			uci.load('system').catch(function() {}),
			L.resolveDefault(callFlows(), null)
		]);
	},

	render: function(data) {
		var world = data[0], tz = data[1], geo = data[2], first = data[4];
		var zone = uci.get_first('system', 'system', 'zonename') || '';
		var home = tz[zone] || '';
		var self = this;

		this.geo = geo;
		this.home = home;
		this.prev = null;   /* addr -> [up, down] from the previous reading */
		this.prevT = 0;
		this.paths = {};
		this.centre = {};

		var map = svg('svg', { viewBox: '0 0 ' + world.w + ' ' + world.h, role: 'img', 'aria-label': _('World map') });
		var land = svg('g', {}), arcs = svg('g', {}), dots = svg('g', {});
		world.countries.forEach(function(c) {
			var p = svg('path', { d: c.d, 'class': 'u-tm-land' + (c.cc == home ? ' home' : '') });
			p.dataset.cc = c.cc;
			land.appendChild(p);
			(self.paths[c.cc] = self.paths[c.cc] || []).push(p);
			if (!self.centre[c.cc] || c.a > self.centre[c.cc].a)
				self.centre[c.cc] = { x: c.c[0], y: c.c[1], a: c.a };
		});
		map.appendChild(land); map.appendChild(arcs); map.appendChild(dots);
		if (home && this.centre[home])
			dots.appendChild(svg('circle', { cx: this.centre[home].x, cy: this.centre[home].y, r: 4.5, 'class': 'u-tm-home' }));
		this.arcs = arcs;

		var tip = E('div', { 'class': 'u-tm-tip' });
		var mapBox = E('div', { 'class': 'u-card u-tm-map' }, [ map, tip ]);
		map.addEventListener('mousemove', function(ev) {
			var cc = ev.target.dataset && ev.target.dataset.cc;
			if (!cc) { tip.style.display = 'none'; return; }
			var row = self.byCC && self.byCC[cc];
			tip.textContent = flag(cc) + ' ' + countryName(cc) + (row ? ' — ↓ ' + fmtRate(row.rd) + ' ↑ ' + fmtRate(row.ru) + ', ' + row.n + ' ' + _('connections') : '');
			var r = mapBox.getBoundingClientRect();
			tip.style.left = Math.min(ev.clientX - r.left + 12, r.width - 200) + 'px';
			tip.style.top = (ev.clientY - r.top + 12) + 'px';
			tip.style.display = 'block';
		});
		map.addEventListener('mouseleave', function() { tip.style.display = 'none'; });

		var st = this.st = {};
		function stat(id, label) {
			st[id] = E('div', { 'class': 'u-tm-stat' }, [ '–' ]);
			return E('div', { 'class': 'u-card' }, [ E('div', { 'class': 'u-tm-lbl' }, [ label ]), st[id] ]);
		}

		this.notes = E('div', {});
		this.tbody = E('tbody', {});

		var node = E('div', { 'class': 'u-tm' }, [
			E('style', {}, [ CSS ]),
			E('h2', {}, [ _('Traffic Map') ]),
			E('p', { 'class': 'cbi-map-descr' }, [ _('Where this router\'s internet traffic is going right now, by country. Figures refresh automatically while this page is open.') ]),
			this.notes,
			E('div', { 'class': 'u-tm-stats' }, [
				stat('down', _('Download')), stat('up', _('Upload')),
				stat('cc', _('Countries')), stat('conn', _('Connections'))
			]),
			mapBox,
			E('div', { 'class': 'u-card' }, [
				E('table', { 'class': 'table u-tm-table' }, [
					E('thead', {}, [ E('tr', { 'class': 'tr table-titles' }, [
						E('th', { 'class': 'th' }, [ _('Country') ]),
						E('th', { 'class': 'th num' }, [ _('Download') ]),
						E('th', { 'class': 'th num' }, [ _('Upload') ]),
						E('th', { 'class': 'th num' }, [ _('Transferred') ]),
						E('th', { 'class': 'th num' }, [ _('Connections') ]),
						E('th', { 'class': 'th', 'style': 'width:18%' }, [ '' ])
					]) ]),
					this.tbody
				])
			]),
			E('div', { 'class': 'u-tm-foot' }, [
				E('a', { 'href': 'https://db-ip.com', 'target': '_blank', 'rel': 'noopener' }, [ 'IP Geolocation by DB-IP' ]),
				geo ? ' (' + geo.month + ')' : '',
				' · ' + _('Map: Natural Earth') + ' · ' + _('Country lookup runs in your browser; nothing is sent elsewhere.')
			])
		]);

		this.update(first);
		/* every 5 s; with a very large connection table (thousands of
		   entries, more work for the router) every 10 s */
		var tickN = 0;
		poll.add(function() {
			if (document.hidden) return Promise.resolve();
			if ((tickN++ & 1) && self.lastConns > 4000) return Promise.resolve();
			return L.resolveDefault(callFlows(), null).then(L.bind(self.update, self));
		}, 5);

		return node;
	},

	setNotes: function(res) {
		var n = [];
		if (!this.geo)
			n.push(_('The country database could not be loaded in this browser, so traffic is listed as Unknown.'));
		if (res && res.acct === false)
			n.push(_('Traffic accounting is switched off on this router, so only connection counts are shown. It is switched on when the Full edition is installed; a reboot may be needed.'));
		if (res && res.connections === 0 || (res && res.flows && res.flows.length == 0))
			n.push(_('No internet connections pass through this router at the moment. If this device is an access point behind another router, the main router handles internet traffic and this map stays mostly empty.'));
		if (!res)
			n.push(_('Could not read the connection table.'));
		var key = n.join('|');
		if (key == this.noteKey) return;
		this.noteKey = key;
		this.notes.replaceChildren.apply(this.notes, n.map(function(t) { return E('div', { 'class': 'u-tm-note' }, [ t ]); }));
	},

	update: function(res) {
		this.setNotes(res);
		if (!res || !res.flows) return;
		this.lastConns = res.connections || 0;

		var now = Date.now(), dt = this.prevT ? (now - this.prevT) / 1000 : 0;
		var prev = this.prev, next = {}, byCC = {}, geo = this.geo;
		var totD = 0, totU = 0;

		res.flows.forEach(function(f) {
			var addr = f[0], up = f[1], down = f[2], n = f[3];
			next[addr] = [ up, down ];
			var ru = 0, rd = 0;
			if (dt > 0 && prev && prev[addr]) {
				ru = Math.max(0, up - prev[addr][0]) / dt;
				rd = Math.max(0, down - prev[addr][1]) / dt;
			}
			var cc = geo ? lookup(geo, addr) : '';
			var row = byCC[cc] || (byCC[cc] = { cc: cc, ru: 0, rd: 0, bytes: 0, n: 0 });
			row.ru += ru; row.rd += rd; row.bytes += up + down; row.n += n;
			totU += ru; totD += rd;
		});
		this.prev = next; this.prevT = now; this.byCC = byCC;

		var rows = Object.keys(byCC).map(function(k) { return byCC[k]; });
		var score = function(r) { return (r.rd + r.ru) * 1e6 + r.bytes; };
		rows.sort(function(a, b) { return score(b) - score(a); });

		var rated = dt > 0;
		this.st.down.textContent = rated ? fmtRate(totD) : '…';
		this.st.up.textContent = rated ? fmtRate(totU) : '…';
		this.st.cc.textContent = rows.filter(function(r) { return r.cc; }).length;
		this.st.conn.textContent = res.connections != null ? res.connections : '–';

		this.paint(rows);
		this.table(rows, rated);
	},

	paint: function(rows) {
		var self = this, maxB = 1, lit = {};
		rows.forEach(function(r) { if (r.cc && r.bytes > maxB) maxB = r.bytes; });
		rows.forEach(function(r) {
			if (!r.cc || r.cc == self.home || !self.paths[r.cc]) return;
			lit[r.cc] = 0.25 + 0.75 * Math.log(1 + r.bytes) / Math.log(1 + maxB);
		});
		Object.keys(this.paths).forEach(function(cc) {
			if (cc == self.home) return;
			self.paths[cc].forEach(function(p) {
				var on = lit[cc] != null;
				p.classList.toggle('on', on);
				p.style.fillOpacity = on ? lit[cc].toFixed(2) : '';
			});
		});

		/* arcs from home to the busiest countries */
		var h = this.centre[this.home], anim = motionOn(), arcs = this.arcs;
		if (!h) return;
		/* arcs are kept per country and updated in place: replacing them would
		   restart their moving dashes at every refresh */
		var old = this.arcEls || {}, cur = this.arcEls = {};
		rows.filter(function(r) { return r.cc && r.cc != self.home && self.centre[r.cc]; })
			.slice(0, MAX_ARCS).forEach(function(r) {
				var c = self.centre[r.cc], mx = (h.x + c.x) / 2, my = (h.y + c.y) / 2;
				var d = Math.hypot(c.x - h.x, c.y - h.y), lift = Math.min(120, d * 0.3);
				var w = 0.8 + 2.2 * Math.log(1 + r.bytes) / Math.log(1 + maxB);
				var active = (r.rd + r.ru) > 0;
				var g = old[r.cc];
				if (!g) {
					g = svg('g', {});
					g.appendChild(svg('path', { d: 'M' + h.x + ',' + h.y + ' Q' + mx + ',' + (my - lift) + ' ' + c.x + ',' + c.y, 'class': 'u-tm-arc' }));
					g.appendChild(svg('circle', { cx: c.x, cy: c.y, r: 2.2, 'class': 'u-tm-dot' }));
					arcs.appendChild(g);
				}
				g.firstChild.classList.toggle('flow', anim && active);
				g.firstChild.setAttribute('stroke-width', w.toFixed(2));
				cur[r.cc] = g;
			});
		Object.keys(old).forEach(function(cc) { if (!cur[cc]) old[cc].remove(); });
	},

	table: function(rows, rated) {
		var maxB = 1, top = rows.slice(0, 15);
		top.forEach(function(r) { if (r.bytes > maxB) maxB = r.bytes; });
		if (!top.length) {
			this.tbody.replaceChildren(E('tr', { 'class': 'tr' }, [ E('td', { 'class': 'td', 'colspan': 6 }, [ E('em', {}, [ _('No traffic to show yet.') ]) ]) ]));
			return;
		}
		this.tbody.replaceChildren.apply(this.tbody, top.map(function(r) {
			return E('tr', { 'class': 'tr' }, [
				E('td', { 'class': 'td' }, [ flag(r.cc) + ' ' + countryName(r.cc) ]),
				E('td', { 'class': 'td num' }, [ rated ? fmtRate(r.rd) : '…' ]),
				E('td', { 'class': 'td num' }, [ rated ? fmtRate(r.ru) : '…' ]),
				E('td', { 'class': 'td num' }, [ fmtBytes(r.bytes) ]),
				E('td', { 'class': 'td num' }, [ String(r.n) ]),
				E('td', { 'class': 'td' }, [ E('div', { 'class': 'u-tm-bar', 'style': 'width:' + Math.max(2, 100 * r.bytes / maxB).toFixed(1) + '%' }) ])
			]);
		}));
	},

	handleSaveApply: null, handleSave: null, handleReset: null
});
