// Names, Wi-Fi networks and interfaces are asked for rarely, but at once when they can have changed. node tests/test-slow-data.js
'use strict';
const fs = require('fs'), path = require('path'), assert = require('assert');
const src = fs.readFileSync(path.join(__dirname, '../luci-theme-uniwrt/htdocs/luci-static/resources/slow-uniwrt.js'), 'utf8');
let T = 1e6, asked = 0, hints = {}, broken = false;
const mem = {}, store = { getItem: (k) => k in mem ? mem[k] : null, setItem: (k, v) => { mem[k] = v; }, removeItem: (k) => { delete mem[k]; } };
const rpc = { declare: (o) => () => {
	if (o.method === 'getHostHints') { asked++; if (broken) return Promise.reject(new Error('no')); return Promise.resolve(hints); }
	return Promise.resolve(o.method === 'dump' ? [ { interface: 'lan' } ] : { radio0: {} });
} };
const page = () => new Function('baseclass', 'rpc', 'sessionStorage', 'Date', src)({ extend: (o) => o }, rpc, store, { now: () => T });
const up = { lan1: { up: true, link: { carrier: true } }, wl0: { up: true, carrier: true } }, PC = 'AA:BB:CC:00:00:02', NEW = 'aa:bb:cc:00:00:09';
(async () => {
	hints = { [PC]: { ipaddrs: [ '192.168.1.2' ] } };
	let p = page();
	const both = await Promise.all([ p.get(), p.get() ]);
	assert.strictEqual(asked, 1, 'two at once share one question');
	assert.deepStrictEqual([ both[0].ifaces[0].interface, 'radio0' in both[1].wifi, PC in both[0].hints ], [ 'lan', true, true ]);
	for (let i = 0; i < 9; i++) { p.seen(up, [ PC, 'AA:00:00:00:00:01' ]); T += 3000; await p.get(); }
	assert.strictEqual(asked, 1, 'nothing changed: not asked again, also not for a device that never had an address');
	await page().get();
	assert.strictEqual(asked, 1, 'the next page knows it already');
	T += 4000; await p.get();
	assert.strictEqual(asked, 2, 'after 30 seconds');
	p.seen(up, [ PC, NEW ]); T += 3000; await p.get();
	assert.strictEqual(asked, 3, 'a new device: at once');
	hints = Object.assign({ [NEW.toUpperCase()]: { ipaddrs: [ '192.168.1.9' ] } }, hints);
	p.seen(up, [ PC, NEW ]); T += 3000; await p.get(); p.seen(up, [ PC, NEW ]); T += 3000; await p.get();
	assert.strictEqual(asked, 4, 'until it has an address');
	p.seen({ lan1: { up: true, link: { carrier: false } }, wl0: up.wl0 }, []); T += 3000; await p.get();
	assert.strictEqual(asked, 5, 'a cable pulled');
	p.seen({ lan1: { up: true, link: { carrier: false } } }, []); T += 3000; await p.get();
	assert.strictEqual(asked, 6, 'a radio switched off');
	p.seen({}, []); T += 3000; await p.get();
	assert.strictEqual(asked, 6, 'no answer about the ports is not a change');
	p.expect(20000);
	for (let i = 0; i < 10; i++) { T += 3000; await p.get(); }
	assert(asked >= 9 && asked <= 10, 'every 6 seconds while the router looks for addresses: ' + asked);
	broken = true; T += 31000; let n = asked, d = await p.get();
	assert.deepStrictEqual([ d.hints, d.ifaces.length ], [ {}, 1 ], 'an error: what there is');
	broken = false; T += 3000; await p.get();
	assert.strictEqual(asked, n + 2, 'and asked again at the next refresh');
	T -= 5e5; await p.get();
	assert.strictEqual(asked, n + 3, 'a clock that was set back');
	mem['uniwrt-slow'] = '{broken'; await page().get();
	assert.strictEqual(asked, n + 4, 'an unreadable memory');
	console.log('Rarely asked data passed');
})().catch((e) => { console.error(e.message); process.exit(1); });
