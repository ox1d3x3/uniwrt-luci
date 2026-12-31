'use strict';
'require baseclass';

/*
 * UniWRT Full: who made a device, by its hardware address.
 *
 * The list (scripts/make-makers.py, from the IEEE's public registry) is one
 * compressed file. The browser fetches it only when it meets an address it has
 * not looked up in this session, unpacks it and searches it itself: no address
 * leaves your network, and the router does nothing but send the file.
 */

var KEY = 'uniwrt-makers', NONE = 65535;
var version = document.documentElement.getAttribute('data-uniwrt-version') || '';
var FILE = String(L.env.resource || '/luci-static/resources').replace(/\/resources\/?$/, '') + '/uniwrt/makers.bin.gz?v=' + encodeURIComponent(version);
var list = null, busy = null, failed = false, known = null;
try { known = JSON.parse(sessionStorage.getItem(KEY) || 'null'); } catch (e) {}
if (!known || known.v !== version || typeof(known.m) != 'object') known = { v: version, m: {} };

function digits(mac) { return String(mac).replace(/[^0-9a-f]/ig, '').toUpperCase(); }
/* made up by the device itself (phones do that): nobody's */
function own(hex) { return (parseInt(hex.substr(0, 2), 16) & 2) === 2; }

function parse(buf) {
	var b = new Uint8Array(buf), v = new DataView(buf), at = 15;
	if (b.length < 32 || String.fromCharCode(b[0], b[1], b[2], b[3]) !== 'UMAK' || b[4] !== 1) throw new Error('not a list of makers');
	var len = v.getUint32(at), names = new TextDecoder().decode(b.subarray(at + 4, at + 4 + len)).split('\n');
	at += 4 + len;
	var parts = {};
	[ 6, 7, 9 ].forEach(function(size) {
		var n = v.getUint32(at), steps = v.getUint32(at + 4), i = at + 8, end = i + steps;
		var p = new Float64Array(n), last = 0;      /* nine digits are more than 32 bits */
		for (var k = 0; k < n && i < end; k++) {
			for (var x = 0, f = 1, c; ; f *= 128) { c = b[i++]; x += (c & 127) * f; if (c < 128) break; }
			p[k] = last += x;
		}
		parts[size] = { p: p, hi: b.subarray(end, end + n), lo: b.subarray(end + n, end + 2 * n) };
		at = end + 2 * n;
	});
	return { names: names, parts: parts };
}

/* the longest prefix wins: the IEEE hands some blocks out in smaller parts */
function find(hex) {
	for (var sizes = [ 9, 7, 6 ], s = 0; s < 3; s++) {
		var t = list.parts[sizes[s]], x = parseInt(hex.substr(0, sizes[s]), 16), a = 0, z = t.p.length - 1;
		while (a <= z) {
			var m = (a + z) >> 1;
			if (t.p[m] < x) a = m + 1; else if (t.p[m] > x) z = m - 1;
			else { var i = t.hi[m] << 8 | t.lo[m]; return i === NONE ? '' : list.names[i] || ''; }
		}
	}
	return '';
}

function fetchList() {
	if (list) return Promise.resolve();
	if (busy) return busy;
	if (typeof(DecompressionStream) != 'function') return Promise.reject(new Error('this browser is too old'));
	return (busy = fetch(FILE, { credentials: 'same-origin' }).then(function(r) {
		if (!r.ok) throw new Error('HTTP ' + r.status);
		return new window.Response(r.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
	}).then(function(buf) { list = parse(buf); }).finally(function() { busy = null; }));
}

return baseclass.extend({
	/* the maker, or '' when there is none or it is not looked up yet */
	name: function(mac) {
		var h = digits(mac);
		return own(h) ? '' : known.m[h.substr(0, 9)] || '';
	},

	/* looks up what is new among these addresses; true when there is something to show */
	learn: function(macs) {
		var todo = {}, any = false;
		(macs || []).forEach(function(mac) {
			var h = digits(mac), k = h.substr(0, 9);
			if (h.length === 12 && !own(h) && !(k in known.m)) todo[k] = 1;
		});
		todo = Object.keys(todo);
		if (failed || !todo.length) return Promise.resolve(false);
		return fetchList().then(function() {
			todo.forEach(function(k) { if ((known.m[k] = find(k))) any = true; });
			try { sessionStorage.setItem(KEY, JSON.stringify(known)); } catch (e) {}
			return any;
		}).catch(function() { failed = true; return false; });      /* the map works without it */
	}
});
