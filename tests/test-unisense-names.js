// Network Map: names and addresses from a connected UniSense firewall.
// Runs the real netmap.js model with an access point's data. node tests/test-unisense-names.js
'use strict';
const fs = require('fs'), path = require('path'), assert = require('assert');
String.prototype.format = function() { let i = 0; const a = arguments; return this.replace(/%[sd]/g, () => a[i++]); };
const hosts = [];
const src = fs.readFileSync(path.join(__dirname, '../luci-theme-uniwrt/htdocs/luci-static/resources/view/uniwrt/netmap.js'), 'utf8');
const doc = { addEventListener() {}, documentElement: { getAttribute: () => null }, querySelectorAll: () => [] };
const uci = { sections: (c, t, f) => hosts, load: () => Promise.resolve(), get: () => null };
const make = () => Object.assign(Object.create(new Function('view', 'rpc', 'poll', 'ui', 'uci', 'L', '_', 'N_', 'E', 'document', 'window', 'sessionStorage', src)(
	{ extend: (o) => o }, { declare: () => () => Promise.resolve({}) }, {}, {}, uci, { hasSystemFeature: () => false, resolveDefault: (p) => p }, (s) => s, (n, a, b) => n === 1 ? a : b,
	() => ({}), doc, { addEventListener() {} }, { getItem: () => null })), {});
const TV = 'AA:BB:CC:00:00:01', PC = 'AA:BB:CC:00:00:02', NAS = 'AA:BB:CC:00:00:03';
const data = () => ({
	t: 1000, fdb: {}, hints: { [PC]: { name: 'known-here', ipaddrs: [ '192.168.1.20' ], ip6addrs: [] } },
	wifi: { radio0: { up: true, config: {}, interfaces: [ { ifname: 'phy0-ap0', config: { mode: 'ap', ssid: 'Home' }, iwinfo: {} } ] } },
	assoc: { 'phy0-ap0': [ TV, PC, NAS ].map((mac) => ({ mac, signal: -50, rx: { bytes: 1 }, tx: { bytes: 1 } })) },
	devs: { 'br-lan': { bridge: true, mac: '02:00:00:00:00:01', ports: [ 'lan1', 'phy0-ap0' ], stats: {} }, lan1: {}, 'phy0-ap0': { wireless: true } },
	ifaces: [ { interface: 'lan', up: true, l3_device: 'br-lan', route: [ { target: '0.0.0.0', mask: 0, nexthop: '192.168.1.1' } ], 'ipv4-address': [ { address: '192.168.1.2', mask: 24 } ] } ]
});
const clients = (m) => { const o = {}; m.groups.forEach((g) => g.clients.forEach((c) => { o[c.mac] = c; })); return o; };
let map = make(), m = map.model(data(), {}), c = clients(m);
assert(m.ap, 'an access point');
assert.strictEqual(c[TV].label, TV, 'not connected: the address, as before');
assert.strictEqual(map.noIp, 2);
map = make();
map.us = { paired: true, names: { [TV.toLowerCase()]: [ 'Living Room TV', '192.168.1.50' ], [PC.toLowerCase()]: [ 'Gaming PC', '192.168.1.99' ], [NAS.toLowerCase()]: [ '', 'fe80::3' ] } };
hosts.push({ '.name': 'h1', mac: NAS, name: 'My own name' });
c = clients(map.model(data(), {}));
assert.deepStrictEqual([ c[TV].label, c[TV].ips[0], c[TV].type ], [ 'Living Room TV', '192.168.1.50', 'tv' ], 'name, address and a fitting icon');
assert.deepStrictEqual([ c[PC].label, c[PC].ips[0] ], [ 'Gaming PC', '192.168.1.20' ], 'the firewall\'s name, the address this router saw itself');
assert.deepStrictEqual([ c[NAS].label, c[NAS].ips.length ], [ 'My own name', 0 ], 'a name you chose here always wins');
assert.strictEqual(map.noIp, 1);
for (const bad of [ {}, { names: null }, { names: { [TV.toLowerCase()]: null } }, { names: { [TV.toLowerCase()]: [] } } ]) { map.us = bad; map.model(data(), {}); }
console.log('Names from UniSense on the Network Map passed');
