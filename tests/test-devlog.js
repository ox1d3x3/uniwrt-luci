// Dev Logs: how calls are named, and when the router counts as busy. node tests/test-devlog.js
'use strict';
const fs = require('fs'), path = require('path'), assert = require('assert');
const src = fs.readFileSync(path.join(__dirname, '../luci-theme-uniwrt/htdocs/luci-static/resources/devlog-uniwrt.js'), 'utf8');
const mem = {}, storage = { getItem: (k) => k in mem ? mem[k] : null, setItem: (k, v) => { mem[k] = v; }, removeItem: (k) => { delete mem[k]; } };
const win = { addEventListener() {}, location: { href: 'http://r/', host: 'r' }, setInterval: (f) => { win.tick = f; }, setTimeout() {}, requestAnimationFrame() {} };
const doc = { hidden: false, body: { getAttribute: () => 'admin-x' }, documentElement: { getAttribute: () => '1' }, getElementById: () => null };
const request = { request: () => Promise.resolve({ status: 200 }) }, perf = { now: () => 5, getEntriesByType: () => [] };
const log = new Function('baseclass', 'request', 'document', 'window', 'localStorage', 'performance', src)({ extend: (o) => o }, request, doc, win, storage, perf);
(async () => {
	log.start();
	const ask = (c) => request.request('/ubus/', { nobatch: true, content: c });
	await ask([ { method: 'list', params: [ 'sid', 'hostapd.wl1-ap0' ] }, { method: 'call', params: [ 'sid', 'system', 'info', {} ] } ]);
	await ask({ method: 'call', params: [ 'sid', 'file', 'read', { path: '/etc/secret/stat' } ] });
	assert.deepStrictEqual(Object.keys(log.data().req).sort(), [ 'file.read stat', 'list hostapd.wl1-ap0 + system.info' ]);

	let t = 0;
	const at = (cpu) => { win.__uniwrtInfo = { t: ++t, cpu }; win.tick(); }, busy = () => log.data().ev.filter((e) => e[1] === 'router busy').length;
	[ 100, 10, 95, 69 ].forEach(at);
	assert.strictEqual(busy(), 0, 'single peaks are pages that open');
	[ 80, 90 ].forEach(at);
	assert.strictEqual(busy(), 1, 'two in a row');
	win.tick();
	assert.strictEqual(busy(), 1, 'an old figure is not counted twice');
	assert.strictEqual(log.data().load.cpu[0], 6);
	console.log('Dev Logs passed');
})().catch((e) => { console.error(e.message); process.exit(1); });
