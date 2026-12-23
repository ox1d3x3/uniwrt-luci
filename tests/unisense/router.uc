// What procd, netifd, hostapd and iwinfo answer on a real access point, for
// tests/unisense/test.py. The replies follow their sources:
//   hostapd  package/network/services/hostapd/src/src/ap/ubus.c (get_clients,
//            get_status, del_client with its ban list, list_bans)
//   iwinfo   rpcd's iwinfo.c
// The networks are those in the state file, which wifi.uc writes on "wifi reload".
'use strict';
import { connect } from 'ubus';
import { readfile, writefile, open } from 'fs';
import * as uloop from 'uloop';

uloop.init();
const FILE = getenv('ROUTER_STATE');
let u = connect(), W = () => json(readfile(FILE)), objects = {}, bans = {};
let reply = (f) => ({ call: (req) => req.reply(f(req)) });
let note = (line) => { let f = open(FILE + '.calls', 'a'); f.write(line + '\n'); f.close(); };

u.publish('system', {
	board: reply(() => ({ kernel: '6.6.119', hostname: W().host, system: 'ARMv8 Processor rev 4', model: 'Test AP 3000',
		board_name: 'test,ap3000', rootfs_type: 'squashfs', release: { distribution: 'OpenWrt', version: '24.10.6', description: 'OpenWrt 24.10.6 r28739' } })),
	info: reply(() => ({ localtime: 1766000000, uptime: 93784, load: [ 13107, 6553, 3276 ],
		memory: { total: 512000000, free: 200000000, shared: 1000, buffered: 1000, available: 300000000, cached: 1000 } }))
});
u.publish('network.interface', { dump: reply(() => ({ interface: W().interfaces })) });

let dev = { device: '', ubus_rpc_session: '' };   // uhttpd adds the session
u.publish('iwinfo', {
	info: { args: dev, call: (req) => req.reply(W().iwinfo[req.args.device]?.info ?? {}) },
	freqlist: { args: dev, call: (req) => req.reply({ results: W().iwinfo[req.args.device]?.freqlist ?? [] }) },
	txpowerlist: { args: dev, call: (req) => req.reply({ results: W().iwinfo[req.args.device]?.txpowerlist ?? [] }) },
	survey: { args: dev, call: (req) => req.reply({ results: W().iwinfo[req.args.device]?.survey ?? [] }) },
	scan: { args: dev, call: (req) => { note('scan ' + req.args.device); req.reply({ results: W().iwinfo[req.args.device]?.scan ?? [] }); } },
	assoclist: { args: dev, call: (req) => req.reply({ results: [] }) }
});

// hostapd compares addresses, not text; ff:ff:ff:ff:ff:ff is everyone
let same = (a, b) => lc(a) == lc(b) || lc(b) == 'ff:ff:ff:ff:ff:ff';
function network(name) {   // a function: a loop's variable is shared by the closures made in it
	bans[name] = {};
	return u.publish('hostapd.' + name, {
		get_status: reply(() => W().bss[name]?.status),
		get_clients: reply(() => ({ freq: W().bss[name].status.freq, clients: W().bss[name].clients })),
		list_bans: reply(() => ({ clients: filter(keys(bans[name]), (m) => bans[name][m] > time()) })),
		del_client: { args: { addr: '', reason: 0, deauth: false, ban_time: 0 }, call: (req) => {
			let a = req.args, w = W();
			note(sprintf('del_client %s %s ban=%s reason=%s', name, a.addr, a.ban_time ?? '-', a.reason ?? 'random'));
			if (a.ban_time != null) {
				// time * 1000 in a 32-bit int, as in the C code
				let us = a.ban_time * 1000;
				us = us > 2147483647 ? us - 4294967296 : us;
				if (us > 0) bans[name][lc(a.addr)] = time() + us / 1000000; else delete bans[name][lc(a.addr)];
			}
			for (let m in keys(w.bss[name].clients)) if (same(m, a.addr)) delete w.bss[name].clients[m];
			writefile(FILE, sprintf('%J', w));
			req.reply({ deleted: true });
		} }
	});
}
let timer, sync = () => {
	let want = {};
	try { want = W().bss; } catch (e) { }
	for (let n in keys(objects)) if (!want[n]) { objects[n].remove(); delete objects[n]; }
	for (let n in want) objects[n] ??= network(n);
	timer.set(100);
};
timer = uloop.timer(1, sync);
uloop.run();
