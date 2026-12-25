// "wifi reload" for tests/unisense/test.py: the networks hostapd would have
// afterwards, from /etc/config/wireless. A radio on the channel in the state's
// "broken" does not come up; its devices keep their network when it has the same name.
// hostapd shows a network only once it sends (hostapd_start_beacon): on a radar channel
// that is after the check, here "cac" seconds.
'use strict';
import { readfile, writefile, rename, open } from 'fs';
import { cursor } from 'uci';

const FILE = getenv('ROUTER_STATE');
let f = open(FILE + '.calls', 'a'); f.write('wifi ' + ARGV[0] + '\n'); f.close();
let w = json(readfile(FILE)), old = w.bss, c = cursor(), radios = {}, i = 0, late = false;
w.bss = {};
c.foreach('wireless', 'wifi-device', (s) => { radios[s['.name']] = { s, phy: i++, n: 0 }; });
c.foreach('wireless', 'wifi-iface', (s) => {
	let r = radios[s.device];
	if (!r || r.s.disabled == '1' || s.disabled == '1' || (s.mode ?? 'ap') != 'ap' || r.s.channel == w.broken) return;
	let ch = r.s.channel == 'auto' ? (r.s.band == '2g' ? 1 : 36) : +r.s.channel, dfs = ch >= 52 && ch <= 144;
	if (dfs && w.cac) { late = true; if (ARGV[1] != 'late') { r.n++; return; } }
	let name = s.ifname ?? `phy${r.phy}-ap${r.n++}`, was = filter(values(old), (o) => o.status.ssid == s.ssid && (o.status.freq < 3000) == (r.s.band == '2g'))[0];
	w.bss[name] = { clients: was?.clients ?? {}, status: { driver: 'nl80211', status: 'ENABLED', ssid: s.ssid,
		freq: r.s.band == '2g' ? 2407 + 5 * ch : r.s.band == '6g' ? 5950 + 5 * ch : 5000 + 5 * ch, channel: ch,
		airtime: { time: 100, time_busy: 20, utilization: 51 }, dfs: { cac_seconds: 0, cac_active: false, cac_seconds_left: 0 } } };
});
writefile(FILE + '.tmp', sprintf('%J', w));
rename(FILE + '.tmp', FILE);
if (late && ARGV[1] != 'late') system(`(sleep ${w.cac}; ${getenv('UNISENSE_WIFI')} radar late) </dev/null >/dev/null 2>&1 &`);
