// What procd, netifd and hostapd answer on a real access point, for
// tests/unisense/test.py. The hostapd replies follow
// package/network/services/hostapd/src/src/ap/ubus.c (get_clients, get_status).
'use strict';
import { connect } from 'ubus';
import { readfile } from 'fs';
import * as uloop from 'uloop';

uloop.init();
let u = connect(), W = () => json(readfile(getenv('ROUTER_STATE')));
let reply = (f) => ({ call: (req) => req.reply(f()) });

u.publish('system', {
	board: reply(() => ({ kernel: '6.6.119', hostname: W().host, system: 'ARMv8 Processor rev 4', model: 'Test AP 3000',
		board_name: 'test,ap3000', rootfs_type: 'squashfs', release: { distribution: 'OpenWrt', version: '24.10.6', description: 'OpenWrt 24.10.6 r28739' } })),
	info: reply(() => ({ localtime: 1766000000, uptime: 93784, load: [ 13107, 6553, 3276 ],
		memory: { total: 512000000, free: 200000000, shared: 1000, buffered: 1000, available: 300000000, cached: 1000 } }))
});
u.publish('network.interface', { dump: reply(() => ({ interface: W().interfaces })) });
function radio(name) {   // a function: a loop's variable is shared by the closures made in it
	u.publish('hostapd.' + name, {
		get_status: reply(() => W().bss[name].status),
		get_clients: reply(() => ({ freq: W().bss[name].status.freq, clients: W().bss[name].clients })),
		del_client: reply(() => ({ deleted: true }))
	});
}
map(keys(W().bss), radio);
uloop.run();
