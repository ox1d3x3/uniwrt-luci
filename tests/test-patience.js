// A busy router: the header waits for its answers, and "Upgrade all" for an upgrade
// that takes longer than the web server does. node tests/test-patience.js
'use strict';
const fs = require('fs'), path = require('path'), assert = require('assert');
const dir = path.join(__dirname, '../luci-theme-uniwrt/htdocs/luci-static/resources/');
const load = (file, names, values) => new Function(...names, fs.readFileSync(dir + file, 'utf8'))(...values);
const turn = () => new Promise((r) => setImmediate(r));
const named = (name) => Object.assign(new Error(name), { name });
String.prototype.format = function(...a) { return this.replace(/%[sd]/g, () => a.shift()); };

async function header() {
	let asked = 0, answers = [], timers = new Map(), id = 0, onShow = null, pings = [];
	const call = () => { asked++; return new Promise((r) => answers.push(r)); };
	const doc = { hidden: false, documentElement: { getAttribute: () => null }, getElementById: () => null, dispatchEvent() {},
		createElement: () => ({ appendChild() {}, setAttribute() {} }), addEventListener: (n, f) => { onShow = f; } };
	const L = { resolveDefault: (p, d) => Promise.resolve(p).catch(() => d) };
	const H = load('status-uniwrt.js', [ 'baseclass', 'rpc', 'poll', 'fs', 'document', 'window', 'sessionStorage', 'L', '_', 'setTimeout', 'clearTimeout', 'CustomEvent' ],
		[ { extend: (o) => o }, { declare: () => call }, {}, { read: call, exec: () => new Promise((r) => pings.push(r)) }, doc, {}, { getItem: () => null, setItem() {} }, L, (s) => s,
			(f) => { timers.set(++id, f); return id; }, (n) => timers.delete(n), function() {} ]);
	H.netChecked = true; H.netDevice = 'lan1'; H.updateSystem = H.cpuUsage = H.updateNet = function() {};

	H.tick(); await turn();
	const once = asked;
	assert.ok(once >= 3);
	H.tick(); H.tick(); await turn();
	assert.strictEqual(asked, once, 'no new questions while the router still owes an answer');
	answers.splice(0).forEach((r) => r({})); await turn(); await turn();
	H.tick(); await turn();
	assert.strictEqual(asked, 2 * once, 'and it goes on after the answer');

	H.box = { insertBefore() {} }; H.setupInternet();
	timers.forEach((f, n) => { timers.delete(n); f(); });
	assert.strictEqual(pings.length, 1);
	onShow(); onShow();                         /* the tab is left and shown again while the ping runs */
	pings.forEach((r) => r({ code: 0 })); await turn(); await turn(); await turn();
	assert.strictEqual(timers.size, 1, 'one check is planned, not one for each time the tab was shown');
}

async function upgrade() {
	/* steps: what each run of the helper answers; out: what reading its output gives */
	const run = async (steps, out) => {
		const seen = [], log = [];
		let now = 0;
		const E = (tag, attr, kids) => ({ tag, kids: [].concat(kids || []), get lastChild() { return this.kids[this.kids.length - 1]; },
			appendChild(k) { this.kids.push(k); }, removeChild(k) { this.kids.splice(this.kids.indexOf(k), 1); } });
		const text = (n) => n == null ? '' : typeof(n) == 'object' ? n.kids.map(text).join(' ') : String(n);
		let dlg = null;
		const P = load('pkgall-uniwrt.js', [ 'baseclass', 'fs', 'ui', 'E', '_', 'L', 'window', 'document', 'Date' ], [ { extend: (o) => o }, {
			exec_direct: () => { log.push('upgrade'); const s = steps.shift(); return s instanceof Error ? Promise.reject(s) : Promise.resolve(s); },
			read: (f) => { assert.strictEqual(f, '/tmp/ipkg.out'); log.push('look'); seen.push(text(dlg)); const o = out.length > 1 ? out.shift() : out[0]; return o instanceof Error ? Promise.reject(o) : Promise.resolve(o); }
		}, { showModal: (t, k) => (dlg = E('div', {}, k)) }, E, (s) => s, {}, { setTimeout: (f, ms) => { now += ms; setImmediate(f); } }, {}, { now: () => now } ]);
		await P.run();
		return { text: text(dlg), seen, log };
	};
	const cut = new SyntaxError('Unexpected end of JSON input'), ok = { code: 0, stdout: 'OK: 40 MiB in 190 packages' }, gone = named('NotFoundError');

	let r = await run([ ok ], [ gone ]);
	assert.deepStrictEqual(r.log, [ 'upgrade' ]);
	assert.ok(/All packages were upgraded/.test(r.text));

	r = await run([ cut, ok ], [ '(1/9) Upgrading a', '(1/9) Upgrading a\n(2/9) Upgrading tailscale\n', gone ]);
	assert.deepStrictEqual(r.log, [ 'upgrade', 'look', 'look', 'look', 'upgrade' ], 'waits until it has finished, then asks for the result');
	assert.ok(/goes on in the router/.test(r.seen[1]) && /\(2\/9\) Upgrading tailscale/.test(r.seen[2]), 'says so, and shows how far it is');
	assert.ok(/All packages were upgraded/.test(r.text) && !/Unable/.test(r.text));

	r = await run([ cut, { code: 1, stderr: 'no space left' } ], [ gone ]);
	assert.ok(/no space left/.test(r.text) && /failed/.test(r.text), 'a real failure is still one');

	r = await run([ named('Error'), ok ], [ named('Error'), named('Error'), 'x', gone ]);
	assert.ok(/All packages were upgraded/.test(r.text), 'the web server itself was upgraded');

	r = await run([ cut ], [ named('PermissionError') ]);
	assert.ok(/Wait a few minutes/.test(r.text) && !/Unable/.test(r.text), 'signed in before this version: cannot look, and says what to do');

	r = await run([ cut ], [ 'stuck' ]);
	assert.ok(/Wait a few minutes/.test(r.text) && r.log.length < 1000, 'does not wait for ever');

	r = await run([ named('PermissionError') ], [ gone ]);
	assert.ok(/Unable to run/.test(r.text)); assert.deepStrictEqual(r.log, [ 'upgrade' ]);
}

const tests = { header, upgrade }, only = process.argv[2];
(async () => {
	let bad = 0;
	for (const n of Object.keys(tests)) if (!only || only === n) await tests[n]().catch((e) => { bad = 1; console.error(n + ': ' + e.message); });
	if (bad) process.exit(1);
	console.log('Patience passed');
})();
