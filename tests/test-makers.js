// Device makers (Full): the real builder writes a list, the real browser script reads it. node tests/test-makers.js
'use strict';
const fs = require('fs'), path = require('path'), assert = require('assert'), { execFileSync } = require('child_process');
const root = path.join(__dirname, '..'), read = (f) => fs.readFileSync(path.join(root, f), 'utf8');
const names = [ 'Private', 'IEEE Registration Authority', 'GUANGDONG OPPO MOBILE TELECOMMUNICATIONS CORP.,LTD', 'TP-LINK TECHNOLOGIES CO.,LTD.', 'Hangzhou Hikvision Digital Technology Co.,Ltd.',
	'Dell Inc.', 'Delle Technology', 'Sony Interactive Entertainment Inc.', 'KYOSAN ELECTRIC MFG. CO., LTD.', '<img src=x onerror=alert(1)>', 'Wächter GmbH Sicherheitssysteme', 'IBM', 'Co., Ltd.', 'Example Solutions Private Limited' ];
const made = JSON.parse(execFileSync('python3', [ '-B', '-c', `
import sys, json, base64, gzip, importlib
sys.path.insert(0, sys.argv[1]); m = importlib.import_module('make-makers')
d = {'%06X' % (i * 7): 'Filler %d Inc.' % (i % 900) for i in range(40000)}
d.update({'%07X' % (0x5000000 + i * 3): 'Filler' for i in range(4000)}); d.update({'%09X' % (0x700000000 + i * 5): 'Filler' for i in range(4000)})
d.update({'240AC4': 'Espressif Inc.\\nstreet', '0055DA': 'IEEE Registration Authority', '0055DA1': 'KoolPOS Inc.', '70B3D5': 'IEEE Registration Authority', '70B3D5FFF': 'Last Part AG', '70B3D5001': 'First Part', 'FCFFFF': 'Very Last Oy', 'ACDE48': 'Private'})
print(json.dumps({'list': base64.b64encode(gzip.compress(m.build(d, '2026-12-31')[0])).decode(), 'clean': [m.clean(n) for n in json.loads(sys.argv[2])]}))
`, path.join(root, 'scripts'), JSON.stringify(names) ], { maxBuffer: 1 << 26 }).toString());
assert.deepStrictEqual(made.clean, [ '', '', 'OPPO', 'TP-Link', 'Hikvision', 'Dell', 'Delle Technology', 'Sony PlayStation', 'Kyosan Electric MFG', 'img src=x onerror=alert(1)', 'Wächter GmbH Sicherheitssysteme', 'IBM', 'Co', 'Example Solutions' ]);

let asked = 0, status = 200;
const mem = {}, store = { getItem: (k) => k in mem ? mem[k] : null, setItem: (k, v) => { mem[k] = v; } };
const get = (url) => { asked++; assert(/\/luci-static\/uniwrt\/makers\.bin\.gz\?v=2\.10\.0$/.test(url), url); return Promise.resolve(new Response(Buffer.from(made.list, 'base64'), { status })); };
const page = (v) => new Function('baseclass', 'L', 'document', 'window', 'sessionStorage', 'fetch', read('luci-theme-uniwrt-full/htdocs/luci-static/resources/makers-uniwrt.js'))(
	{ extend: (o) => o }, { env: { resource: '/luci-static/resources' } }, { documentElement: { getAttribute: () => v || '2.10.0' } }, { Response }, store, get);
const ESP = '24:0a:c4:12:34:56', want = { [ESP]: 'Espressif', '00:55:DA:12:34:56': 'KoolPOS', '00:55:DA:22:34:56': '', '70:B3:D5:FF:F1:23': 'Last Part', '70:B3:D5:00:1F:FF': 'First Part', '70:B3:D5:00:2F:FF': '',
	'FC:FF:FF:00:00:01': 'Very Last', 'AC:DE:48:00:00:01': '', '00:00:00:00:00:01': 'Filler 0', '00:00:01:00:00:01': '', 'F8:FF:FF:00:00:01': '', '26:0A:C4:12:34:56': '' };
(async () => {
	let p = page();
	assert.strictEqual(p.name(ESP), '', 'not looked up yet');
	assert.strictEqual(await p.learn([ '26:0A:C4:12:34:56' ]), false);
	assert.strictEqual(asked, 0, 'an address a phone made up is not looked up');
	assert.strictEqual(await p.learn(Object.keys(want)), true);
	for (const mac in want) assert.strictEqual(p.name(mac), want[mac], mac);
	assert.strictEqual(await p.learn([ ESP, '24:0A:C4:12:3F:FF' ]), false);
	p = page();
	assert.strictEqual(p.name(ESP), 'Espressif', 'the next page knows it');
	await p.learn(Object.keys(want));
	assert.strictEqual(asked, 1, 'one download for the session');
	delete mem['uniwrt-makers']; status = 404; p = page();
	assert.strictEqual(await p.learn([ ESP ]), false); await p.learn([ ESP ]);
	assert.strictEqual(asked, 2, 'a file that is not there is not asked for again and again');

	// the map: only a device without a name changes its look
	String.prototype.format = function() { let i = 0; const a = arguments; return this.replace(/%[sd]/g, () => a[i++]); };
	const rpc = { declare: () => () => Promise.resolve({}) }, doc = { addEventListener() {}, documentElement: { getAttribute: () => null }, querySelectorAll: () => [] };
	const map = new Function('view', 'rpc', 'poll', 'ui', 'uci', 'slow', 'L', '_', 'N_', 'E', 'document', 'window', 'sessionStorage', read('luci-theme-uniwrt/htdocs/luci-static/resources/view/uniwrt/netmap.js'))(
		{ extend: (o) => o }, rpc, {}, {}, {}, {}, {}, (s) => s, (n, a, b) => b, () => ({}), doc, { addEventListener() {} }, store);
	const kind = (maker, host, wifi) => { const c = { mac: 'F8:FF:FF:00:00:01', host, wifi }; map.makers = maker == null ? null : { name: () => maker }; map.identify(c); return c.type; };
	assert.deepStrictEqual([ kind(null, '', true), kind('Hikvision', '', false), kind('Hikvision', 'my-laptop', true), kind('OPPO', '', true), kind('OPPO', '', false), kind('Intel', '', true) ],
		[ 'laptop', 'camera', 'laptop', 'phone', 'desktop', 'laptop' ]);
	console.log('Device makers passed');
})().catch((e) => { console.error(e.message); process.exit(1); });
