// What procd, netifd, hostapd and iwinfo answer on a real access point, for
// tests/unisense/test.py. The replies follow their sources:
//   hostapd  package/network/services/hostapd/src/src/ap/ubus.c (get_clients,
//            get_status, del_client with its ban list, list_bans)
//   iwinfo   rpcd's iwinfo.c
// The networks are those in the state file, which wifi.uc writes on "wifi reload".
'use strict';
import { connect } from 'ubus';
import { cursor } from 'uci';
import { readfile, writefile, open, popen, stat } from 'fs';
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
// netifd: the interfaces of the state file, and the guest network when its bridge is there
u.publish('network.interface', { dump: reply(() => {
	let list = W().interfaces, ip = cursor().get('network', 'usguest', 'ipaddr');
	if (ip && stat('/sys/class/net/br-usguest')) push(list, { interface: 'usguest', up: true, l3_device: 'br-usguest', device: 'br-usguest', 'ipv4-address': [ { address: ip, mask: 24 } ], route: [] });
	return { interface: list };
}) });

// netifd tells the passwords here, too
u.publish('network.wireless', { status: reply(() => W().wireless ?? {}) });

// procd: starts what a service script asks for, ends it, and runs "start" when an interface it waits for comes up
let services = {};
function halt(name) {
	for (let pid in services[name]?.pids ?? []) system([ 'kill', pid ]);
	if (services[name]) services[name].pids = [];
}
u.publish('service', {
	set: { args: { name: '', script: '', instances: {}, triggers: [], data: {} }, call: (req) => {
		let a = req.args, want = sprintf('%J', a.instances ?? {}), was = services[a.name];
		// what already runs, and is asked for again just the same, keeps running
		if (was?.want == want && length(was.pids) && stat('/proc/' + was.pids[0])) { req.reply({}); return; }
		halt(a.name);
		services[a.name] = { triggers: sprintf('%J', a.triggers ?? []), pids: [], want };
		for (let k, i in a.instances ?? {}) {
			let cmd = join(' ', map(i.command, (w) => "'" + w + "'")), p = popen('exec ' + cmd + ' </dev/null >/dev/null 2>&1 & echo $!', 'r');
			push(services[a.name].pids, trim(p.read('all')));
			p.close();
			note('service ' + a.name + ' ' + join(' ', i.command));
		}
		req.reply({});
	} },
	delete: { args: { name: '' }, call: (req) => { halt(req.args.name); delete services[req.args.name]; req.reply({}); } },
	list: { args: { name: '' }, call: (req) => req.reply({}) },
	state: { args: { spawn: false, name: '' }, call: (req) => req.reply({}) },
	event: { args: { type: '', data: {} }, call: (req) => req.reply({}) }
});
u.publish('network', { reload: reply(() => {
	let c = cursor(), ip = c.get('network', 'usguest', 'ipaddr'), there = !!stat('/sys/class/net/br-usguest');
	note('network reload');
	if (ip && !there) {
		system('ip link add br-usguest address 02:aa:00:00:00:77 type bridge && ip addr add ' + ip + '/24 dev br-usguest && ip link set br-usguest up');
		for (let name, s in services) if (index(s.triggers, '"usguest"') >= 0)
			system('(sleep 1; /etc/init.d/' + name + ' start) </dev/null >/dev/null 2>&1 &');
	}
	else if (!ip && there) system('ip link del br-usguest');
	system('while ip rule del iif br-usguest 2>/dev/null; do :; done');
	c.foreach('network', 'rule', (s) => {
		if (s.in == 'usguest' && s.action == 'prohibit') system(`ip rule add iif br-usguest to ${s.dest} prohibit priority ${s.priority}`);
	});
	return {};
}) });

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
// its neighbour list; as in ubus.c, asking for it or setting it switches the answering on
let around = {}, own = (name) => {
	let s = W().bss[name]?.status, m = sprintf('02:11:22:33:%02x:%02x', s?.freq / 1000, s?.channel);
	return [ m, s?.ssid, replace(m, /:/g, '') + sprintf('8f0000005101%02x', s?.channel) ];
};
function network(name) {   // a function: a loop's variable is shared by the closures made in it
	bans[name] = {};
	around[name] = { on: false, trans: false, list: [] };
	let more = W().bss[name]?.status?.freq > 5000 ? { bss_transition_request: { args: { addr: '' }, call: (req) => { note('PUSHED ' + name); req.reply({}); } } } : {};
	return u.publish('hostapd.' + name, {
		...more,
		rrm_nr_get_own: reply(() => { around[name].on = true; return { value: own(name) }; }),
		rrm_nr_list: reply(() => { around[name].on = true; return { list: around[name].list }; }),
		rrm_nr_set: { args: { list: [] }, call: (req) => {
			around[name].on = true;
			note('neighbours ' + name + ' ' + length(req.args.list));
			// an empty name: that of this network
			around[name].list = map(req.args.list, (x) => [ x[0], length(x[1]) ? x[1] : own(name)[1], x[2] ]);
			req.reply({});
		} },
		bss_mgmt_enable: { args: { neighbor_report: false, beacon_report: false, link_measurement: false, bss_transition: false }, call: (req) => { around[name].trans = !!req.args.bss_transition; req.reply({}); } },
		test_around: reply(() => around[name]),
		get_status: reply(() => W().bss[name]?.status),
		get_clients: reply(() => ({ freq: W().bss[name]?.status?.freq, clients: W().bss[name]?.clients ?? {} })),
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
let steering, timer, sync = () => {
	let want = {}, s;
	try { want = W().bss; s = W().steering; } catch (e) { }
	if (s && !steering) steering = u.publish(s, { get_config: reply(() => ({})) });
	else if (!s && steering) { steering.remove(); steering = null; }
	for (let n in keys(objects)) if (!want[n]) { objects[n].remove(); delete objects[n]; }
	for (let n in want) objects[n] ??= network(n);
	timer.set(100);
};
timer = uloop.timer(1, sync);
uloop.run();
