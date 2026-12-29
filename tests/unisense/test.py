#!/usr/bin/env python3
"""
The UniSense connection on OpenWrt's real services.

    sudo python3 tests/unisense/test.py <prefix from build-services.sh> [<UniSense checkout>]

With a checkout of ox1d3x3/unisense, UniSense's own client uses the code too.

Starts a release's own ubusd, rpcd and uhttpd (HTTP and HTTPS) with this repository's plugin and
ACL files, and talks to them the way UniSense does: JSON-RPC on /ubus. procd, netifd and hostapd
are stand-ins with the same reply format (router.uc). Runs in its own mount and network
namespace (with a real br-lan), so the machine's /etc/config and ports are never touched.
"""
import re
import base64
import hashlib
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, '..', '..', 'luci-theme-uniwrt', 'root', 'usr', 'share', 'rpcd')
PREFIX = os.path.abspath(sys.argv[1])
if not os.environ.get('IN_NS'):
    os.environ['IN_NS'] = '1'
    os.execvp('unshare', ['unshare', '-m', '-n', '--propagation', 'private', sys.executable, *sys.argv])

T = tempfile.mkdtemp(prefix='unisense-ap.')
PSK = 'planted-' + os.urandom(6).hex()          # random: searched for in process lists, where this file's text may be too
ENV = dict(os.environ, LD_LIBRARY_PATH=PREFIX + '/lib', PATH=PREFIX + '/bin:' + PREFIX + '/sbin:' + os.environ['PATH'],
           UNISENSE_UHTTPD=T + '/uhttpd', UNISENSE_UHTTPD_UBUS=PREFIX + '/lib/uhttpd_ubus.so',
           UNISENSE_TLS_LIB=PREFIX + '/lib/libustream-ssl.so', ROUTER_STATE=T + '/state.json',
           UNISENSE_WIFI=T + '/wifi', UNISENSE_REBOOT=T + '/reboot', UNISENSE_HOSTAPD=T + '/hostapd', UNISENSE_GUEST_RUN=T + '/guest', UNISENSE_HOME_EVERY='1', UNISENSE_HOME_IDLE='4',
           UNISENSE_LED=T + '/led', UNISENSE_LOGREAD=T + '/logread', UNISENSE_SYSUPGRADE=T + '/sysupgrade', UNISENSE_OTA=T + '/ota', UNISENSE_SYS=T + '/sys', UNISENSE_PROC=T + '/proc')
HTTP, HTTPS = 18080, 18443
procs, npass, fails = [], 0, []


def check(name, ok, got=''):
    global npass
    if ok:
        npass += 1
        print('  ok  ' + name)
    else:
        fails.append(name)
        print('FAIL  %s  %s' % (name, got))


def start(*cmd, **kw):
    p = subprocess.Popen(cmd, env=ENV, stdout=kw.pop('stdout', subprocess.DEVNULL), stderr=open(T + '/log', 'a'), **kw)
    procs.append(p)
    return p


def sh(*cmd):
    return subprocess.run(cmd, env=ENV, capture_output=True, text=True)


def local(method, args=None, obj='unisense.ap'):
    """what LuCI's own session gets (root on the router's bus)"""
    r = sh('ubus', '-t', '8', 'call', obj, method, json.dumps(args or {}))
    return json.loads(r.stdout) if r.stdout.strip() else {'exit': r.returncode, 'err': r.stderr}


def rpc(sid, obj, method, args=None, base=None):
    """what UniSense gets: (result code or error code, data)"""
    ctx = ssl._create_unverified_context()
    body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'call', 'params': [sid, obj, method, args or {}]}).encode()
    req = urllib.request.Request(base or 'https://127.0.0.1:%d/ubus' % HTTPS, body, {'Content-Type': 'application/json'})
    raw = urllib.request.urlopen(req, timeout=10, context=ctx).read().decode()
    REPLIES.append(raw)
    d = json.loads(raw)
    if 'error' in d:
        return d['error']['code'], None
    return d['result'][0], (d['result'][1] if len(d['result']) > 1 else None)


REPLIES = []
BOOT, BOOT_COPY = '/etc/uci-defaults/00-unisense-undo', '/etc/unisense-undo.wireless'
NOBODY = '0' * 32


def sign_in(key, user='unisense', base=None):
    code, d = rpc(NOBODY, 'session', 'login', {'username': user, 'password': key}, base)
    return d['ubus_rpc_session'] if code == 0 and d else None


def decode(code):
    assert code.startswith('USAP1.')
    return json.loads(base64.b64decode(code[6:]))


def sta(signal, rx, tx, **kw):
    flags = {k: False for k in ('auth', 'assoc', 'authorized', 'preauth', 'wds', 'wmm', 'ht', 'vht', 'he', 'wps', 'mfp')}
    flags.update(auth=True, assoc=True, authorized=True, wmm=True)
    flags.update(kw)
    return dict(flags, mbo=False, rrm=[0, 0, 0, 0, 0], extended_capabilities=[0, 0, 0, 0, 0, 0, 0, 64], aid=1, signature='',
                bytes={'rx': rx, 'tx': tx}, airtime={'rx': 1, 'tx': 1}, packets={'rx': 1, 'tx': 1}, rate={'rx': 86670000, 'tx': 120090000}, signal=signal)      # 10 bit/s: hostapd's kbit/s, times 100 again in ubus.c


def bss(ssid, freq, ch, clients, status='ENABLED'):
    return {'status': {'driver': 'nl80211', 'status': status, 'bssid': '02:11:22:33:44:55', 'ssid': ssid, 'freq': freq, 'channel': ch, 'op_class': 0,
                       'beacon_interval': 100, 'phy': 'phy0', 'rrm': {'neighbor_report_tx': 0}, 'wnm': {},
                       'airtime': {'time': 100, 'time_busy': 20, 'utilization': 51}, 'dfs': {'cac_seconds': 0, 'cac_active': False, 'cac_seconds_left': 0}},
            'clients': clients}


STATE = {
    'host': 'Upstairs AP',
    'interfaces': [
        {'interface': 'loopback', 'up': True, 'l3_device': 'lo', 'ipv4-address': [{'address': '127.0.0.1', 'mask': 8}], 'route': []},
        {'interface': 'lan', 'up': True, 'l3_device': 'br-lan', 'device': 'br-lan', 'ipv4-address': [{'address': '192.168.1.2', 'mask': 24}],
         'route': [{'target': '0.0.0.0', 'mask': 0, 'nexthop': '192.168.1.1'}]}],
    'bss': {
        'phy0-ap0': bss('Home', 2437, 6, {'aa:bb:cc:00:00:01': sta(-61, 1000, 2000), 'aa:bb:cc:00:00:02': sta(-70, 1, 2, authorized=False)}),
        'phy1-ap0': bss('Home', 5180, 36, {'AA:BB:CC:00:00:03': sta(-48, 5000000000, 7000000000, ht=True, vht=True, he=True)}),
        'phy2-ap0': bss('Café 6E <b>', 5975, 5, {}),
    },
    'iwinfo': {
        'radio0': {'info': {'phy': 'phy0', 'hwmodes': ['b', 'g', 'n', 'ax'], 'htmodes': ['HT20', 'HT40', 'HE20', 'HE40'], 'country': 'AU', 'txpower': 20, 'channel': 6},
                   'freqlist': [{'band': 2, 'channel': c, 'mhz': 2407 + 5 * c, 'restricted': False, 'active': c == 6} for c in range(1, 14)],
                   'txpowerlist': [{'dbm': d, 'mw': 1, 'active': d == 20} for d in range(0, 21)],
                   'survey': [{'mhz': 2437, 'noise': -90, 'active_time': 1000, 'busy_time': 400}],
                   'scan': [{'ssid': 'Neighbour', 'bssid': '02:99:00:00:00:01', 'mode': 'Master', 'channel': 6, 'mhz': 2437, 'signal': -60, 'quality': 50, 'quality_max': 70}]},
        'radio1': {'info': {'phy': 'phy1', 'hwmodes': ['ac', 'ax', 'n'], 'htmodes': ['HT20', 'HT40', 'VHT80', 'HE20', 'HE40', 'HE80', 'HE160'], 'country': 'AU', 'txpower': 23, 'channel': 36},
                   'freqlist': [{'band': 5, 'channel': c, 'mhz': 5000 + 5 * c, 'restricted': c == 144, 'active': c == 36} for c in (36, 40, 44, 48, 52, 56, 100, 144, 149, 153)],
                   'txpowerlist': [{'dbm': d, 'mw': 1} for d in range(0, 24)], 'survey': [], 'scan': []},
        'radio2': {'info': {'phy': 'phy2', 'hwmodes': ['ax'], 'htmodes': ['HE20', 'HE80', 'HE160'], 'country': 'AU', 'txpower': 23},
                   'freqlist': [{'band': 6, 'channel': c, 'mhz': 5950 + 5 * c, 'restricted': False} for c in (5, 21, 37)], 'txpowerlist': [], 'survey': [], 'scan': []},
    }}


WIRELESS = '''config wifi-device 'radio0'
	option type 'mac80211'
	option path 'platform/soc/18000000.wifi'
	option band '2g'
	option channel '6'
	option htmode 'HE20'
	option country 'AU'
	option cell_density '0'

config wifi-iface 'default_radio0'
	option device 'radio0'
	option network 'lan'
	option mode 'ap'
	option ssid 'Home'
	option encryption 'sae-mixed'
	option key '%s'

config wifi-device 'radio1'
	option type 'mac80211'
	option band '5g'
	option channel '36'
	option htmode 'HE80'
	option country 'AU'
	option txpower '20'

config wifi-iface
	option device 'radio1'
	option network 'lan'
	option mode 'ap'
	option ssid 'Home'
	option encryption 'psk2+ccmp'
	option key '%s'
	option ieee80211r '1'

config wifi-iface 'office'
	option device 'radio1'
	option network 'lan'
	option mode 'ap'
	option ssid 'Office'
	option encryption 'wpa2'
	option auth_secret '%s'
	option disabled '1'

config wifi-iface 'uplink'
	option device 'radio1'
	option mode 'sta'
	option ssid 'Upstream'
	option key '%s'

config wifi-device 'radio2'
	option type 'mac80211'
	option band '6g'
	option channel '5'
	option htmode 'HE160'
	option disabled '1'

config wifi-iface 'default_radio2'
	option device 'radio2'
	option network 'lan'
	option mode 'ap'
	option ssid 'Café 6E <b>'
	option encryption 'sae'
	option key '%s'
''' % ((PSK,) * 5)


START = {k: json.loads(json.dumps(v)) for k, v in STATE['bss'].items()}


def write_state():
    with open(T + '/state.new', 'w') as f:
        json.dump(STATE, f)
    os.replace(T + '/state.new', T + '/state.json')


def setup():
    for c in ('link set lo up', 'link add br-lan address 02:aa:00:00:00:01 type bridge', 'addr add 192.168.1.2/24 dev br-lan', 'link set br-lan up'):
        subprocess.check_call(['ip', *c.split()])
    subprocess.check_call(['mount', '-t', 'sysfs', 'sysfs', '/sys'])       # this namespace's interfaces
    os.makedirs(T + '/config')
    os.makedirs(T + '/www')
    with open(T + '/config/rpcd', 'w') as f:
        f.write("config rpcd\n\toption socket /var/run/ubus/ubus.sock\n\toption timeout 30\n\n"
                "config login\n\toption username 'root'\n\toption password '$p$root'\n\tlist read '*'\n\tlist write '*'\n")
    with open(T + '/config/wireless', 'w') as f:
        f.write(WIRELESS)
    with open(T + '/config/network', 'w') as f:
        f.write("config interface 'loopback'\n\toption device 'lo'\n\nconfig interface 'lan'\n\toption device 'br-lan'\n\toption proto 'static'\n\n"
                "config interface 'guest'\n\toption proto 'none'\n\nconfig interface 'wan'\n\toption proto 'dhcp'\n\nconfig interface 'wan6'\n\toption proto 'dhcpv6'\n")
    with open(T + '/wifi', 'w') as f:                    # what /sbin/wifi would do
        f.write('#!/bin/sh\nexec %s/bin/ucode -L %s/lib/ucode %s/wifi.uc "$@"\n' % (PREFIX, PREFIX, HERE))
    with open(T + '/reboot', 'w') as f:
        f.write('#!/bin/sh\necho reboot >> %s/state.json.calls\n' % T)
    with open(T + '/hostapd', 'w') as f:                 # hostapd -vsae, -vowe
        f.write('#!/bin/sh\n[ "$1" = -vsae ] || [ "$1" = -vowe ]\n')
    with open(T + '/led', 'w') as f:                     # OpenWrt 25.12's /etc/init.d/led, as far as it is used
        f.write('#!/bin/sh\nturnoff() { :; }\necho "led $1" >> %s/state.json.calls\n' % T)
    with open(T + '/logread', 'w') as f:
        f.write('#!/bin/sh\n[ "$1 $2" = "-l 300" ] || exit 1\ni=0; while [ $i -lt 305 ]; do i=$((i + 1)); echo "Thu Dec 24 2026 daemon.info hostapd: line $i <b> & \\"quoted\\""; done\n')
    # "sysupgrade -l" lists what is kept; the updater's status is the real script's, only "start" is made up
    with open(T + '/sysupgrade', 'w') as f:
        f.write('#!/bin/sh\n[ "$1" = -l ] || exit 1\nfind /etc/config %s/keep -type f 2>/dev/null; cat %s/more 2>/dev/null; :\n' % (T, T))
    with open(T + '/ota', 'w') as f:
        f.write('#!/bin/sh\necho "ota $*" >> %s/state.json.calls\n[ "$1" != start ] || { echo \'{"version":"2.6.0","run":{"state":"running"}}\'; exit; }\nUNIWRT_ROOT=%s/otaroot exec sh %s/../../libexec/uniwrt-ota "$1"\n' % (T, T, PKG))
    machine()
    with open(T + '/config/system', 'w') as f:
        f.write("config system\n\toption hostname 'loft'\n\nconfig timeserver 'ntp'\n\toption enabled '1'\n")
    for f in ('wifi', 'reboot', 'hostapd', 'led', 'logread', 'sysupgrade', 'ota'):
        os.chmod(T + '/' + f, 0o755)
    with open(T + '/config/uhttpd', 'w') as f:
        f.write("config uhttpd 'main'\n\tlist listen_http '0.0.0.0:%d'\n\tlist listen_https '0.0.0.0:%d'\n\toption cert '%s/crt'\n\toption key '%s/key'\n"
                "\toption ubus_prefix '/ubus'\n" % (HTTP, HTTPS, T, T))
    global ROOT
    ROOT = openwrt_root()
    os.makedirs('/etc/config', exist_ok=True)
    subprocess.check_call(['mount', '--bind', T + '/config', '/etc/config'])
    os.makedirs('/var/run/ubus', exist_ok=True)
    subprocess.check_call(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes', '-days', '30', '-subj', '/CN=OpenWrt',
                           '-keyout', T + '/key', '-out', T + '/crt.pem'], stderr=subprocess.DEVNULL)
    subprocess.check_call(['openssl', 'x509', '-in', T + '/crt.pem', '-outform', 'DER', '-out', T + '/crt.der'])
    shutil.copy(T + '/crt.der', T + '/crt')              # OpenWrt writes its own certificate as DER
    with open(T + '/uhttpd', 'w') as f:                  # -m from the release's own uhttpd
        f.write('#!/bin/sh\nexec %s/bin/uhttpd "$@"\n' % PREFIX)
    os.chmod(T + '/uhttpd', 0o755)
    shutil.rmtree('/tmp/unisense', ignore_errors=True)
    share = PREFIX + '/share/rpcd'
    for sub in ('ucode', 'acl.d'):
        shutil.rmtree(share + '/' + sub, ignore_errors=True)
        os.makedirs(share + '/' + sub)
    shutil.copy(PKG + '/ucode/unisense-ap', share + '/ucode/')
    for f in ('unisense-ap.json', 'luci-theme-uniwrt.json'):
        shutil.copy(PKG + '/acl.d/' + f, share + '/acl.d/')
    # the part of OpenWrt's own file that lets anyone sign in
    with open(share + '/acl.d/unauthenticated.json', 'w') as f:
        json.dump({'unauthenticated': {'description': '', 'read': {'ubus': {'session': ['access', 'login']}}}}, f)
    write_state()
    start('ubusd')
    for _ in range(100):                                 # a busy machine takes its time
        if sh('ubus', 'list').returncode == 0:
            break
        time.sleep(0.1)
    global ROUTER
    ROUTER = start(PREFIX + '/bin/ucode', '-L', PREFIX + '/lib/ucode', HERE + '/router.uc')
    p = start('rpcd')
    with open(T + '/rpcd.pid', 'w') as f:
        f.write(str(p.pid))
    p = web(['-s', '0.0.0.0:%d' % HTTPS, '-C', T + '/crt', '-K', T + '/key'])
    t = time.time()
    while p.poll() is None and time.time() - t < 20:     # the bus can be ready before the web server is
        try:
            socket.create_connection(('127.0.0.1', HTTPS), 1).close()
            break
        except OSError:
            time.sleep(0.1)
    else:
        print('FAIL  uhttpd did not start (exit code %s)\n%s' % (p.poll(), open(T + '/log').read()))
        raise SystemExit(1)
    if os.environ.get('SHOW_START'):
        print('uhttpd was ready after %.2f s' % (time.time() - t))
    for _ in range(200):
        up = sh('ubus', 'list').stdout
        if 'unisense.ap' in up and 'hostapd.phy2-ap0' in up:
            return
        time.sleep(0.1)
    print('FAIL  the plugin did not load. On the bus: %s\n%s' % (up.split(), open(T + '/log').read()))
    raise SystemExit(1)


def openwrt_root():
    """rc.common, procd's shell side and the firewall of this release, over the machine's own files (in this namespace only)"""
    root = PREFIX + '/root'
    if not os.path.isdir(root):
        return False
    pkg = os.path.join(PKG, '..', '..', '..')
    for d in ('etc', 'usr/lib', 'usr/share'):
        up, work = T + '/ov/' + d.replace('/', '-'), T + '/ov/w-' + d.replace('/', '-')
        shutil.copytree(root + '/' + d, up, ignore=shutil.ignore_patterns('config'))
        os.makedirs(work)
        if d == 'etc':
            shutil.copy(pkg + '/etc/init.d/unisense-guest', up + '/init.d/')
            os.makedirs(up + '/rc.d', exist_ok=True)
        if d == 'usr/share':
            shutil.copytree(pkg + '/usr/share/nftables.d', up + '/nftables.d', dirs_exist_ok=True)
        subprocess.check_call(['mount', '-t', 'overlay', 'overlay', '-o', 'lowerdir=/%s,upperdir=%s,workdir=%s' % (d, up, work), '/' + d])
    os.makedirs(T + '/sbin')
    shutil.copy(root + '/sbin/fw4', T + '/sbin/')
    os.chmod(T + '/sbin/fw4', 0o755)
    with open(T + '/sbin/utpl', 'w') as f:               # on a router ucode finds its modules by itself
        f.write('#!/bin/sh\nexec %s/bin/utpl -L %s/lib/ucode -L /usr/share/ucode "$@"\n' % (PREFIX, PREFIX))
    os.chmod(T + '/sbin/utpl', 0o755)
    ENV['PATH'] = T + '/sbin:' + ENV['PATH']
    return True


def web(tls):
    return start('uhttpd', '-f', '-h', T + '/www', '-u', '/ubus', '-p', '0.0.0.0:%d' % HTTP, *tls)


def calls():
    f = T + '/state.json.calls'
    return open(f).read().splitlines() if os.path.exists(f) else []


def forget():
    if os.path.exists(T + '/state.json.calls'):
        os.unlink(T + '/state.json.calls')


def wait(f, secs=10):
    t = time.time()
    while time.time() - t < secs:
        if f():
            return True
        time.sleep(0.1)
    return False


def conf():
    return open(T + '/config/wireless').read()


def aged(token, secs):
    """the undo timer, as if it had been set earlier: a sleep that already ran for some time"""
    for p in subprocess.run(['pgrep', '-f', '^sleep 90$'], capture_output=True, text=True).stdout.split():
        os.kill(int(p), 15)


def put(path, text):
    os.makedirs(os.path.dirname(T + path), exist_ok=True)
    with open(T + path, 'w') as f:
        f.write(text)


def machine():
    """/proc and /sys of a router with a switch (its sockets are DSA ports behind eth0), a USB network card, two radios and a light"""
    put('/proc/stat', 'cpu  1000 0 1000 8000 0 0 0 0 0 0\ncpu0 500 0 500 4000 0 0 0 0 0 0\n')
    put('/sys/class/thermal/thermal_zone0/temp', '48700\n')
    put('/sys/class/thermal/cooling_device0/type', 'fan\n')
    put('/sys/class/hwmon/hwmon1/temp1_input', '61000\n')
    put('/sys/class/hwmon/hwmon2/temp1_input', '\n')            # a radio that is off
    put('/sys/class/leds/blue:status/brightness', '1\n')
    for name, index, link, ev, carrier, speed in (('eth0', 2, 2, '', '1', '2500'), ('lan2', 3, 2, 'DEVTYPE=dsa', '1', '1000'), ('lan3', 4, 2, 'DEVTYPE=dsa', '0', '-1'),
                                                 ('lan4', 5, 2, 'DEVTYPE=dsa', '1', '100'), ('eth1', 6, 6, '', '1', '-1'), ('phy0-ap0', 7, 7, 'DEVTYPE=wlan', '1', ''), ('br-lan', 8, 8, 'DEVTYPE=bridge', '1', '1000'), ('lo', 1, 1, '', '1', '')):
        d = '/sys/class/net/%s/' % name
        for k, v in (('ifindex', index), ('iflink', link), ('uevent', ev + '\nINTERFACE=' + name), ('carrier', carrier), ('speed', speed)):
            put(d + k, '%s\n' % v)
        if name in ('eth0', 'eth1', 'phy0-ap0'):
            put(d + 'device/vendor', 'x')
        if name == 'phy0-ap0':
            put(d + 'phy80211/index', '0')
        if name == 'br-lan':
            put(d + 'bridge/stp_state', '0')


def managing():
    def mine(method, args=None):
        return rpc(sid, 'unisense.ap', method, args)

    def change(ops, rev=None):
        return mine('wifi_set', {'rev': rev or mine('wifi')[1]['rev'], 'ops': ops})[1]

    BAD = ['ff:ff:ff:ff:ff:ff', '00:00:00:00:00:00', '01:00:5e:00:00:01', '33:33:00:00:00:01', '', 'x', None, 5, ['aa:bb:cc:00:00:01'], {}]
    # ---- the permission
    shutil.rmtree('/tmp/unisense-undo', ignore_errors=True)
    MANAGE = [('wifi', {}), ('guest', {'on': True}), ('home', {'on': True}), ('wifi_set', {'rev': 'x', 'ops': []}), ('wifi_keep', {'token': '0' * 16}), ('wifi_undo', {'token': '0' * 16}),
              ('wifi_key', {'id': 'default_radio0'}), ('block', {'macs': [], 'secs': 60}), ('kick', {'mac': 'aa:bb:cc:00:00:01'}), ('roam', {'what': 'own'}), ('reboot', {}), ('tool', {'what': 'log'}), ('backup', {}), ('update', {'what': 'status'})]
    d = local('pair')
    sid = sign_in(decode(d['code'])['k'])
    check('a plain code: status, no managing', d['manage'] is False and mine('status')[1]['manage'] is False and mine('status')[1]['api'] == 7 and local('info')['manage'] is False)
    ok = [m for m, a in MANAGE if mine(m, a)[0] == 0]
    check('without the permission rpcd refuses every managing call', not ok, ok)
    check('and Wi-Fi details from iwinfo', rpc(sid, 'iwinfo', 'scan', {'device': 'radio0'})[0] != 0)
    check('UniSense can not give itself the permission', mine('manage', {'on': True})[0] != 0 and mine('pair', {'manage': True})[0] != 0)
    key = decode(d['code'])['k']
    check('allowed later, without a new code', local('manage', {'on': True}) == {'ok': True, 'manage': True} and sign_in(key) is not None)
    check('the open session has to sign in again', mine('status')[1].get('error') == 'not-paired')
    sid = sign_in(key)
    check('then it may', mine('status')[1]['manage'] is True and mine('wifi')[0] == 0 and local('info')['manage'] is True)
    old = sid
    local('manage', {'on': False})
    res = {m: mine(m, a) for m, a in MANAGE}
    check('stopped: at once, also for a session that is still open', all(c != 0 or (x or {}).get('error') == 'not-allowed' for c, x in res.values()), res)
    # the right taken away by hand, in the file: rpcd still lets an open session through, only the helper's own check stops it
    local('manage', {'on': True})
    sid = sign_in(key)
    sh('uci', 'del_list', 'rpcd.unisense.read=unisense-ap-manage')
    sh('uci', 'commit', 'rpcd')
    res = {m: mine(m, a) for m, a in MANAGE}
    check('also when it was taken away in the file', all(c == 0 and (x or {}).get('error') == 'not-allowed' for c, x in res.values()) and mine('status')[1].get('manage') is False, res)
    d = local('pair', {'manage': True})
    sid = sign_in(decode(d['code'])['k'])
    check('a code with the permission', d['manage'] is True and mine('status')[1]['manage'] is True, d)
    check('the session from before stays out', all(c != 0 or (x or {}).get('error') == 'not-allowed' for c, x in (rpc(old, 'unisense.ap', m, a) for m, a in MANAGE)))
    refused = [('uci', 'get', {'config': 'wireless'}), ('file', 'read', {'path': '/etc/config/wireless'}), ('file', 'exec', {'command': '/bin/ls'}), ('system', 'reboot', {}),
               ('hostapd.phy0-ap0', 'del_client', {'addr': 'aa:bb:cc:00:00:01'}), ('unisense.ap', 'pair', {}), ('unisense.ap', 'manage', {'on': True}), ('unisense.ap', 'unpair', {})]
    ok = [m for o, m, a in refused if rpc(sid, o, m, a)[0] == 0]
    check('managing is these calls and nothing else', not ok, ok)

    # ---- reading
    w = mine('wifi')[1]
    r = {x['id']: x for x in w['radios']}
    n = {x['id']: x for x in w['nets']}
    anon = [i for i in n if i.startswith('cfg')][0]
    check('radios as they are set', r['radio0'] == {'id': 'radio0', 'band': '2.4', 'channel': '6', 'width': 'HE20', 'power': None, 'country': 'AU', 'on': True} and
          r['radio1']['power'] == 20 and r['radio2']['on'] is False and r['radio2']['band'] == '6', r)
    check('networks, also one without a name of its own', n['default_radio0']['security'] == 'mixed' and n[anon]['security'] == 'wpa2' and n[anon]['radio'] == 'radio1' and
          n['default_radio2']['ssid'] == 'Café 6E <b>' and n['default_radio0']['lan'] == 'lan' and n['default_radio0']['has_key'] is True, n)
    check('one with RADIUS is not simple; a client link is only counted', n['office']['simple'] is False and n['office']['security'] == 'other' and 'uplink' not in n and w['others'] == 1, n)
    check('the networks to put it on, never wan', w['lans'] == ['lan', 'guest'], w['lans'])
    check('WPA3 is there', w['features'] == {'sae': True, 'owe': True, 'guest': ROOT, 'home': ROOT} and w['pending'] is None and w['undone'] is None, w)
    check('no password in the settings', PSK not in json.dumps(w))
    check('one password, when asked for it', mine('wifi_key', {'id': 'default_radio0'})[1].get('key') == PSK)
    check('not for RADIUS, a client link or something else', [mine('wifi_key', {'id': i})[1].get('error') for i in ('office', 'uplink', 'radio0', '', '../x')] == ['special'] + ['gone'] * 4)

    # ---- changes that are refused: nothing is written, nothing reloads
    forget()
    before, rev = conf(), w['rev']
    net = {'op': 'net', 'id': 'default_radio0'}
    add = {'op': 'add', 'radio': 'radio0', 'ssid': 'New', 'security': 'wpa2', 'key': 'long enough', 'lan': 'lan'}
    for name, ops, err in (
            ('no operations', [], 'bad'), ('not a list', 'x', None), ('an unknown one', [{'op': 'format'}], 'bad'), ('a name of 33 bytes', [dict(net, ssid='ü' * 17)], 'ssid'),
            ('a name with a line break', [dict(net, ssid="x'\n\toption key 'y")], 'ssid'), ('an empty name', [dict(net, ssid='')], 'ssid'),
            ('a short password', [dict(net, key='1234567')], 'key'), ('a password with a line break', [dict(net, key='12345678\n9')], 'key'),
            ('a password hostapd would refuse', [dict(net, key='passwörter')], 'key'), ('an unknown security', [dict(net, security='wep')], 'security'),
            ('a new network without a password', [{k: v for k, v in add.items() if k != 'key'}], 'key'), ('without a network to be on', [{k: v for k, v in add.items() if k != 'lan'}], 'bad'),
            ('one on wan', [dict(add, lan='wan')], 'lan'), ('on a radio that is not there', [dict(add, radio='radio9')], 'gone'),
            ('WPA2 on 6 GHz', [dict(add, radio='radio2')], '6ghz'), ('the password of a RADIUS network', [{'op': 'net', 'id': 'office', 'key': '12345678'}], 'special'),
            ('a client link', [{'op': 'net', 'id': 'uplink', 'on': False}], 'gone'), ('deleting a radio', [{'op': 'del', 'id': 'radio0'}], 'gone'),
            ('deleting the uplink', [{'op': 'del', 'id': 'uplink'}], 'gone'), ('a channel in words', [{'op': 'radio', 'id': 'radio0', 'channel': '6; reboot'}], 'channel'),
            ('a made-up width', [{'op': 'radio', 'id': 'radio0', 'width': 'HT20\n'}], 'width'), ('too much power', [{'op': 'radio', 'id': 'radio0', 'power': 99}], 'power'),
            ('a country in small letters', [{'op': 'radio', 'id': 'radio0', 'country': 'au'}], 'country'), ('on: "yes"', [dict(net, on='yes')], 'bad'),
            ('a good one before a bad one', [dict(net, ssid='Good'), dict(net, key='x')], 'key')):
        d = change(ops, rev) or {}
        check('refused: ' + name, (d.get('error') == err if err else not d.get('ok')) and conf() == before, d)
    check('refused: from settings that changed meanwhile', change([dict(net, ssid='Old')], '0' * 16).get('error') == 'changed' and conf() == before)
    time.sleep(1.3)
    check('and nothing was reloaded', calls() == [] and not os.path.exists('/tmp/unisense-undo/undone'), calls())

    # ---- a change that is kept
    odd = "Mo's $(reboot) `x` \"é\""
    t = time.time()
    d = change([dict(net, ssid=odd, key="it's $HOME ;&| \"8\"", hidden=True), {'op': 'radio', 'id': 'radio1', 'channel': 149, 'power': 'auto'}])
    check('a change is taken and answered before the Wi-Fi restarts (%.1f s)' % (time.time() - t), d.get('ok') is True and len(d['token']) == 16 and calls() == [], d)
    token = d['token']
    check('until it is confirmed: how long is left, and no second change', 80 <= mine('wifi')[1]['pending']['left'] <= 90 and change([dict(net, ssid='B')]).get('error') == 'busy' and
          mine('reboot')[1].get('error') == 'busy')
    check('it reloads once', wait(lambda: calls() == ['wifi reload']) and not time.sleep(0.5) and calls() == ['wifi reload'], calls())
    n = {x['id']: x for x in mine('wifi')[1]['nets']}
    check('odd characters arrive as they are', n['default_radio0']['ssid'] == odd and n['default_radio0']['hidden'] is True and
          mine('wifi_key', {'id': 'default_radio0'})[1]['key'] == "it's $HOME ;&| \"8\"", n['default_radio0'])
    st = {x['dev']: x for x in mine('status')[1]['radios']}
    check('hostapd has them', st['phy0-ap0']['ssid'] == odd and st['phy1-ap0']['channel'] == 149, st)
    c = conf()
    check('what was not asked for is untouched', "ieee80211r '1'" in c and "'psk2+ccmp'" in c and "auth_secret '%s'" % PSK in c and "cell_density '0'" in c and
          "encryption 'sae-mixed'" in c and 'txpower' not in c, c)
    check('the copy from before is for root only', [oct(os.stat('/tmp/unisense-undo/' + f).st_mode & 0o777) for f in sorted(os.listdir('/tmp/unisense-undo')) if f != 'until'] == ['0o600'] and
          oct(os.stat('/tmp/unisense-undo').st_mode & 0o777) == '0o700')
    check('as long as asked for, within limits', d['undo'] == 90)
    check('a wrong token keeps nothing', mine('wifi_keep', {'token': 'f' * 16})[1].get('error') == 'undone' and mine('wifi_keep', {'token': '../../x'})[1].get('error') == 'bad')
    check('kept', mine('wifi_keep', {'token': token})[1].get('ok') is True and mine('wifi')[1]['pending'] is None and [f for f in os.listdir('/tmp/unisense-undo') if f.startswith('wireless')] == [])
    check('and nothing is left for the next start', not os.path.exists(BOOT) and not os.path.exists(BOOT_COPY))
    aged(token, 90)
    time.sleep(1.5)
    check('after that the timer changes nothing', conf() == c and calls() == ['wifi reload'], calls())

    # ---- a change that nobody confirms
    good = conf()
    for name, meanwhile in (('nobody says so', lambda: None),
                            ('rpcd is restarted meanwhile', lambda: (sh('/bin/kill', '-HUP', open(T + '/rpcd.pid').read()), wait(lambda: 'unisense.ap' in sh('ubus', 'list').stdout))),
                            ('it is disconnected here meanwhile', lambda: (local('unpair'), shutil.rmtree('/tmp/unisense', ignore_errors=True)))):
        forget()
        d = change([{'op': 'radio', 'id': 'radio0', 'channel': 11}, dict(net, ssid='Broken')])
        up = wait(lambda: calls() == ['wifi reload'])
        changed = "ssid 'Broken'" in conf()
        meanwhile()
        aged(d['token'], 90)
        back = wait(lambda: calls().count('wifi reload') == 2)
        check('undone by itself when ' + name, d.get('ok') and up and changed and back and conf() == good and oct(os.stat(T + '/config/wireless').st_mode & 0o777) == '0o600', (d, calls()))
        if name.startswith('nobody'):
            w = mine('wifi')[1]
            check('and it says so afterwards', w['undone'] == d['token'] and w['pending'] is None and mine('wifi_keep', {'token': d['token']})[1].get('error') == 'undone', w)
        if name.startswith('rpcd'):
            sid = sign_in(decode(local('pair', {'manage': True})['code'])['k'])
    sid = sign_in(decode(local('pair', {'manage': True})['code'])['k'])
    # ---- switched off before anybody confirmed it: what was in memory is gone, the timer too
    check('undone: nothing is left for the next start either', not os.path.exists(BOOT) and not os.path.exists(BOOT_COPY))
    forget()
    d = change([dict(net, ssid='Dark')])
    up = wait(lambda: calls() == ['wifi reload'])
    check('the way back on the flash is for root only, and has no password in the script', oct(os.stat(BOOT_COPY).st_mode & 0o777) == '0o600' and PSK not in open(BOOT).read())
    flash = {f: open(f).read() for f in (T + '/config/wireless', BOOT, BOOT_COPY)}
    mine('wifi_undo', {'token': d['token']})
    wait(lambda: calls().count('wifi reload') == 2)
    for f, x in flash.items():                           # the flash as it was when the power went
        with open(f, 'w') as h:
            h.write(x)
    shutil.rmtree('/tmp/unisense-undo', ignore_errors=True)
    # what /etc/init.d/boot does with /etc/uci-defaults, which has nothing else in it here
    x = subprocess.run(['busybox', 'sh', '-c', 'cd /etc/uci-defaults && for f in $(ls); do ( . "./$f" ) && a="$a $f"; done; rm -f $a'], capture_output=True, text=True)
    check('switched off meanwhile: the next start puts the settings back', up and "ssid 'Dark'" in flash[T + '/config/wireless'] and conf() == good and
          not os.path.exists(BOOT) and not os.path.exists(BOOT_COPY), (x.stderr, conf()[:300]))
    # ---- a network that still allows WPA: told apart, may be changed to something better, never made
    with open(T + '/config/wireless', 'a') as h:
        h.write("".join("\nconfig wifi-iface '%s'\n\toption device 'radio0'\n\toption network 'lan'\n\toption mode 'ap'\n\toption ssid '%s'\n\toption encryption '%s'\n\toption key '%s'\n\toption disabled '1'\n" % x for x in (
            ('attic', 'Attic', 'psk-mixed+tkip+ccmp', PSK), ('cellar', 'Cellar', 'psk', PSK), ('shed', 'Shed', 'wpa-mixed', PSK))))
    HEX = 'ab' * 32
    with open(T + '/config/wireless', 'a') as h:
        h.write("\nconfig wifi-iface 'loft'\n\toption device 'radio0'\n\toption network 'lan'\n\toption mode 'ap'\n\toption ssid 'Loft'\n\toption encryption 'psk-mixed'\n\toption key '%s'\n\toption disabled '1'\n" % HEX)
    loft = {'op': 'net', 'id': 'loft'}
    check('a key of 64 digits is no password for WPA3: nobody could connect with it', [change([dict(loft, **x)]).get('error') for x in ({'security': 'mixed'}, {'security': 'wpa3'}, {'security': 'mixed', 'key': HEX}, {'security': 'wpa3', 'key': HEX.upper()})] == ['key'] * 4)
    n = {x['id']: x for x in mine('wifi')[1]['nets']}
    check('WPA, alone or with WPA2, is told; RADIUS and the others are not that', [(n[i]['old'], n[i]['simple'], n[i]['security']) for i in ('attic', 'cellar', 'shed', 'default_radio0')] ==
          [(True, False, 'other')] * 2 + [(False, False, 'other'), (False, True, 'mixed')], n)
    check('it can not be asked for', [change([dict(op, security=x)]).get('error') for op in ({'op': 'net', 'id': 'attic'}, net, add) for x in ('old', 'other', 'psk-mixed')] == ['security'] * 9)
    forget()
    d = change([{'op': 'net', 'id': 'attic', 'security': 'mixed'}, {'op': 'net', 'id': 'cellar', 'security': 'wpa2', 'key': 'another password'}, dict(loft, security='wpa2')])
    mine('wifi_keep', {'token': d.get('token', '')})
    n = {x['id']: x for x in mine('wifi')[1]['nets']}
    check('changed to WPA2 and WPA3, with the password it had', d.get('ok') and n['attic']['security'] == 'mixed' and n['attic']['simple'] and not n['attic']['old'] and mine('wifi_key', {'id': 'attic'})[1].get('key') == PSK and
          mine('wifi_key', {'id': 'cellar'})[1].get('key') == 'another password' and mine('wifi_key', {'id': 'loft'})[1].get('key') == HEX and "'psk'" not in conf() and 'tkip' not in conf(), (d, n['attic']))
    wait(lambda: calls() == ['wifi reload'])
    with open(T + '/config/wireless', 'w') as h:
        h.write(good)
    forget()

    d = mine('wifi_set', {'rev': mine('wifi')[1]['rev'], 'ops': [dict(net, ssid='Undo me')], 'secs': 10 ** 9})[1]
    check('a radar channel gets longer, but never more than 15 minutes', d['undo'] == 900 and 890 <= mine('wifi')[1]['pending']['left'] <= 900 and
          subprocess.run(['pgrep', '-f', '^sleep 900$'], capture_output=True).returncode == 0, d)
    mine('wifi_undo', {'token': d['token']})
    wait(lambda: mine('wifi')[1]['undone'] == d['token'])
    time.sleep(1.5)
    forget()
    d = change([dict(net, ssid='Undo me')])
    wait(lambda: calls() == ['wifi reload'])
    check('undone on request, at once', mine('wifi_undo', {'token': d['token']})[1].get('ok') and wait(lambda: calls().count('wifi reload') == 2) and conf() == good, calls())

    # ---- adding, switching, deleting
    forget()
    d = change([dict(add, ssid='Guests', isolate=True, lan='guest', security='wpa3'), dict(add, radio='radio2', ssid='Fast', security='wpa3')])
    check('two new networks', d.get('ok') is True and wait(lambda: calls()) and mine('wifi_keep', {'token': d['token']})[1].get('ok'), d)
    w = mine('wifi')[1]
    n = {x['ssid']: x for x in w['nets']}
    check('as asked, and the radio that was off is on', n['Guests']['isolate'] is True and n['Guests']['lan'] == 'guest' and n['Guests']['security'] == 'wpa3' and
          n['Guests']['id'] == 'unisense1' and n['Fast']['id'] == 'unisense2' and {x['id']: x['on'] for x in w['radios']}['radio2'] is True, w)
    d = change([{'op': 'net', 'id': 'unisense1', 'security': 'open'}])
    check('open: the password goes with it', d.get('ok') and mine('wifi_key', {'id': 'unisense1'})[1] == {'v': 1, 'key': ''} and mine('wifi_keep', {'token': d['token']})[1].get('ok'), d)
    check('back to WPA2 needs one', change([{'op': 'net', 'id': 'unisense1', 'security': 'wpa2'}]).get('error') == 'key')
    d = change([{'op': 'del', 'id': 'unisense1'}, {'op': 'del', 'id': 'unisense2'}, {'op': 'net', 'id': 'default_radio0', 'on': False}])
    check('deleted, and one switched off', mine('wifi_keep', {'token': d['token']})[1].get('ok') and {x['id']: x['on'] for x in mine('wifi')[1]['nets']}['default_radio0'] is False and
          'unisense1' not in conf(), d)
    many = [dict(add, ssid='N%d' % i) for i in range(8)]
    d = change(many)
    check('at most eight networks on a radio', d.get('error') == 'full' and d.get('at') == 7 and 'N1' not in conf(), d)
    d = change(many[:7])
    check('eight are fine', d.get('ok') is True and mine('wifi_undo', {'token': d['token']})[1].get('ok') and wait(lambda: 'N1' not in conf()), d)
    wait(lambda: mine('wifi')[1]['undone'] == d['token'])

    # ---- devices
    time.sleep(1.5)                                      # the last reloads are due a second after their answers
    STATE['bss']['phy0-ap0']['clients'] = {'aa:bb:cc:00:00:01': sta(-61, 1000, 2000), 'aa:bb:cc:00:00:09': sta(-61, 1, 2)}
    STATE['bss']['phy1-ap0']['clients'] = {'AA:BB:CC:00:00:03': sta(-48, 5, 7)}
    write_state()
    wait(lambda: all('hostapd.phy%d-ap0' % i in sh('ubus', 'list').stdout for i in range(3)))
    time.sleep(0.3)
    forget()
    on = lambda: sorted(x[0][-2:] for x in mine('status')[1]['stations'])
    check('(three devices are connected)', on() == ['01', '03', '09'], on())
    d = mine('block', {'macs': BAD + ['02:AA:00:00:00:01'], 'secs': 300})[1]
    check('"everyone", groups, nonsense and this router itself are never blocked', d.get('ok') and d['blocked'] == 0 and calls() == [] and on() == ['01', '03', '09'], (d, calls()))
    check('nor disconnected', all((mine('kick', {'mac': m})[1] or {}).get('ok') is not True for m in BAD) and calls() == [], calls())
    d = mine('block', {'macs': ['AA-BB-CC-00-00-01', 'aa:bb:cc:00:00:03'], 'secs': 300})[1]
    check('blocked: off the Wi-Fi, on all networks', d['ok'] and d['blocked'] == 2 and d['on'] == 3 and on() == ['09'] and
          'del_client phy2-ap0 aa:bb:cc:00:00:03 ban=300000 reason=5' in calls(), (d, calls()))
    bans = lambda n: sorted(local('list_bans', obj='hostapd.' + n)['clients'])
    check('and hostapd keeps them off', bans('phy0-ap0') == bans('phy2-ap0') == ['aa:bb:cc:00:00:01', 'aa:bb:cc:00:00:03'])
    sh('ubus', 'call', 'hostapd.phy0-ap0', 'del_client', '{"addr":"aa:bb:cc:00:00:77","reason":1,"deauth":true,"ban_time":600000}')      # usteer, or someone else
    forget()
    mine('block', {'macs': ['aa:bb:cc:00:00:01'], 'secs': 10 ** 7})
    check('allowed again: only what was blocked here', bans('phy0-ap0') == ['aa:bb:cc:00:00:01', 'aa:bb:cc:00:00:77'], bans('phy0-ap0'))
    check('never longer than hostapd can count', any('01 ban=1800000 ' in x for x in calls()), calls())
    sh('/bin/kill', '-HUP', open(T + '/rpcd.pid').read())
    wait(lambda: 'unisense.ap' in sh('ubus', 'list').stdout)
    time.sleep(0.5)
    sid = sign_in(decode(local('pair', {'manage': True})['code'])['k'])
    mine('block', {'macs': [], 'secs': 300})
    check('also after rpcd was restarted', bans('phy0-ap0') == ['aa:bb:cc:00:00:77'] and bans('phy1-ap0') == [], bans('phy0-ap0'))
    forget()
    mine('block', {'macs': [], 'secs': 300})
    check('nothing blocked: nothing is sent', calls() == [], calls())
    check('disconnected once, free to come back', mine('kick', {'mac': 'aa:bb:cc:00:00:09'})[1].get('ok') and calls() == ['del_client phy0-ap0 aa:bb:cc:00:00:09 ban=- reason=5'], calls())
    check('one that is not here', mine('kick', {'mac': 'aa:bb:cc:00:00:09'})[1].get('error') == 'gone')
    # ---- helping devices to find the nearest of several access points
    forget()
    around = lambda n: local('test_around', obj='hostapd.' + n)
    check('until it is asked for, nothing is switched on', not any(around('phy%d-ap0' % i)['on'] for i in range(3)))
    own = {x[0]: x[1:] for x in mine('roam', {'what': 'own'})[1]['own']}
    check('what others have to know of this one', sorted(own) == ['phy0-ap0', 'phy1-ap0', 'phy2-ap0'] and own['phy1-ap0'][2].startswith(own['phy1-ap0'][0].replace(':', '')) and
          own['phy0-ap0'][3] is False and own['phy1-ap0'][3] is True, own)
    far = lambda n: ['02:77:00:00:00:%02x' % n, '0277000000%02x' % n + '8f000000510b07']
    d = mine('roam', {'what': 'set', 'lists': {'phy0-ap0': [far(1), far(2)], 'phy1-ap0': [far(3)], 'phy9-ap0': [far(1)]}})[1]
    a = around('phy0-ap0')
    check('the neighbours arrive, under the name of the network itself', d == {'v': 1, 'ok': True, 'n': 2, 'trans': 1} and [x[0] for x in a['list']] == ['02:77:00:00:00:01', '02:77:00:00:00:02'] and
          all(x[1] == own['phy0-ap0'][1] for x in a['list']) and around('phy1-ap0')['trans'] is True and around('phy2-ap0')['list'] == [], (d, a))
    mine('roam', {'what': 'set', 'lists': {'phy0-ap0': [far(2), far(1)], 'phy1-ap0': [far(3)]}})
    check('the same again changes nothing', calls() == ['neighbours phy0-ap0 2', 'neighbours phy1-ap0 1'], calls())
    good = far(1)
    for name, lists in (('no list', 5), ('not one of lists', {'phy0-ap0': 'x'}), ('everyone', {'phy0-ap0': [['ff:ff:ff:ff:ff:ff', 'f' * 26]]}), ('a report about another', {'phy0-ap0': [[far(2)[0], good[1]]]}),
                        ('not in hexadecimal', {'phy0-ap0': [[good[0], good[1][:-1] + 'g']]}), ('a line more', {'phy0-ap0': [[good[0], good[1] + '\n']]}), ('too short', {'phy0-ap0': [[good[0], good[1][:20]]]}),
                        ('too long', {'phy0-ap0': [[good[0], good[1] * 12]]}), ('too many', {'phy0-ap0': [far(i) for i in range(33)]}), ('a good one before a bad one', {'phy0-ap0': [far(9)], 'phy1-ap0': [['x', 'y']]})):
        d = mine('roam', {'what': 'set', 'lists': lists})
        check('refused: ' + name, (d[1] or {}).get('ok') is not True and len(calls()) == 2, (d, calls()))
    check('…and another question', mine('roam', {'what': 'push'})[1].get('error') == 'bad')
    st = json.load(open(T + '/state.json'))
    with open(T + '/state.new', 'w') as f:
        json.dump(dict(st, steering='usteer'), f)
    os.replace(T + '/state.new', T + '/state.json')
    check('where usteer looks after it already: left to that', wait(lambda: mine('roam', {'what': 'own'})[1].get('error') == 'steered') and mine('roam', {'what': 'set', 'lists': {'phy0-ap0': []}})[1].get('error') == 'steered' and len(calls()) == 2)
    with open(T + '/state.new', 'w') as f:
        json.dump(st, f)
    os.replace(T + '/state.new', T + '/state.json')
    check('switched off: no neighbours any more', wait(lambda: mine('roam', {'what': 'own'})[1].get('ok')) and mine('roam', {'what': 'off'})[1].get('ok') and all(around('phy%d-ap0' % i)['list'] == [] for i in range(3)))
    check('no device was told to move, disconnected or lost by any of it', not [x for x in calls() if 'PUSHED' in x or 'del_client' in x] and on() == ['09'] or on() == [], (calls(), on()))
    forget()
    check('restart, after the answer', mine('reboot')[1].get('ok') and calls() == [] and wait(lambda: calls() == ['reboot']), calls())
    # ---- the router itself
    first = mine('status')[1]['sys']
    put('/proc/stat', 'cpu  1150 0 1100 8750 0 0 0 0 0 0\n')
    y = mine('status')[1]['sys']
    check('how busy its processor was since the last question', y['cpu'] == 25, (first, y))
    check('too short a time says nothing', mine('status')[1]['sys']['cpu'] is None)
    check('its hottest sensor, and room on its flash', y['temp'] == 61 and len(y['flash']) == 2 and y['flash'][0] >= y['flash'][1] > 0, y)
    check('its sockets, not the link inside to its switch', y['ports'] == [['eth1', True, 0], ['lan2', True, 1000], ['lan3', False, 0], ['lan4', True, 100]], y['ports'])
    check('its lights are on', y['lights'] is True)
    forget()
    check('lights off', mine('tool', {'what': 'dark'})[1].get('ok') and wait(lambda: calls() == ['led turnoff']) and mine('status')[1]['sys']['lights'] is False, calls())
    check('OpenWrt keeps that, in its own setting', "option leds_off '1'" in open(T + '/config/system').read() and "option hostname 'loft'" in open(T + '/config/system').read())
    check('and on', mine('tool', {'what': 'lights'})[1].get('ok') and wait(lambda: calls() == ['led turnoff', 'led turnon']) and mine('status')[1]['sys']['lights'] is True
          and 'leds_off' not in open(T + '/config/system').read(), calls())
    forget()
    check('find it: blinks at once', mine('tool', {'what': 'find'})[1].get('ok') and wait(lambda: calls() == ['led blink']), calls())
    check('and stops by itself', wait(lambda: calls() == ['led blink', 'led turnon'], 25), calls())
    lines = mine('tool', {'what': 'log'})[1]['lines']
    check('the last lines of its log, as they are', len(lines) == 300 and lines[-1].endswith('line 305 <b> & "quoted"'), (len(lines), lines[-1:]))
    check('nothing else', [mine('tool', {'what': w})[1].get('error') for w in ('', 'reboot', 'log; reboot')] == ['bad'] * 3)
    forget()
    check('restarts only its Wi-Fi', mine('tool', {'what': 'wifi'})[1].get('ok') and wait(lambda: [c for c in calls() if c.startswith('wifi')] == ['wifi down', 'wifi up'], 8), calls())

    check('iwinfo answers', len(rpc(sid, 'iwinfo', 'freqlist', {'device': 'radio0'})[1]['results']) == 13)

    # ---- what is plugged in behind it: a real bridge with real ports
    check('no way to tell the uplink: nothing is said', mine('status')[1]['wired'] is None)
    for c in ('link add lan1 type veth peer name far1', 'link add lan2 type veth peer name far2', 'link set lan1 master br-lan', 'link set lan2 master br-lan',
              'link set lan1 up', 'link set lan2 up', 'link set far1 up', 'link set far2 up', 'neigh replace 192.168.1.1 lladdr 02:0f:0f:00:00:01 dev br-lan'):
        subprocess.check_call(['ip', *c.split()])
    for m, port in (('02:0f:0f:00:00:01', 'lan1'), ('02:0f:0f:00:00:02', 'lan1'), ('02:0f:0f:00:00:0a', 'lan2'), ('02:0f:0f:00:00:0b', 'lan2')):
        subprocess.check_call(['bridge', 'fdb', 'replace', m, 'dev', port, 'master', 'dynamic'])
    w = [x for x in mine('status')[1]['wired'] or [] if x[0].startswith('02:0f')]        # (the far ends talk too)
    check('wired: what is on the other ports, not the way to the firewall', sorted(set(map(tuple, w))) == [('02:0f:0f:00:00:0a', 'lan2'), ('02:0f:0f:00:00:0b', 'lan2')], w)
    # a bridge with VLANs has a device once for each of them (struct __fdb_entry; not every test machine's kernel can)
    no = {x: int(open('/sys/class/net/br-lan/brif/%s/port_no' % x).read(), 16) for x in ('lan1', 'lan2')}
    with open(T + '/fdb', 'wb') as f:
        for m, port in (('01', 'lan1'), ('01', 'lan1'), ('0a', 'lan2'), ('0a', 'lan2'), ('0b', 'lan2'), ('0c', 'lan2'), ('0c', 'lan1'), ('0c', 'lan2')):
            f.write(bytes.fromhex('020f0f0000' + m) + bytes([no[port], 0]) + (500).to_bytes(4, 'little') + bytes(4))
        f.write(bytes.fromhex('02aa00000001') + bytes([no['lan2'], 1]) + bytes(8))
    fdb = os.path.realpath('/sys/class/net/br-lan/brforward')
    subprocess.check_call(['mount', '--bind', T + '/fdb', fdb])
    w = mine('status')[1]['wired']
    subprocess.check_call(['umount', fdb])
    check('with VLANs: once each, and not one that is also on the way to the firewall', w == [['02:0f:0f:00:00:0a', 'lan2'], ['02:0f:0f:00:00:0b', 'lan2']], w)
    for x in ('lan1', 'lan2'):
        subprocess.check_call(['ip', 'link', 'del', x])

    # ---- a copy of the settings
    os.makedirs(T + '/keep/dropbear', exist_ok=True)
    secret = 'root:' + os.urandom(6).hex()
    bad = ['/etc/shadow', '/etc/config/rpcd', '/etc/dropbear/dropbear_ed25519_host_key', '/etc/uhttpd.key', '/etc/uhttpd.crt', '/etc/unisense-undo.wireless', T + '/keep/vpn.key']
    with open(T + '/keep/vpn.key', 'w') as f:
        f.write(secret)
    for f_ in ('server.pem', 'phone.ovpn'):             # a private key under another name
        bad.append(T + '/keep/' + f_)
        with open(T + '/keep/' + f_, 'w') as f:
            f.write('something first\n-----BEGIN %sPRIVATE KEY-----\n%s\n' % ('EC ' if 'pem' in f_ else '', secret))
    os.makedirs(T + '/keep/.ssh')
    bad.append(T + '/keep/.ssh/id_dropbear')
    with open(T + '/keep/.ssh/id_dropbear', 'w') as f:
        f.write(secret)
    with open(T + '/keep/ca.pem', 'w') as f:
        f.write('-----BEGIN CERTIFICATE-----\nx\n')
    with open(T + '/keep/notes with a space', 'w') as f:
        f.write('hello')
    with open(T + '/more', 'w') as f:
        f.write('\n'.join(bad) + '\n/etc/hostname\n/etc/uci-defaults/01-unisense-apart\n')
    put_back = '/etc/uci-defaults/01-unisense-apart'     # a router that gets this copy may not have UniWRT
    with open(put_back, 'w') as f:
        f.write('false\n')
    rc, d = mine('backup')
    import io
    import tarfile
    tar = tarfile.open(fileobj=io.BytesIO(base64.b64decode(d.get('data', '')))) if d.get('ok') else None
    names = sorted('/' + n.lstrip('/') for n in tar.getnames()) if tar else []
    check('a copy of the settings: as they are, and OpenWrt can put it back', d.get('ok') is True and '/etc/config/wireless' in names and '/etc/config/network' in names and T + '/keep/notes with a space' in names and T + '/keep/ca.pem' in names and
          tar.extractfile([m for m in tar.getmembers() if m.name.endswith('etc/config/wireless')][0]).read().decode() == conf(), (rc, d.get('error'), names))
    check('…with what keeps a smart-home or guest Wi-Fi off the air on a router without UniWRT', put_back in names, names)
    os.unlink(put_back)
    check('no sign-in of this router and no private key in it', not [n for n in names if n in bad], names)
    check('nothing of it stays behind', not os.path.exists('/tmp/unisense/backup'))
    with open(T + '/keep/big', 'wb') as f:
        f.write(os.urandom(900000))
    check('one that is too big is not cut off', mine('backup')[1].get('error') == 'too-big')
    shutil.rmtree(T + '/keep')
    os.unlink(T + '/more')

    # ---- new versions
    os.makedirs(T + '/otaroot/tmp', exist_ok=True)
    os.makedirs(T + '/otaroot/usr/share/ucode/luci/template/themes/uniwrt')
    with open(T + '/otaroot/usr/share/ucode/luci/template/themes/uniwrt/version', 'w') as f:
        f.write('2.6.0\n')
    forget()
    rc, d = mine('update', {'what': 'status'})
    check('updates: what UniWRT\'s own updater knows', d.get('ok') is True and d['state']['version'] == '2.6.0' and d['state']['update'] is False and 'fw' in d['state'], d)
    d = mine('update', {'what': 'start'})[1]
    check('…and it starts that one, with fixed words only', d.get('ok') is True and calls() == ['ota status', 'ota start'] and mine('update', {'what': 'start; reboot'})[1].get('error') == 'bad' and mine('update')[1].get('error') == 'bad', (d, calls()))

    # ---- the report
    put('/proc/uptime', '172800.00 1.00\n')
    put('/proc/loadavg', '0.10 0.10 0.10 1/99 1234\n')
    put('/proc/meminfo', 'MemTotal:  240000 kB\nMemAvailable:  120000 kB\n')
    put('/proc/cpuinfo', 'processor\t: 0\nprocessor\t: 1\n')
    STATE['wireless'] = {'radio0': {'up': True, 'config': {'key': PSK}, 'interfaces': [{'config': {'ssid': 'Home', 'key': PSK}}]}, 'radio1': {'up': True}, 'radio2': {'disabled': True}}
    STATE['bss']['phy0-ap0']['clients'] = {'aa:bb:cc:00:00:01': sta(-61, 1, 2)}
    write_state()
    os.unlink('/tmp/unisense-undo/undone')
    change([dict(net, key='short')])
    wait(lambda: write_state() or 'signal -61 to -61' in diag(), 5)
    x = diag()
    check('report: nothing stands out on a router that is fine', x.startswith('[look at this first]\nnothing stands out\n') and 'failed' not in x, x)
    check('report: radios, networks, ports, UniSense', all(y in x for y in ('radio0: band 2g, channel 6, HE20, country AU, power auto: up', 'radio2: band 6g', 'switched off', 'phy0-ap0: ENABLED', '1 device, signal -61 to -61 dBm, 0 weak',
          'lan4: up, 100', 'connected: yes, may manage', 'guest network: none', 'wifi_set: ')), x)
    check('report: a refused change is in it', 'wifi_set refused: ' in x, x)
    STATE['wireless']['radio1'] = {'up': False, 'retry_setup_failed': True}
    STATE['bss']['phy0-ap0']['clients'] = {'aa:bb:cc:00:00:0%d' % i: sta(-80, 1, 2) for i in range(1, 5)}
    STATE['bss']['phy0-ap0']['status']['airtime']['utilization'] = 230
    write_state()
    put('/sys/class/net/lan2/duplex', 'half\n')
    put('/sys/class/net/lan2/carrier_changes', '400\n')
    put('/sys/class/net/lan2/statistics/rx_errors', '5000\n')
    put('/proc/meminfo', 'MemTotal:  240000 kB\nMemAvailable:  12000 kB\n')
    put('/proc/loadavg', '9.10 9.10 9.10 1/99 1234\n')
    wait(lambda: write_state() or 'weak signal' in diag(), 5)       # an earlier "wifi up" may still write the state
    y = diag()
    top = y.split('\n\n')[0]
    check('report: what is wrong comes first', all(z in top for z in ('radio1 is switched on but does not run: OpenWrt gave up', '4 devices are on phy0-ap0 with a weak signal', 'phy0-ap0 is 90% busy', 'half duplex', 'lost and found its link 400 times',
          'lan2 has 5000 errors', 'Only 5% of the memory', 'overloaded')), top)
    check('report: no names, addresses or passwords', not any(z in x + y for z in (PSK, 'Home', 'Office', 'Upstairs', 'aa:bb:cc', '192.168.')) , x + y)
    for f in ('duplex', 'carrier_changes', 'statistics/rx_errors'):
        os.unlink(T + '/sys/class/net/lan2/' + f)
    STATE['wireless']['radio1'] = {'up': True}
    STATE['bss'].update({k: json.loads(json.dumps(v)) for k, v in START.items()})
    write_state()
    check('no account may ask for it', mine('diag')[0] != 0)
    x = re.search(r'\[unisense requests\]  since (\d+) min', diag())
    check('how long it has counted is not from the time of day, which jumps when a router gets it', x and int(x.group(1)) < 30, x)

    # ---- without HTTPS
    sh('uci', 'delete', 'uhttpd.main.listen_https')
    sh('uci', 'commit', 'uhttpd')
    local('manage', {'on': False})
    check('no HTTPS, no managing', local('manage', {'on': True}).get('error') == 'no-tls' and local('pair', {'manage': True}).get('error') == 'no-tls' and local('info')['manage'] is False)
    sh('uci', 'add_list', 'uhttpd.main.listen_https=0.0.0.0:%d' % HTTPS)
    sh('uci', 'commit', 'uhttpd')
    local('unpair')
    check('disconnected: not allowed to manage either', local('manage', {'on': True}).get('error') == 'not-paired')
    asked = [x for x in REPLIES if PSK in x]
    check('a password was only ever in the answer to "wifi_key"', len(asked) == 2 and all(json.loads(x)['result'][1].get('key') == PSK for x in asked), asked)      # asked for twice above
    with open(T + '/config/wireless', 'w') as f:
        f.write(WIRELESS)
    STATE['bss'].update(START)
    write_state()
    REPLIES.clear()


def diag():
    """the router's own checks for a Dev Logs report"""
    x = subprocess.run([PREFIX + '/bin/ucode', '-L', PREFIX + '/lib/ucode', os.path.join(PKG, '../uniwrt/diag.uc')], env=ENV, capture_output=True, text=True)
    return x.stdout + x.stderr


def inside(ns, *cmd, secs=10):
    try:
        return subprocess.run(['nsenter', '--net=/proc/%d/ns/net' % NS[ns].pid, *cmd], capture_output=True, text=True, timeout=secs)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 99, '', 'timeout')


NS = {}


def host(ns, dev, addr=None, bridge=None, mac=None):
    """another machine, plugged in here with the cable (or the radio) dev"""
    if ns not in NS:
        NS[ns] = subprocess.Popen(['unshare', '-n', 'sleep', '600'])
        procs.append(NS[ns])
        me = os.readlink('/proc/self/ns/net')
        wait(lambda: os.readlink('/proc/%d/ns/net' % NS[ns].pid) != me)
        inside(ns, 'ip', 'link', 'set', 'lo', 'up')
    subprocess.check_call(['ip', 'link', 'add', dev, 'type', 'veth', 'peer', 'name', 'eth0', 'netns', str(NS[ns].pid)])
    if mac:
        inside(ns, 'ip', 'link', 'set', 'eth0', 'address', mac)
    if bridge:
        subprocess.check_call(['ip', 'link', 'set', dev, 'master', bridge])
    subprocess.check_call(['ip', 'link', 'set', dev, 'up'])
    if addr:
        inside(ns, 'ip', 'addr', 'add', addr, 'dev', 'eth0')
    inside(ns, 'ip', 'link', 'set', 'eth0', 'up')


SERVE = '''
import http.server, sys, threading, time
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = (b"%s from " + self.client_address[0].encode()) if self.path != "/big" else b"x" * 3000000
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
class S(http.server.ThreadingHTTPServer):
    address_family = 10 if ":" in sys.argv[1] else 2
S((sys.argv[1], int(sys.argv[2])), H).serve_forever()
'''


def guests():
    """the guest network with real packets: this machine is the access point, the others are network
    namespaces. nftables, dnsmasq, rc.common, procd.sh and fw4 are the real ones"""
    mine = lambda method, args=None: rpc(sid, 'unisense.ap', method, args)[1]
    ap = lambda *c: subprocess.run(c, env=ENV, capture_output=True, text=True)
    shell = os.path.realpath('/bin/sh')
    subprocess.check_call(['mount', '--bind', '/usr/bin/busybox', shell])       # ash, as on a router
    # 192.168.1.1 is the firewall, with the Internet (203.0.113.9) behind it; 192.168.1.50 is somebody's computer
    subprocess.call(['ip', 'neigh', 'flush', 'nud', 'all', 'dev', 'br-lan'])     # an earlier test's made-up firewall
    host('fw', 'lan1', '192.168.1.1/24', 'br-lan')
    host('pc', 'lan2', '192.168.1.50/24', 'br-lan')
    inside('fw', 'ip', 'addr', 'add', '203.0.113.9/32', 'dev', 'lo')
    inside('pc', 'ip', 'route', 'add', 'default', 'via', '192.168.1.1')
    subprocess.check_call(['ip', 'route', 'add', 'default', 'via', '192.168.1.1'])
    for ns, addr, port, who in (('fw', '203.0.113.9', 80, 'internet'), ('fw', '192.168.1.1', 80, 'firewall'), ('pc', '192.168.1.50', 80, 'computer')):
        procs.append(subprocess.Popen(['nsenter', '--net=/proc/%d/ns/net' % NS[ns].pid, sys.executable, '-c', SERVE % who, addr, str(port)]))
    dns = ['dnsmasq', '--keep-in-foreground', '--conf-file=/dev/null', '--no-resolv', '--no-hosts', '--user=root', '--log-queries', '--log-facility=' + T + '/dns.log', '--pid-file=']
    procs.append(subprocess.Popen(['nsenter', '--net=/proc/%d/ns/net' % NS['fw'].pid, *dns, '--address=/shop.example/203.0.113.9', '--address=/nas.example/192.168.1.50']))
    v6 = os.path.exists('/proc/net/if_inet6')
    # this router's own web server, on all of its addresses
    web_here = subprocess.Popen([sys.executable, '-c', SERVE % 'router', '::' if v6 else '0.0.0.0', '8081'])
    procs.append(web_here)
    get = lambda ns, url, secs=3: (lambda r: r.stdout if r.returncode == 0 else '')(inside(ns, 'curl', '-gsS', '-m', str(secs), url, secs=secs + 3))
    check('lab: the computer reaches the Internet, the firewall and this router', wait(lambda: get('pc', 'http://203.0.113.9/') == 'internet from 192.168.1.50') and
          'firewall' in get('pc', 'http://192.168.1.1/') and 'router' in get('pc', 'http://192.168.1.2:8081/'))

    sid = sign_in(decode(local('pair', {'manage': True})['code'])['k'])
    d = mine('wifi')
    check('guest network possible here, none yet', d['features'].get('guest') is True and mine('status').get('guest') is None and 'usguest' not in d['lans'], d['features'])
    add = lambda radio: {'op': 'add', 'radio': radio, 'ssid': 'Guests', 'security': 'wpa2', 'key': PSK, 'guest': True}
    check('no guest Wi-Fi before its network stands', mine('wifi_set', {'rev': d['rev'], 'ops': [add('radio0')]}).get('error') == 'guest')
    bad = [(mine('guest', a) or {'error': 'bad'}).get('error') for a in ({'on': True, 'dns': '1.1.1.1; reboot'}, {'on': True, 'dns': '$(id)'}, {'on': True, 'rate': -1}, {'on': True, 'rate': 5000}, {'dns': ''}, {'on': 'yes'})]
    check('nonsense is refused', all(b == 'bad' for b in bad) or bad, bad)
    other = {f: open(T + '/config/' + f).read() for f in ('wireless', 'uhttpd', 'rpcd')}
    forget()
    check('make it', mine('guest', {'on': True, 'dns': '192.168.1.1', 'rate': 0}).get('ok') is True)
    ok = wait(lambda: (mine('status').get('guest') or {}).get('ok'), 15)
    g = mine('status')['guest']
    check('it stands: rules, network and addresses', ok and g['ip'] == '172.30.77.1' and g['error'] == '', (g, open(T + '/log').read()[-600:]))
    keep = '/usr/lib/upgrade/keep.d/unisense-guest' if os.path.islink('/lib') else '/lib/upgrade/keep.d/unisense-guest'
    check('a firmware upgrade keeps that it starts with the router', os.path.exists('/etc/rc.d/S19unisense-guest') and '/etc/rc.d/S19unisense-guest' in open(keep).read().split(),
          (os.listdir('/etc/rc.d') if os.path.isdir('/etc/rc.d') else 'no rc.d', os.path.exists(keep)))
    os.unlink('/etc/rc.d/S19unisense-guest')
    x = diag()
    check('report: a guest network that does not start with the router', 'its rules do not load when this router starts' in x and 'guest network: ok' in x, x)
    subprocess.run(['/etc/init.d/unisense-guest', 'enable'], env=ENV)
    check('report: and one that does', diag().startswith('[look at this first]\nnothing stands out') or 'when this router starts' not in diag(), diag())
    check('nothing but its own part of the settings was changed', all(open(T + '/config/' + f).read() == x for f, x in other.items()) and 'dhcp' not in os.listdir(T + '/config'))
    run = [c for c in calls() if c.startswith('service unisense-guest')]
    check('one address service, on its bridge only', run and all('--interface=br-usguest' in c and 'br-lan' not in c for c in run) and
          subprocess.run(['pgrep', '-x', '-a', 'dnsmasq'], capture_output=True, text=True).stdout.count(T + '/guest/pid') == 1, run)

    d = mine('wifi')
    r = mine('wifi_set', {'rev': d['rev'], 'ops': [add('radio0'), add('radio1')]})
    check('then its Wi-Fi, on both bands', r.get('ok') is True, r)
    text = conf()
    check('kept from each other, on one radio and between them', text.count("option network 'usguest'") == 2 and text.count("option isolate '1'") == 2 and text.count("option bridge_isolate '1'") == 2, text[-600:])
    mine('wifi_keep', {'token': r['token']})
    d = mine('wifi')
    nets = [n for n in d['nets'] if n['guest']]
    check('they are listed as guest networks', len(nets) == 2 and all(n['simple'] and n['isolate'] for n in nets), d['nets'])
    check('a guest network stays one', mine('wifi_set', {'rev': d['rev'], 'ops': [{'op': 'net', 'id': nets[0]['id'], 'lan': 'lan'}]}).get('error') == 'lan')

    # two guests, as hostapd and netifd would put them there (bridge_isolate)
    on_air = lambda: sorted(k for k, v in json.load(open(T + '/state.json'))['bss'].items() if v['status']['ssid'] == 'Guests')
    wait(lambda: len(on_air()) == 2)
    devs = on_air()
    for ns, dev, mac in (('g1', devs[0], '02:cc:00:00:00:11'), ('g2', devs[1], '02:cc:00:00:00:12')):
        host(ns, dev, None, 'br-usguest', mac)
        subprocess.check_call(['bridge', 'link', 'set', 'dev', dev, 'isolated', 'on'])
    script = T + '/dhcp'
    with open(script, 'w') as f:
        f.write('#!/bin/sh\n[ "$1" = bound ] || exit 0\nip addr add $ip/24 dev eth0; ip route add default via $router; echo "$ip $router $dns" >&2\n')
    os.chmod(script, 0o755)

    def lease(ns, name):
        return inside(ns, 'busybox', 'udhcpc', '-i', 'eth0', '-n', '-q', '-t', '5', '-T', '1', '-x', 'hostname:' + name, '-s', script, secs=20)
    a, b = lease('g1', 'Sams-phone'), lease('g2', 'tablet')
    ip = {}
    for ns, x in (('g1', a), ('g2', b)):
        m = [line for line in x.stderr.splitlines() if line.startswith('172.30.77.')]
        ip[ns] = m[0].split() if m else ['', '', '']
    check('a guest gets an address, this way out and this name server', ip['g1'][1:] == ['172.30.77.1', '172.30.77.1'] and ip['g2'][0] not in ('', ip['g1'][0]), (ip, a.stderr[-300:]))
    st = mine('status')
    check('and is listed with its name', [x for x in st['guest']['leases'] if x[0] == '02:cc:00:00:00:11' and x[2] == 'Sams-phone'] and len(st['guest']['leases']) == 2, st['guest'])
    check('status tells which networks are for guests', sorted(x['dev'] for x in st['radios'] if x['guest']) == devs, st['radios'])

    def private(note):
        check('a guest reaches the Internet, as this router' + note, get('g1', 'http://203.0.113.9/') == 'internet from 192.168.1.2' and get('g2', 'http://203.0.113.9/') == 'internet from 192.168.1.2',
              ap('nft', 'list', 'ruleset').stdout[-1500:])
        got = {u: get('g1', u, 2) for u in ('http://192.168.1.1/', 'http://192.168.1.50/', 'http://192.168.1.2:8081/', 'http://172.30.77.1:8081/', 'http://%s:22/' % '172.30.77.1')}
        check('…and nothing at home: not the firewall, a computer or this router' + note, not any(got.values()), got)
        inside('g1', 'ip', 'addr', 'add', '192.168.1.77/24', 'dev', 'eth0')
        got = [get('g1', 'http://192.168.1.50/', 2), get('g1', 'http://192.168.1.2:8081/', 2)]
        inside('g1', 'ip', 'addr', 'del', '192.168.1.77/24', 'dev', 'eth0')
        check('…also not with a made-up address of the home network' + note, not any(got), got)
        ping = lambda ns, to: inside(ns, 'busybox', 'ping', '-c', '2', '-W', '1', to, secs=6).returncode == 0
        check('…not another guest; this router does answer a ping' + note, ping('g1', '172.30.77.1') and not ping('g1', ip['g2'][0]))
        if v6:
            check('…and nothing over IPv6' + note, 'router' in inside('pc', 'curl', '-gsS', '-m', '3', 'http://[fe80::aa:ff:fe00:1%25eth0]:8081/').stdout and
                  not get('g1', 'http://[fe80::aa:ff:fe00:77%25eth0]:8081/', 2))
        check('…and nobody at home reaches a guest' + note, not ping('pc', ip['g1'][0]) and inside('pc', 'ip', 'route', 'add', '172.30.77.0/24', 'via', '192.168.1.2').returncode in (0, 2) and
              not ping('pc', ip['g1'][0]))

    ask = lambda ns, name, at: inside(ns, 'busybox', 'nslookup', name, at, secs=8).stdout
    check('names are answered by the firewall, so its filter counts', '203.0.113.9' in ask('g1', 'shop.example', '172.30.77.1') and 'shop.example' in open(T + '/dns.log').read())
    n = open(T + '/dns.log').read().count('query[A] shop.example')
    check('…whichever name server a guest asks', '203.0.113.9' in ask('g2', 'shop.example', '8.8.8.8') and '203.0.113.9' in ask('g2', 'shop.example', '192.168.1.1'), n)
    q = "import socket,struct; q=bytes.fromhex('beef01000001000000000000')+b'\\x04shop\\x07example\\0\\0\\1\\0\\1'; s=socket.create_connection(('9.9.9.9',53),4); s.sendall(struct.pack('>H',len(q))+q); print(s.recv(600)[-4:].hex())"
    r = inside('g1', sys.executable, '-c', q)
    check('…also over TCP', r.stdout.strip() == 'cb007109', r)
    private('')

    ap('nft', 'flush', 'ruleset')                         # "firewall stop" does this
    inside('pc', 'ip', 'route', 'replace', '172.30.77.0/24', 'via', '192.168.1.2')      # so that an answer would find its way
    got = [get('g1', u, 2) for u in ('http://192.168.1.1/', 'http://192.168.1.50/')]
    check('with every firewall rule gone a guest still does not get into the home network', not any(got), (got, ap('ip', 'rule').stdout))
    check('…and so does a report', 'guests may not be kept apart' in diag().split('\n\n')[0])
    check('…and status says that the rules are gone', mine('status')['guest']['error'] == 'rules')
    check('asking for it again puts them back', mine('guest', {'on': True, 'dns': '192.168.1.1', 'rate': 0}).get('ok') and wait(lambda: mine('status')['guest']['ok'] and get('g1', 'http://203.0.113.9/', 2), 12))

    print('  with this router\'s own firewall running')
    shutil.copy(PREFIX + '/root/etc/config/firewall', T + '/config/')
    # as if it had started before UniWRT was installed: without our part
    for c in ('input', 'forward'):
        shutil.move('/usr/share/nftables.d/chain-pre/%s/unisense-guest.nft' % c, T + '/%s.away' % c)
    x = ap('/etc/init.d/firewall', 'start')
    rules = ap('nft', 'list', 'chain', 'inet', 'fw4', 'forward').stdout
    check('fw4 runs, and lets no guest through by itself', 'handle_reject' in rules and 'br-usguest' not in rules and not get('g1', 'http://203.0.113.9/', 2), x.stderr[-500:])
    for c in ('input', 'forward'):
        shutil.copy(T + '/%s.away' % c, '/usr/share/nftables.d/chain-pre/%s/unisense-guest.nft' % c)
    ap('/etc/init.d/unisense-guest', 'restart')
    check('our service makes it read our part', wait(lambda: 'br-usguest' in ap('nft', 'list', 'chain', 'inet', 'fw4', 'forward').stdout), ap('nft', 'list', 'chain', 'inet', 'fw4', 'forward').stdout)
    check('the address service is back', wait(lambda: mine('status')['guest']['ok'], 10), mine('status')['guest'])
    inside('g1', 'ip', 'addr', 'flush', 'dev', 'eth0', 'scope', 'global')
    a = lease('g1', 'Sams-phone')
    check('a guest gets an address through it', '172.30.77.' in a.stderr, a.stderr[-300:])
    ip['g1'] = [line for line in a.stderr.splitlines() if line.startswith('172.30.77.')][0].split() if '172.30.77.' in a.stderr else ip['g1']
    private(', with fw4')
    ap('nft', 'delete', 'table', 'inet', 'unisense_guest')
    got = [get('g1', u, 2) for u in ('http://192.168.1.50/', 'http://203.0.113.9/', 'http://172.30.77.1:8081/')]
    check('without our rules fw4 lets nothing of a guest through', not any(got), got)
    check('…and status says so', mine('status')['guest'] and mine('status')['guest']['ok'] is False and mine('status')['guest']['error'] == 'rules', mine('status')['guest'])
    check('…so no further guest Wi-Fi goes on the air', mine('wifi_set', {'rev': mine('wifi')['rev'], 'ops': [add('radio0')]}).get('error') == 'guest')
    x = [n['id'] for n in mine('wifi')['nets'] if n['guest']]
    check('…nor one that is there already', x and mine('wifi_set', {'rev': mine('wifi')['rev'], 'ops': [{'op': 'net', 'id': x[0], 'on': True}]}).get('error') == 'guest', x)
    ap('/etc/init.d/firewall', 'restart')
    ap('/etc/init.d/unisense-guest', 'restart')
    check('after a restart of both everything is back', wait(lambda: mine('status')['guest']['ok'] and get('g1', 'http://203.0.113.9/', 2), 12), mine('status')['guest'])

    print('  a limit, and taking it away')
    t = time.time()
    fast = len(get('g1', 'http://203.0.113.9/big', 20)) == 3000000 and time.time() - t
    mine('guest', {'on': True, 'dns': '192.168.1.1', 'rate': 10})
    wait(lambda: mine('status')['guest']['rate'] == 10 and mine('status')['guest']['ok'] and 'limit rate' in ap('nft', 'list', 'table', 'inet', 'unisense_guest').stdout, 10)
    time.sleep(2)
    t = time.time()
    get('g1', 'http://203.0.113.9/big', 30)               # what may go through at once is used up
    t = time.time()
    slow = len(get('g1', 'http://203.0.113.9/big', 30)) == 3000000 and time.time() - t
    check('10 Mbit/s: 3 MB take about two and a half seconds instead of a moment', fast and slow and fast < 1 and 1.8 < slow < 12, (fast, slow))
    check('its address stayed the same', mine('status')['guest']['ip'] == '172.30.77.1')
    check('not taken away while a Wi-Fi uses it', mine('guest', {'on': False}).get('error') == 'in-use')
    d = mine('wifi')
    r = mine('wifi_set', {'rev': d['rev'], 'ops': [{'op': 'del', 'id': n['id']} for n in d['nets'] if n['guest']]})
    mine('wifi_keep', {'token': r['token']})
    check('the Wi-Fi goes', r.get('ok') is True and 'usguest' not in conf())
    mine('guest', {'on': False})
    check('then the network, with everything that belonged to it', wait(lambda: mine('status').get('guest') is None and 'usguest' not in open(T + '/config/network').read() and
          not os.path.exists('/sys/class/net/br-usguest') and 'unisense_guest' not in ap('nft', 'list', 'tables').stdout, 10), open(T + '/config/network').read()[-400:])
    mine('guest', {'on': True, 'dns': '', 'rate': 0})
    wait(lambda: (mine('status').get('guest') or {}).get('ok'), 12)
    d = mine('wifi')
    r = mine('wifi_set', {'rev': d['rev'], 'ops': [add('radio0')]})
    check('made again', r.get('ok') is True, (r, mine('status').get('guest')))
    mine('wifi_keep', {'token': r.get('token', '')})
    was = conf().count('config wifi-iface')
    ap('/etc/init.d/unisense-guest', 'purge')
    check('when UniWRT is removed the guest Wi-Fi goes with it, and only that', 'usguest' not in conf() and conf().count('config wifi-iface') == was - 1 and
          'usguest' not in open(T + '/config/network').read() and 'unisense_guest' not in ap('nft', 'list', 'tables').stdout, conf()[-400:])
    check('the home network\'s settings are as before', "config interface 'lan'\n\toption device 'br-lan'" in open(T + '/config/network').read())
    check('no password in an answer or a process list', not any(PSK in x for x in REPLIES if '"key"' not in x) and PSK not in subprocess.run(['ps', 'axww'], capture_output=True, text=True).stdout)
    ap('/etc/init.d/firewall', 'stop')
    os.unlink(T + '/config/firewall')
    local('unpair')
    subprocess.check_call(['ip', 'route', 'del', 'default'])
    subprocess.check_call(['umount', '-l', shell])


# what a device says on the network: "send" goes out from a port and prints the answers; "echo" answers whatever comes, from another port when asked to
UDP = r"""
import socket, struct, sys, time
what, bind, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(bind))
if what == 'send':                 # to, port, how long to listen
    s.bind(('', port)); s.sendto(b'who is there', (sys.argv[4], int(sys.argv[5]))); s.settimeout(float(sys.argv[6]))
    try:
        while True: print(*s.recvfrom(600))
    except socket.timeout: pass
else:                              # its name, a group to join, the port it answers from
    s.bind(('', port))
    if sys.argv[5] != '-': s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(sys.argv[5]) + socket.inet_aton(bind))
    r = s
    if int(sys.argv[6]):
        r = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); r.bind((bind, int(sys.argv[6])))
    while True:
        d, a = s.recvfrom(600); r.sendto(sys.argv[4].encode(), a)
"""
# one ARP message: from, its MAC in the frame, the address and MAC it claims
ARP = r"""
import socket, struct, sys
s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, 0x0806); s.bind(('eth0', 0))
mac = lambda m: bytes.fromhex(m.replace(':', ''))
for _ in range(3):
    s.send(b'\xff' * 6 + mac(sys.argv[1]) + b'\x08\x06' + struct.pack('!HHBBH', 1, 0x800, 6, 4, 1) + mac(sys.argv[3]) + socket.inet_aton(sys.argv[2]) + bytes(6) + socket.inet_aton(sys.argv[2]))
"""


def smart_home():
    """the smart-home Wi-Fi with real packets: a plug and a camera on its two interfaces, and on the cable the
    firewall, a phone (chosen), a computer (not chosen) and a server that answers names"""
    mine = lambda method, args=None: rpc(sid, 'unisense.ap', method, args)[1]
    ap = lambda *c: subprocess.run(c, env=ENV, capture_output=True, text=True)
    shell = os.path.realpath('/bin/sh')
    subprocess.check_call(['mount', '--bind', '/usr/bin/busybox', shell])
    for ns in list(NS):                                  # an earlier test's machines
        NS.pop(ns).kill()
    time.sleep(0.5)
    subprocess.call(['ip', 'neigh', 'flush', 'nud', 'all', 'dev', 'br-lan'])
    MAC = {'gate': '02:dd:00:00:00:01', 'phone': '02:dd:00:00:00:21', 'desk': '02:dd:00:00:00:22', 'names': '02:dd:00:00:00:53', 'plug': '02:ee:00:00:00:31', 'cam': '02:ee:00:00:00:32'}
    for ns, addr in (('gate', '192.168.1.1/24'), ('phone', '192.168.1.21/24'), ('desk', '192.168.1.22/24'), ('names', '192.168.1.53/24')):
        host(ns, 'p-' + ns, addr, 'br-lan', MAC[ns])
    inside('gate', 'ip', 'addr', 'add', '203.0.113.9/32', 'dev', 'lo')
    inside('gate', 'ip', 'addr', 'add', '192.168.77.1/24', 'dev', 'lo')       # another network behind the firewall
    subprocess.call(['ip', 'route', 'del', 'default'])
    subprocess.check_call(['ip', 'route', 'add', 'default', 'via', '192.168.1.1'])
    tail = lambda ns, *cmd: procs.append(subprocess.Popen(['nsenter', '--net=/proc/%d/ns/net' % NS[ns].pid, *cmd]))
    for ns, addr, port, who in (('gate', '203.0.113.9', 80, 'internet'), ('gate', '192.168.1.1', 443, 'firewall'), ('phone', '0.0.0.0', 80, 'phone'), ('desk', '0.0.0.0', 80, 'desk')):
        tail(ns, sys.executable, '-c', SERVE % who, addr, str(port))
    tail('gate', sys.executable, '-c', SERVE % 'tunnel', '203.0.113.9', '53')
    tail('gate', sys.executable, '-c', UDP, 'echo', '203.0.113.9', '53', 'tunnel here', '-', '0')
    here = subprocess.Popen([sys.executable, '-c', SERVE % 'router', '0.0.0.0', '8081'])
    procs.append(here)
    tail('names', 'dnsmasq', '--keep-in-foreground', '--conf-file=/dev/null', '--no-resolv', '--no-hosts', '--user=root', '--pid-file=', '--address=/shop.example/203.0.113.9')
    get = lambda ns, url, secs=2: (lambda r: r.stdout if r.returncode == 0 else '')(inside(ns, 'curl', '-gsS', '-m', str(secs), url, secs=secs + 3))
    ping = lambda ns, to: inside(ns, 'busybox', 'ping', '-c', '2', '-W', '1', to, secs=6).returncode == 0
    udp = lambda ns, addr, port, to, dport, secs=1.5: inside(ns, sys.executable, '-c', UDP, 'send', addr, str(port), to, str(dport), str(secs)).stdout

    sid = sign_in(decode(local('pair', {'manage': True})['code'])['k'])
    d = mine('wifi')
    check('smart-home Wi-Fi possible here, none yet', d['features'].get('home') is True and mine('status').get('home') is None, d['features'])
    add = lambda radio, **kw: dict({'op': 'add', 'radio': radio, 'ssid': 'Things', 'security': 'wpa2', 'key': PSK, 'home': True}, **kw)
    check('none before its rules stand', mine('wifi_set', {'rev': d['rev'], 'ops': [add('radio0')]}).get('error') == 'home')
    bad = [(mine('home', a) or {'error': 'bad'}).get('error') for a in ({'on': True, 'macs': ['$(reboot)']}, {'on': True, 'macs': ['aa:bb:cc:00:00:01\nx']}, {'on': True, 'macs': ['ff:ff:ff:ff:ff:ff']}, {'on': True, 'who': 'x; id'},
           {'on': True, 'macs': 'aa:bb:cc:00:00:01'}, {'on': True, 'macs': ['aa:bb:cc:00:00:01'] * 65}, {'inet': True}, {'on': 1})]
    check('nonsense is refused', all(b == 'bad' for b in bad), bad)
    other = {f: open(T + '/config/' + f).read() for f in ('wireless', 'network', 'uhttpd', 'rpcd')}
    forget()
    check('make it', mine('home', {'on': True, 'inet': True, 'who': 'some', 'macs': [MAC['phone'].upper()]}).get('ok') is True)
    ok = wait(lambda: (mine('status').get('home') or {}).get('ok'), 10)
    h = mine('status')['home']
    check('its rules stand', ok and h == {'ok': True, 'error': '', 'inet': True, 'who': 'some', 'macs': [MAC['phone']]}, (h, open(T + '/log').read()[-600:]))
    check('nothing else of the settings was changed', all(open(T + '/config/' + f).read() == x for f, x in other.items()))
    check('it starts with this router, also after a firmware upgrade', os.path.exists('/etc/rc.d/S19unisense-guest'))
    d = mine('wifi')
    r = mine('wifi_set', {'rev': d['rev'], 'ops': [add('radio0'), add('radio1')]})
    check('then its Wi-Fi, on both bands', r.get('ok') is True, r)
    text = conf()
    check('in the home network, on interfaces with its name', "option ifname 'ushome0'" in text and "option ifname 'ushome1'" in text and text.count("option network 'lan'") >= 2 and 'bridge_isolate' not in text, text[-700:])
    mine('wifi_keep', {'token': r['token']})
    d = mine('wifi')
    nets = [n for n in d['nets'] if n['home']]
    check('listed as smart-home networks', len(nets) == 2 and all(n['simple'] and not n['guest'] for n in nets), d['nets'])
    check('one can not be moved to another network', mine('wifi_set', {'rev': d['rev'], 'ops': [{'op': 'net', 'id': nets[0]['id'], 'lan': 'lan'}]}).get('error') == 'lan')
    check('its rules stay while a Wi-Fi uses them', mine('home', {'on': False}).get('error') == 'in-use')
    wait(lambda: len([x for x in mine('status')['radios'] if x['home']]) == 2)
    check('status tells which networks are for the smart home', sorted(x['dev'] for x in mine('status')['radios'] if x['home']) == ['ushome0', 'ushome1'], mine('status')['radios'])

    host('plug', 'ushome0', '192.168.1.31/24', 'br-lan', MAC['plug'])
    host('cam', 'ushome1', '192.168.1.32/24', 'br-lan', MAC['cam'])
    for ns in ('plug', 'cam', 'phone', 'desk'):
        inside(ns, 'ip', 'route', 'add', 'default', 'via', '192.168.1.1')
    for ns, who in (('plug', 'plug'), ('cam', 'camera')):
        tail(ns, sys.executable, '-c', SERVE % who, '0.0.0.0', '80')
    tail('plug', sys.executable, '-c', UDP, 'echo', '192.168.1.31', '9999', 'plug here', '-', '0')                    # answers from the port it was asked at
    tail('cam', sys.executable, '-c', UDP, 'echo', '192.168.1.32', '1900', 'camera here', '239.255.255.250', '49152')     # from another one, as for UPnP
    tail('phone', sys.executable, '-c', UDP, 'echo', '192.168.1.21', '5000', 'phone here', '-', '0')
    wait(lambda: get('phone', 'http://192.168.1.31/') and get('plug', 'http://203.0.113.9/'), 10)

    def apart(note):
        check('a smart device reaches the Internet, with its own address' + note, get('plug', 'http://203.0.113.9/') == 'internet from 192.168.1.31', ap('nft', 'list', 'table', 'bridge', 'unisense_home').stdout[-2500:])
        got = {u: get('plug', u, 1) for u in ('http://192.168.1.22/', 'http://192.168.1.21/', 'http://192.168.1.1:443/', 'http://192.168.1.2:8081/')}
        check('…and can open nothing at home: no computer, no phone, not the firewall, not this router' + note, not any(got.values()), got)
        check('…nor ask a phone something over UDP, nor ping a computer or this router' + note, not udp('plug', '192.168.1.31', 4000, '192.168.1.21', 5000, 1) and not ping('plug', '192.168.1.22') and not ping('plug', '192.168.1.2'))
        check('…smart devices reach each other' + note, get('plug', 'http://192.168.1.32/') == 'camera from 192.168.1.31')
        check('the chosen phone uses both' + note, get('phone', 'http://192.168.1.31/') == 'plug from 192.168.1.21' and get('phone', 'http://192.168.1.32/') == 'camera from 192.168.1.21' and ping('phone', '192.168.1.31'))
        check('…asks one over UDP' + note, 'plug here' in udp('phone', '192.168.1.21', 4001, '192.168.1.31', 9999))
        check('…and finds them: by broadcast, and where the answer comes from another port' + note, 'plug here' in udp('phone', '192.168.1.21', 4002, '255.255.255.255', 9999) and 'camera here' in udp('phone', '192.168.1.21', 4003, '239.255.255.250', 1900))

    apart('')
    check('a computer that was not chosen does not reach them', not get('desk', 'http://192.168.1.31/', 1) and not udp('desk', '192.168.1.22', 4004, '192.168.1.31', 9999, 1) and not udp('desk', '192.168.1.22', 4005, '255.255.255.255', 9999, 1))
    check('…nor when it says that it is a name server', not inside('desk', 'curl', '-sS', '-m', '1', '--local-port', '53', 'http://192.168.1.31/').stdout)
    check('the firewall and what is behind it does', 'plug' in inside('gate', 'curl', '-sS', '-m', '2', '--interface', '192.168.1.1', 'http://192.168.1.31/').stdout)
    check('names: whichever server at home answers them', '203.0.113.9' in inside('plug', 'busybox', 'nslookup', 'shop.example', '192.168.1.53', secs=8).stdout)
    r = inside('phone', sys.executable, '-c', "import socket,time\ns=socket.create_connection(('192.168.1.31',80),3)\ntime.sleep(4)\ns.sendall(b'GET / HTTP/1.0\\r\\n\\r\\n')\nprint(s.recv(20))", secs=12)
    for ns, to in (('plug', '192.168.1.21'), ('phone', '192.168.1.31')):
        inside(ns, 'ip', 'neigh', 'flush', 'all')
    check('a connection that was quiet goes on, and so does one whose addresses were forgotten', b'HTTP' in r.stdout.encode() and get('phone', 'http://192.168.1.31/') and get('plug', 'http://203.0.113.9/'), r)
    listen = "import socket\ns=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.setsockopt(1,2,1); s.bind(('',5353)); s.setsockopt(0,35,socket.inet_aton('224.0.0.251')+socket.inet_aton('192.168.1.22')); s.settimeout(4); print(s.recvfrom(99))"
    p = subprocess.Popen(['nsenter', '--net=/proc/%d/ns/net' % NS['desk'].pid, sys.executable, '-c', listen], stdout=subprocess.PIPE, text=True)
    time.sleep(0.7)
    udp('plug', '192.168.1.31', 5353, '224.0.0.251', 5353, 0.3)
    check('a TV can say that it is there (mDNS)', 'who is there' in p.communicate(timeout=8)[0])

    print('  what a hacked one might try')
    neigh = lambda ns, ip: inside(ns, 'ip', 'neigh', 'show', ip).stdout
    get('desk', 'http://203.0.113.9/'), get('desk', 'http://192.168.1.21/'), get('phone', 'http://203.0.113.9/')
    for claim in ('192.168.1.1', '192.168.1.21', '192.168.1.2'):
        inside('plug', sys.executable, '-c', ARP, MAC['plug'], claim, MAC['plug'])
    time.sleep(0.5)
    check('it can not say that it is the firewall, a phone or this router', MAC['plug'] not in neigh('desk', '192.168.1.1') + neigh('desk', '192.168.1.21') + ap('ip', 'neigh', 'show', '192.168.1.1').stdout,
          (neigh('desk', '192.168.1.1'), neigh('desk', '192.168.1.21')))
    inside('plug', 'ip', 'addr', 'add', '192.168.1.99/24', 'dev', 'eth0')
    got = [inside('plug', 'curl', '-sS', '-m', '1', '--interface', '192.168.1.99', u).stdout for u in ('http://192.168.1.22/', 'http://192.168.1.2:8081/')]
    inside('plug', 'ip', 'addr', 'del', '192.168.1.99/24', 'dev', 'eth0')
    check('another address does not help it', not any(got), got)
    spoof = "import socket; s=socket.socket(socket.AF_PACKET,socket.SOCK_RAW); s.bind(('eth0',0)); [s.send(bytes.fromhex('020000000009')+bytes.fromhex('%s')+b'\\x08\\x00'+bytes(60)) for _ in range(3)]" % MAC['gate'].replace(':', '')
    inside('plug', sys.executable, '-c', spoof)
    where = [line for line in ap('bridge', 'fdb', 'show', 'br', 'br-lan').stdout.splitlines() if line.startswith(MAC['gate']) and 'permanent' not in line]
    check('nor the firewall\'s MAC', where and 'dev p-gate' in where[0], where)
    script = T + '/dhcp-home'
    with open(script, 'w') as f:
        f.write('#!/bin/sh\n[ "$1" = bound ] && echo "got $ip" >&2\n')
    os.chmod(script, 0o755)
    server = lambda ns, ip: subprocess.Popen(['nsenter', '--net=/proc/%d/ns/net' % NS[ns].pid, 'dnsmasq', '--keep-in-foreground', '--conf-file=/dev/null', '--port=0', '--user=root', '--pid-file=', '--dhcp-range=%s,%s,1h' % (ip, ip),
                                              '--dhcp-leasefile=' + T + '/l-' + ns, '--no-ping', '--log-facility=/dev/null'])
    ask = lambda ns: inside(ns, 'busybox', 'udhcpc', '-i', 'eth0', '-n', '-q', '-t', '3', '-T', '1', '-s', script, secs=12).stderr
    p = server('plug', '192.168.1.200')
    time.sleep(0.7)
    x = ask('desk')
    p.kill()
    check('it can not hand out addresses', 'got' not in x, x)
    p = server('gate', '192.168.1.201')
    time.sleep(0.7)
    x = ask('plug')
    p.kill()
    check('it gets its own from the firewall', 'got 192.168.1.201' in x, x)
    if os.path.exists('/proc/net/if_inet6'):
        check('nothing over IPv6', not get('plug', 'http://[fe80::dd:ff:fe00:22%25eth0]/', 1))

    print('  everything else in this house')
    rules = ap('nft', 'list', 'table', 'bridge', 'unisense_home').stdout
    base = [c for c in rules.split('chain ')[1:] if 'type filter hook' in c]
    first = [[line.strip() for line in c.splitlines()[2:]][0] for c in base]
    check('nothing is dropped by default, and the rules are about its interfaces only', len(base) == 3 and all('policy accept' in c for c in base) and
          first == ['iifname "ushome*" counter packets' + first[0].split('packets')[1], 'iifname != "ushome*" accept', 'iifname != "ushome*" oifname != "ushome*" accept'] and '"ushome*" ether saddr @gate drop' in base[0], first)
    check('no connection tracking for the bridge', ' ct ' not in rules and 'conntrack' not in ap('nft', 'list', 'hooks', 'bridge').stdout)
    ap('nft', 'insert', 'rule', 'bridge', 'unisense_home', 'home_in', 'ip', 'protocol', 'tcp', 'counter')
    ap('nft', 'insert', 'rule', 'bridge', 'unisense_home', 'home_out', 'ip', 'protocol', 'tcp', 'counter')
    n = lambda: sum(int(line.split('packets ')[1].split()[0]) for c in ('home_in', 'home_out') for line in ap('nft', 'list', 'chain', 'bridge', 'unisense_home', c).stdout.splitlines() if 'tcp counter packets' in line)
    before = n()
    big = get('desk', 'http://203.0.113.9/big', 10)
    check('a download at home (or a game) never gets to these rules', len(big) == 3000000 and n() == before, (len(big), before, n()))
    get('phone', 'http://192.168.1.31/')
    check('…while what goes to a smart device does', n() > before)

    print('  changes, and what happens without the rules')
    inside('plug', sys.executable, '-c', "import socket\ns=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)\nfor i in range(400): s.sendto(b'x',('203.0.113.9',9))")
    for ns in ('plug', 'cam'):                            # then not a word from them while the rules are loaded again
        inside(ns, 'ip', 'link', 'set', 'eth0', 'arp', 'off')
    ap('/etc/init.d/unisense-guest', 'start')
    time.sleep(3.5)
    for ns in ('plug', 'cam'):
        inside(ns, 'ip', 'link', 'set', 'eth0', 'arp', 'on')
    check('rules loaded again while nothing is said: not taken for a way past them', mine('status')['home']['ok'] and "option disabled '1'" not in conf().split("option ifname 'ushome0'")[1].split('config ')[0], (mine('status')['home'], conf()[-600:]))
    mine('home', {'on': True, 'inet': False, 'who': 'all'})
    wait(lambda: (mine('status')['home'] or {}).get('inet') is False and get('desk', 'http://192.168.1.31/', 1), 8)
    h = mine('status')['home']
    check('no Internet for them, and everybody at home may use them; the list is kept', h['ok'] and h['who'] == 'all' and h['macs'] == [MAC['phone']] and not get('plug', 'http://203.0.113.9/', 1) and get('desk', 'http://192.168.1.31/') and
          get('phone', 'http://192.168.1.31/') and not get('plug', 'http://192.168.1.22/', 1), h)
    tail('gate', sys.executable, '-c', UDP, 'echo', '203.0.113.9', '67', 'tunnel here', '-', '0')
    time.sleep(0.5)
    got = [get('plug', 'http://203.0.113.9:53/', 1), udp('plug', '192.168.1.31', 4010, '203.0.113.9', 53, 1), udp('plug', '192.168.1.31', 68, '203.0.113.9', 67, 1)]
    check('…also not through the ports of names and addresses', not any(got), got)
    seen = "import socket\ns=socket.socket(socket.AF_PACKET,socket.SOCK_RAW,0x0800); s.bind(('eth0',0x0800)); s.settimeout(3)\nwhile True:\n    d=s.recv(2000)\n    if b'piece by piece' in d: print('leaked'); break"
    p = subprocess.Popen(['nsenter', '--net=/proc/%d/ns/net' % NS['gate'].pid, sys.executable, '-c', seen], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    time.sleep(0.5)
    inside('plug', sys.executable, '-c', "import socket,struct\ns=socket.socket(socket.AF_INET,socket.SOCK_RAW,255)\nb=b'piece by piece..'\ns.sendto(struct.pack('!BBHHHBBH4s4s',69,0,20+len(b),7,100,64,17,0,socket.inet_aton('192.168.1.31'),socket.inet_aton('203.0.113.9'))+b,('203.0.113.9',0))")
    check('…nor in later pieces of a packet', 'leaked' not in p.communicate(timeout=8)[0])
    check('…while names are still answered at home', '203.0.113.9' in inside('plug', 'busybox', 'nslookup', 'shop.example', '192.168.1.53', secs=8).stdout)
    mine('home', {'on': True, 'inet': True, 'who': 'some', 'macs': [MAC['phone']]})
    check('and back', wait(lambda: get('plug', 'http://203.0.113.9/', 1) and not get('desk', 'http://192.168.1.31/', 1), 8))
    ap('nft', 'flush', 'ruleset')                         # "firewall restart" does this
    check('rules that were thrown away are back in a moment', wait(lambda: mine('status')['home']['ok'], 6))
    apart(', after that')
    # its firewall got another address: the rules follow
    was = open(T + '/guest/home.at').read()
    ap('ip', 'route', 'replace', 'default', 'via', '192.168.1.53')
    check('another firewall: the rules follow by themselves', wait(lambda: open(T + '/guest/home.at').read().startswith('192.168.1.53 ') and 'ip daddr 192.168.1.53 udp dport 123' in ap('nft', 'list', 'table', 'bridge', 'unisense_home').stdout, 6), was)
    ap('ip', 'route', 'replace', 'default', 'via', '192.168.1.1')
    wait(lambda: open(T + '/guest/home.at').read().startswith('192.168.1.1 '), 6)
    # rules that can not be loaded
    with open(T + '/no-nft', 'w') as f:
        f.write('#!/bin/sh\nexit 1\n')
    os.chmod(T + '/no-nft', 0o755)
    forget()
    real = os.path.realpath(shutil.which('nft'))
    ap('nft', 'flush', 'ruleset')
    subprocess.check_call(['mount', '--bind', T + '/no-nft', real])
    off = wait(lambda: conf().count("option disabled '1'") >= 2 + other['wireless'].count("option disabled '1'") and 'wifi reload' in calls(), 15)
    check('without rules it goes off the air, and stays off', off and not int(open('/sys/class/net/ushome0/flags').read(), 16) & 1, (conf()[-500:], calls(), open('/sys/class/net/ushome0/flags').read()))
    h = mine('status')['home']
    check('status says why', h and h['ok'] is False and h['error'] == 'rules', h)
    d = mine('wifi')
    x = mine('wifi_set', {'rev': d['rev'], 'ops': [{'op': 'net', 'id': n_['id'], 'on': True} for n_ in d['nets'] if n_['home']]})
    check('and it can not be switched on like that', x.get('error') == 'home', x)
    subprocess.check_call(['umount', '-l', real])
    mine('home', {'on': True})
    check('asked for again, the rules are back, with the settings they had', wait(lambda: mine('status')['home']['ok'], 10) and mine('status')['home']['macs'] == [MAC['phone']], mine('status')['home'])
    d = mine('wifi')
    x = mine('wifi_set', {'rev': d['rev'], 'ops': [{'op': 'net', 'id': n_['id'], 'on': True} for n_ in d['nets'] if n_['home']]})
    check('then it can be', x.get('ok') is True, x)
    mine('wifi_keep', {'token': x.get('token', '')})
    for dev in ('ushome0', 'ushome1'):
        ap('ip', 'link', 'set', dev, 'up')

    # something that takes packets past the bridge: its interfaces count them, the rules see none
    forget()
    ap('nft', 'flush', 'chain', 'bridge', 'unisense_home', 'seen')
    ap('nft', 'add', 'rule', 'bridge', 'unisense_home', 'seen', 'accept')
    ap('nft', 'add', 'rule', 'bridge', 'unisense_home', 'seen', 'iifname', '"ushome*"', 'counter')
    inside('plug', sys.executable, '-c', "import socket\ns=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)\nfor i in range(400): s.sendto(b'x',('203.0.113.9',9))")
    check('packets that go past the rules: off the air as well', wait(lambda: mine('status')['home']['error'] == 'bypass' and 'wifi reload' in calls(), 10), (mine('status')['home'], ap('nft', 'list', 'chain', 'bridge', 'unisense_home', 'seen').stdout, calls()))

    if len(sys.argv) > 2 and os.path.exists(sys.argv[2] + '/misc/theme-unisense'):
        home_by_unisense(sys.argv[2], mine, MAC)
        sid = sign_in(decode(local('pair', {'manage': True})['code'])['k'])

    def back_on():
        mine('home', {'on': True})
        wait(lambda: (mine('status')['home'] or {}).get('ok'), 10)
        d = mine('wifi')
        x = mine('wifi_set', {'rev': d['rev'], 'ops': [{'op': 'net', 'id': n_['id'], 'on': True} for n_ in d['nets'] if n_['home']]})
        mine('wifi_keep', {'token': x.get('token', '')})
        return x.get('ok') is True

    off = lambda: [n_['on'] for n_ in mine('wifi')['nets'] if n_['home']]
    print('  what only shows later')
    if not off():
        d = mine('wifi')
        x = mine('wifi_set', {'rev': d['rev'], 'ops': [add('radio0'), add('radio1')]})
        mine('wifi_keep', {'token': x.get('token', '')})
    back_on()
    p = subprocess.Popen(['bridger', '-c', "open('/proc/self/comm', 'w').write('bridger'); import time; time.sleep(60)"], executable=sys.executable)
    check('(a program of that name runs)', wait(lambda: str(p.pid) in ap('pidof', 'bridger').stdout.split() and p.poll() is None, 5), ap('pidof', 'bridger'))
    check('bridger, started after the rules: noticed, and off the air', wait(lambda: not any(off()) and mine('status')['home']['error'] == 'bridger', 12), (off(), mine('status')['home']))
    p.kill()
    p.wait()
    check('without it, on again', back_on() and all(off()), off())

    # its Wi-Fi deleted, but nobody confirmed that yet: it may still come back, and then needs its rules
    d = mine('wifi')
    r = mine('wifi_set', {'rev': d['rev'], 'ops': [{'op': 'del', 'id': n_['id']} for n_ in d['nets'] if n_['home']]})
    x = mine('home', {'on': False})
    check('while a change can be undone the rules can not be taken away', r.get('ok') is True and x.get('error') == 'busy', (r, x))
    time.sleep(7)                                         # longer than the service waits for a Wi-Fi to look after
    check('…nor do they go by themselves', 'unisense_home' in ap('nft', 'list', 'tables').stdout and (mine('status').get('home') or {}).get('ok') is True)
    mine('wifi_undo', {'token': r['token']})
    check('undone: it is back, and so are its rules', wait(lambda: any(off()), 8) and mine('status')['home'] and mine('status')['home']['ok'] and 'unisense_home' in ap('nft', 'list', 'tables').stdout, (off(), mine('status').get('home')))

    # a start with its Wi-Fi in the settings but not its rules, as an older copy of the settings can have it
    away = open(T + '/config/unisense').read()
    good = conf()
    ap('uci', 'delete', 'unisense.home')
    ap('uci', 'commit', 'unisense')
    time.sleep(1.5)
    ap('/etc/init.d/unisense-guest', 'start')
    check('a smart-home Wi-Fi nobody has rules for is switched off', wait(lambda: off() and not any(off()), 5), off())
    with open(T + '/config/unisense', 'w') as f:
        f.write(away)
    with open(T + '/config/wireless', 'w') as f:
        f.write(good)
    ap('/etc/init.d/unisense-guest', 'start')
    wait(lambda: (mine('status')['home'] or {}).get('ok'), 8)

    # a firmware upgrade keeps the settings, but not a package: what OpenWrt then does when it starts
    KEPT = open('/lib/upgrade/keep.d/unisense-guest').read().split()
    boot = lambda: subprocess.run(['busybox', 'sh', '-c', 'cd /etc/uci-defaults && for f in $(ls | grep unisense); do ( . "./$f" ) && a="$a $f"; done; uci commit; rm -f $a'], env=ENV, capture_output=True, text=True)
    again = [f for f in KEPT if f.startswith('/etc/uci-defaults/')]
    check('the upgrade takes a look at every start along', len(again) == 1 and os.path.exists(again[0]), KEPT)
    boot()
    check('with UniWRT there it changes nothing, and stays', conf() == good and again and os.path.exists(again[0]))
    os.rename('/etc/init.d/unisense-guest', '/etc/init.d/away')
    x = boot()
    check('without UniWRT its Wi-Fi does not go on the air', off() and not any(off()) and again and os.path.exists(again[0]), (off(), x))
    n_on = lambda: {n_['id']: n_['on'] for n_ in mine('wifi')['nets'] if not n_['home']}
    x = n_on()
    with open(T + '/config/wireless', 'w') as f:
        f.write(good)
    check('…and every other network is left as it was', x == n_on(), x)
    os.rename('/etc/init.d/away', '/etc/init.d/unisense-guest')

    print('  taking it away')
    d = mine('wifi')
    r = mine('wifi_set', {'rev': d['rev'], 'ops': [{'op': 'del', 'id': n_['id']} for n_ in d['nets'] if n_['home']]})
    mine('wifi_keep', {'token': r['token']})
    check('deleted by hand, or undone: its rules go by themselves', wait(lambda: mine('status').get('home') is None and 'unisense_home' not in ap('nft', 'list', 'tables').stdout, 15), (mine('status').get('home'), ap('nft', 'list', 'tables').stdout))
    mine('home', {'on': True})
    wait(lambda: (mine('status').get('home') or {}).get('ok'), 8)
    d = mine('wifi')
    own = [n_ for n_ in d['nets'] if n_['id'] == 'default_radio0'][0]
    r = mine('wifi_set', {'rev': d['rev'], 'ops': [{'op': 'net', 'id': own['id'], 'home': True}]})
    mine('wifi_keep', {'token': r.get('token', '')})
    text = conf()
    now = [n_ for n_ in mine('wifi')['nets'] if n_['id'] == own['id']][0]
    check('a Wi-Fi that is there already can become one, name and password stay', r.get('ok') is True and now == dict(own, home=True) and "option ifname 'ushome0'" in text and mine('wifi_key', {'id': own['id']})['key'] == PSK, (r, now))
    r = mine('wifi_set', {'rev': mine('wifi')['rev'], 'ops': [{'op': 'net', 'id': own['id'], 'home': False}]})
    mine('wifi_keep', {'token': r.get('token', '')})
    check('and an ordinary one again', [n_ for n_ in mine('wifi')['nets'] if n_['id'] == own['id']] == [own] and 'ushome' not in conf(), r)
    wait(lambda: mine('status').get('home') is None, 12)
    mine('home', {'on': True})
    wait(lambda: (mine('status').get('home') or {}).get('ok'), 8)
    d = mine('wifi')
    r = mine('wifi_set', {'rev': d['rev'], 'ops': [add('radio0')]})
    mine('wifi_keep', {'token': r.get('token', '')})
    was = conf().count('config wifi-iface')
    d = mine('wifi')
    x = mine('wifi_set', {'rev': d['rev'], 'ops': [{'op': 'del', 'id': n_['id']} for n_ in d['nets'] if n_['home']]})
    check('(deleted, and nobody confirmed it yet)', x.get('ok') is True and 'ushome' not in conf(), x)
    ap('/etc/init.d/unisense-guest', 'purge')
    check('removed meanwhile: nothing is left that could bring it back', mine('wifi').get('pending') is None and not os.path.exists(BOOT) and not os.path.exists(BOOT_COPY) and not [f for f in os.listdir('/tmp/unisense-undo') if f.startswith('wireless.')])
    check('when UniWRT is removed it goes too, and only that', r.get('ok') is True and 'ushome' not in conf() and conf().count('config wifi-iface') == was - 1 and 'unisense_home' not in ap('nft', 'list', 'tables').stdout, conf()[-400:])
    time.sleep(1.2)
    check('nor anything for the next start or upgrade', not [f for f in os.listdir('/etc/uci-defaults') if 'unisense' in f] and not os.path.exists('/lib/upgrade/keep.d/unisense-guest'))
    check('and nothing keeps running', subprocess.run(['pgrep', '-f', 'unisense-guest watch'], capture_output=True).returncode != 0)
    check('no password in an answer or a process list', not any(PSK in x for x in REPLIES if '"key"' not in x) and PSK not in subprocess.run(['ps', 'axww'], capture_output=True, text=True).stdout)
    here.kill()
    local('unpair')
    subprocess.check_call(['ip', 'route', 'del', 'default'])
    subprocess.check_call(['umount', '-l', shell])


def home_by_unisense(src, mine, MAC):
    """the same through UniSense's own page job"""
    lib = os.path.join(src, 'misc/theme-unisense/src/opnsense/scripts/unisense')
    if 'def home_ready' not in open(lib + '/wifi.py').read():
        print('  (this UniSense knows no smart-home Wi-Fi yet)')
        return
    uid, d = '11111111-2222-3333-4444-555555555555', T + '/fw3'
    os.makedirs(d)
    env = dict(os.environ, UNISENSE_AP_DIR=d + '/ap', UNISENSE_CONFIG_XML=d + '/config.xml', UNISENSE_DB=d, UNISENSE_PROFILES_DIR=d + '/profiles', UNISENSE_PROFILES_STATE=d + '/profiles/state.json',
               UNISENSE_DNSMASQ_LEASES=d + '/leases', PYTHONDONTWRITEBYTECODE='1')
    c = decode(local('pair', {'manage': True})['code'])
    with open(d + '/config.xml', 'w') as f:
        f.write('<opnsense><OPNsense><unisense><accesspoints><aps><ap uuid="%s"><name>AP</name><url>%s</url><secret>%s</secret><fingerprint>%s</fingerprint></ap></aps></accesspoints></unisense></OPNsense></opnsense>' % (uid, c['u'], c['k'], c['f']))

    def ask(tool, *args):
        r = subprocess.run([sys.executable, lib + '/' + tool, *args], env=env, capture_output=True, text=True, timeout=120)
        return json.loads(r.stdout) if r.stdout.strip() else {'nothing': r.stderr[-800:]}

    def page(ops, home=None):
        f = '/tmp/unisense-wifi-Ab12Cd'
        with open(os.open(f, os.O_WRONLY | os.O_CREAT, 0o600), 'w') as x:
            json.dump({'aps': {uid: dict({'rev': ask('wifi.py', 'get')['aps'][uid]['rev'], 'ops': ops}, **({'home': home} if home else {}))}}, x)
        a = ask('wifi.py', 'apply', f)
        for _ in range(240):
            if a.get('ok') is not True or a['job'] is None or a['job']['done']:
                break
            time.sleep(0.5)
            a = ask('wifi.py', 'check')
        return a['job']['aps'][uid] if a.get('ok') else a
    nets = [n for n in ask('wifi.py', 'get')['aps'][uid]['nets'] if n['home']]
    x = page([{'op': 'del', 'id': n['id']} for n in nets])
    check('UniSense: deletes it, and its rules go', x['state'] == 'kept' and wait(lambda: local('diag').get('home') is None, 8), (x, local('diag').get('home')))
    x = page([{'op': 'add', 'home': True, 'radio': 'radio0', 'ssid': 'Things', 'security': 'wpa2', 'key': PSK}], {'inet': False, 'who': 'some', 'macs': [MAC['phone']]})
    h = local('diag')['home']
    check('UniSense: makes it, for one phone and without Internet', x['state'] == 'kept' and h == {'ok': True, 'error': '', 'inet': False, 'who': 'some', 'macs': [MAC['phone']]}, (x, h))
    x = page([], {'inet': True, 'who': 'all', 'macs': []})
    h = local('diag')['home']
    check('UniSense: changes who may use it', x['state'] == 'kept' and h['who'] == 'all' and h['macs'] == [] and h['inet'] is True, (x, h))
    subprocess.run(['nft', 'delete', 'table', 'bridge', 'unisense_home'])
    s = ask('accesspoints.py', 'test', uid)['aps'][0]
    check('UniSense: sees it on the air', [r['ssid'] for r in s['radios'] if r['home']] == ['Things'], s['radios'])


def with_unisense(src):
    """UniSense's side for real: its config.xml, its client, the code exactly as the router shows it"""
    tool = os.path.join(src, 'misc/theme-unisense/src/opnsense/scripts/unisense/accesspoints.py')
    uid = '11111111-2222-3333-4444-555555555555'
    d = T + '/fw'
    os.makedirs(d)
    env = dict(os.environ, UNISENSE_AP_DIR=d + '/ap', UNISENSE_CONFIG_XML=d + '/config.xml', UNISENSE_DB=d, UNISENSE_PROFILES_STATE=d + '/profiles.json',
               UNISENSE_DNSMASQ_LEASES=d + '/leases', PYTHONDONTWRITEBYTECODE='1')
    with open(d + '/profiles.json', 'w') as f:
        json.dump({'devices': {'aa:bb:cc:00:00:01': {'ips': {'192.168.1.50': 5}, 'last': 5}}}, f)

    def paired(code):
        c = decode(code)
        with open(d + '/config.xml', 'w') as f:
            f.write('<opnsense><OPNsense><unisense><accesspoints><aps><ap uuid="%s"><name>AP</name><url>%s</url><secret>%s</secret><fingerprint>%s</fingerprint></ap></aps>'
                    '</accesspoints><networkmap><devices><device uuid="a"><mac>aa:bb:cc:00:00:01</mac><name>Küche &amp; Tablet</name></device></devices></networkmap>'
                    '</unisense></OPNsense></opnsense>' % (uid, c['u'], c['k'], c['f']))

    def ask(*args):
        r = subprocess.run([sys.executable, tool, *args], env=env, capture_output=True, text=True, timeout=60)
        return json.loads(r.stdout) if r.stdout.strip() else {'crash': r.stderr[-800:]}

    paired(local('pair')['code'])
    r = ask('test', uid)
    a = (r.get('aps') or [{}])[0]
    check('UniSense: connects with the code as it is', a.get('ok') is True and a.get('host') == 'Upstairs AP' and a.get('tls') is True, r)
    w = r.get('wifi', {})
    check('UniSense: every device with its network, band and signal', sorted(w) == ['aa:bb:cc:00:00:01', 'aa:bb:cc:00:00:03'] and w['aa:bb:cc:00:00:03']['band'] == '5' and
          w['aa:bb:cc:00:00:03']['signal'] == -48 and w['aa:bb:cc:00:00:03']['down'] == 1201 and w['aa:bb:cc:00:00:01']['ssid'] == 'Home', w)
    n = local('known')['names']
    check('UniSense: %s' % ('names reach the router\'s own map' if a.get('uniwrt') else 'names stay home, this router does not show them'),
          (n == {'aa:bb:cc:00:00:01': ['Küche & Tablet', '192.168.1.50']}) if a.get('uniwrt') else n == {}, n)
    check('UniSense: the router shows it as connected', 0 <= local('info')['seen'] <= 5)
    if a.get('uniwrt'):
        check('UniSense: leaving takes the names back', ask('leave', uid).get('ok') and local('known')['names'] == {})
    new = local('pair')['code']
    r = ask('test', uid)
    check('UniSense: a replaced code is explained', 'new code' in r['aps'][0]['error'], r)
    paired(new)
    check('UniSense: and the new one works', ask('test', uid)['aps'][0]['ok'] is True)
    local('unpair')
    check('UniSense: disconnected on the router: explained too', 'new code' in ask('test', uid)['aps'][0]['error'])
    shutil.rmtree(d)


def managed_by_unisense(src):
    """UniSense changes this router's Wi-Fi: its page's job, its history, its blocks"""
    lib = os.path.join(src, 'misc/theme-unisense/src/opnsense/scripts/unisense')
    if not os.path.exists(lib + '/wifi.py'):
        print('  (this UniSense can not manage access points yet)')
        return
    uid, d = '11111111-2222-3333-4444-555555555555', T + '/fw2'
    os.makedirs(d)
    env = dict(os.environ, UNISENSE_AP_DIR=d + '/ap', UNISENSE_CONFIG_XML=d + '/config.xml', UNISENSE_DB=d, UNISENSE_PROFILES_DIR=d + '/profiles', UNISENSE_PROFILES_STATE=d + '/profiles/state.json',
               UNISENSE_DNSMASQ_LEASES=d + '/leases', PYTHONDONTWRITEBYTECODE='1')
    with open(T + '/config/wireless', 'w') as f:
        f.write(WIRELESS)
    sh(T + '/wifi', 'reload')
    c = decode(local('pair', {'manage': True})['code'])

    def settings(profiles='', aps=''):
        with open(d + '/config.xml', 'w') as f:
            f.write('<opnsense><OPNsense><unisense><accesspoints>%s<aps><ap uuid="%s"><name>AP</name><url>%s</url><secret>%s</secret><fingerprint>%s</fingerprint></ap></aps>'
                    '</accesspoints><profiles>%s</profiles></unisense></OPNsense></opnsense>' % (aps, uid, c['u'], c['k'], c['f'], profiles))

    def ask(tool, *args):
        r = subprocess.run([sys.executable, lib + '/' + tool, *args], env=env, capture_output=True, text=True, timeout=120)
        SAID.append(r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else {'nothing': r.stderr[-800:]}

    def page(ops, secs=60):
        f = '/tmp/unisense-wifi-Ab12Cd'
        with open(os.open(f, os.O_WRONLY | os.O_CREAT, 0o600), 'w') as x:
            json.dump({'aps': {uid: {'rev': ask('wifi.py', 'get')['aps'][uid]['rev'], 'ops': ops}}}, x)
        a = ask('wifi.py', 'apply', f)
        assert not os.path.exists(f)
        if a.get('ok') is not True:
            return a
        t = time.time()
        while time.time() - t < secs + 40:
            j = ask('wifi.py', 'check')['job']
            if j['done']:
                return dict(j['aps'][uid], took=round(time.time() - t))
            args = subprocess.run(['ps', '-ww', '-eo', 'args'], capture_output=True, text=True).stdout
            if NEW in args or PSK in args:
                SEEN.append(args)
            time.sleep(0.5)
        return j
    SAID, SEEN, NEW = [], [], 'brand new ' + os.urandom(6).hex()
    settings()
    g = ask('wifi.py', 'get')['aps'][uid]
    rad = {x['id']: x for x in g.get('radios', [])}
    check('UniSense: reads the settings and what the radios can do', g['ok'] and rad['radio1']['widths'] == {'20': 'HE20', '40': 'HE40', '80': 'HE80', '160': 'HE160'} and
          {'n': 52, 'dfs': True} in rad['radio1']['channels'] and 144 not in [x['n'] for x in rad['radio1']['channels']] and rad['radio0']['powers'][-1] == 20 and len(g['nets']) == 4, g)
    r = page([{'op': 'net', 'id': 'default_radio0', 'ssid': 'Home 2', 'key': NEW}, {'op': 'radio', 'id': 'radio0', 'channel': 11}])
    check('UniSense: a change goes through and is kept (%s s)' % r.get('took'), r.get('state') == 'kept' and 'Home 2' in conf() and NEW in conf() and [f for f in os.listdir('/tmp/unisense-undo') if f.startswith('wireless')] == [], r)
    before = conf()
    STATE.update(json.load(open(T + '/state.json')), broken='149')
    write_state()
    r = page([{'op': 'radio', 'id': 'radio1', 'channel': 149}], 80)
    check('UniSense: a radio that does not come up: undone, and it says which network (%s s)' % r.get('took'), r.get('state') == 'undone' and r.get('missing') == ['Home (5 GHz)'] and
          wait(lambda: conf() == before), r)
    wait(lambda: local('info') and 'phy1-ap0' in str(json.load(open(T + '/state.json'))['bss'].keys()))
    STATE.update(json.load(open(T + '/state.json')), cac=12)
    write_state()
    r = page([{'op': 'radio', 'id': 'radio1', 'channel': 100}])
    check('UniSense: a radar channel, where 5 GHz is silent at first: seen through and kept (%s s)' % r.get('took'), r.get('state') == 'kept' and r.get('took') >= 12, r)
    r = page([{'op': 'net', 'id': 'default_radio0', 'key': 'short'}])
    check('UniSense: refused by the router: the reason', r.get('state') == 'failed' and r.get('error') == 'key' and r.get('at') == 0, r)
    k = ask('wifi.py', 'key', uid, 'default_radio0')
    check('UniSense: the password, on request', k == {'ok': True, 'key': NEW}, k)
    f = ask('wifi.py', 'scan', uid, 'radio0')
    check('UniSense: neighbours and the quietest channels', f.get('found') == [{'ssid': 'Neighbour', 'channel': 6, 'signal': -60}] and [x[0] for x in f['advice']] == [1, 11, 6], f)

    STATE.update(json.load(open(T + '/state.json')))
    STATE.pop('broken')
    STATE.pop('cac')
    phy0 = [n for n, b in STATE['bss'].items() if b['status']['freq'] < 3000][0]
    STATE['bss'][phy0]['clients'] = {'aa:bb:cc:00:00:01': sta(-61, 1, 2), 'aa:bb:cc:00:00:02': sta(-61, 1, 2)}
    write_state()
    time.sleep(0.5)
    ask('accesspoints.py', 'tick')
    hour = time.localtime()
    now = hour.tm_hour * 60 + hour.tm_min
    clock = lambda m: '%02d:%02d' % (m // 60 % 24, m % 60)
    times = ''.join('<%s>%s</%s>' % (k, clock(now + d), k) for k, d in (('wd_from', -5), ('wd_to', 30), ('we_from', -5), ('we_to', 30)))
    settings('<blocked>aa:bb:cc:00:00:01</blocked><profiles><profile uuid="22222222-2222-3333-4444-555555555555"><name>Kids</name><devices>aa:bb:cc:00:00:02</devices><bedtime>1</bedtime>%s'
             '<wifi_off>1</wifi_off></profile></profiles>' % times)
    here = lambda: sorted(m[-2:] for m, w in ask('accesspoints.py', 'test', uid)['wifi'].items() if w['now'])
    ask('accesspoints.py', 'tick')
    check('UniSense: bedtime takes a profile off the Wi-Fi; a block only when that is switched on', here() == ['01'], here())
    settings('<blocked>aa:bb:cc:00:00:01</blocked>', '<wifi_block>1</wifi_block>')
    ask('accesspoints.py', 'tick')
    bans = [m for m in local('list_bans', obj='hostapd.' + phy0)['clients'] if m[-2:] != '77']      # (that one is from "someone else", above)
    check('UniSense: blocked now, and the bedtime is over', bans == ['aa:bb:cc:00:00:01'] and here() == [], bans)
    settings()
    ask('accesspoints.py', 'tick')
    check('UniSense: allowed again', [m for m in local('list_bans', obj='hostapd.' + phy0)['clients'] if m[-2:] != '77'] == [])
    STATE['bss'] = json.load(open(T + '/state.json'))['bss']
    for b in STATE['bss'].values():
        b['status']['ssid'] = 'Home 2'                    # both bands
    write_state()
    time.sleep(0.5)
    settings('', '<roam>1</roam>')
    ask('accesspoints.py', 'tick')
    near = {n: local('test_around', obj='hostapd.' + n) for n in json.load(open(T + '/state.json'))['bss']}
    same = [n for n, x in near.items() if x['list']]
    check('UniSense: roaming help: each band knows the other one with the same name', len(same) == 2 and all(near[n]['on'] and len(near[n]['list']) == 1 for n in same) and near[same[0]]['list'][0][0] != near[same[1]]['list'][0][0], (near, [b['status'] for b in json.load(open(T + '/state.json'))['bss'].values()]))
    r = ask('wifi.py', 'status')['roam']
    check('UniSense: and the page can show it', len(r) == 1 and list(r.values())[0]['error'] == '' and list(r.values())[0]['n'] == 0 and list(r.values())[0]['nets'] == len(near), r)
    settings()
    ask('accesspoints.py', 'tick')
    check('UniSense: switched off again: the lists are empty', not any(local('test_around', obj='hostapd.' + n)['list'] for n in near))
    ev = [e[1] for e in ask('wifilog.py', 'log')['events']]
    check('UniSense: the history has it', ev.count('changed') == 2 and ev.count('undone') == 2, ev)
    check('UniSense: no password in a process list, in what it says or in what it keeps', not SEEN and not any(NEW in x or PSK in x for x in SAID) and
          not any(NEW.encode() in open(os.path.join(p, f), 'rb').read() for p, _, fs in os.walk(d) for f in fs), (len(SEEN), SAID[-3:]))
    check('UniSense: nothing went wrong on the way', not [x for x in SAID if 'Traceback' in x or 'Error' in x], [x for x in SAID if x][:3])
    local('unpair')
    shutil.rmtree(d)
    with open(T + '/config/wireless', 'w') as f:
        f.write(WIRELESS)
    STATE['bss'] = {k: json.loads(json.dumps(v)) for k, v in START.items()}
    write_state()


def main():
    print('OpenWrt %s' % open(PREFIX + '/release').read().strip() if os.path.exists(PREFIX + '/release') else PREFIX)
    setup()
    if os.environ.get('ONLY') == 'home':
        smart_home()
        print('%d passed, %d failed' % (npass, len(fails)))
        return
    if os.environ.get('ONLY') == 'guests':
        guests()
        smart_home()
        print('%d passed, %d failed' % (npass, len(fails)))
        return
    # ---- before connecting
    d = local('info')
    check('not connected at first', d.get('paired') is False and d.get('seen') == -1 and d.get('tls') is True and d.get('error') == '', d)
    check('status answers nobody before connecting', local('status').get('error') == 'not-paired')
    check('names are refused before connecting', local('names', {'names': {'aa:bb:cc:00:00:01': ['x', '']}, 'sig': 'aa'}).get('error') == 'not-paired')
    check('no sign-in as unisense before connecting', sign_in('') is None and sign_in('x') is None)

    # ---- pairing
    d = local('pair')
    code = decode(d['code'])
    check('the code has the address UniSense can reach', code['u'] == 'https://192.168.1.2:%d/ubus' % HTTPS and d['tls'] is True and d['ap'] is True, code)
    check('the code has the certificate\'s fingerprint', code['f'] == hashlib.sha256(open(T + '/crt.der', 'rb').read()).hexdigest(), code)
    check('the key is 192 random bits', len(code['k']) == 48 and code['n'] == 'Upstairs AP', code)
    conf = open(T + '/config/rpcd').read()
    check('only a hash of the key is saved', code['k'] not in conf and "$1$" in conf, conf)
    check('the administrator\'s own sign-in is untouched', "option password '$p$root'" in conf and conf.count("config login") == 2, conf)
    check('nothing else was changed', sorted(os.listdir(T + '/config')) == ['network', 'rpcd', 'system', 'uhttpd', 'wireless'])

    # ---- the account
    check('a wrong key is refused', sign_in('0' * 48) is None and sign_in('') is None)
    sid = sign_in(code['k'])
    check('the key signs in over HTTPS', bool(sid))
    check('the key signs in over HTTP too', bool(sign_in(code['k'], base='http://127.0.0.1:%d/ubus' % HTTP)))
    rc, s = rpc(sid, 'unisense.ap', 'status')
    check('status answers', rc == 0 and s['v'] == 1 and s['host'] == 'Upstairs AP' and s['model'] == 'Test AP 3000' and s['uptime'] == 93784, (rc, s))
    check('health: load and memory', abs(s['load'] - 0.2) < 0.01 and s['memory'] == [512000000, 300000000], s)
    r = {x['dev']: x for x in s['radios']}
    check('the three networks with their bands', [r[k]['band'] for k in ('phy0-ap0', 'phy1-ap0', 'phy2-ap0')] == ['2.4', '5', '6'], r)
    check('channel, load and clients per network', r['phy1-ap0']['channel'] == 36 and r['phy1-ap0']['busy'] == 51 and r['phy1-ap0']['clients'] == 1 and r['phy2-ap0']['clients'] == 0, r)
    check('a network name comes through as it is', r['phy2-ap0']['ssid'] == 'Café 6E <b>', r)
    st = {x[0]: x for x in s['stations']}
    check('connected devices only, in lower case', sorted(st) == ['aa:bb:cc:00:00:01', 'aa:bb:cc:00:00:03'], st)
    check('signal, rates and 64-bit byte counts', st['aa:bb:cc:00:00:03'][1:] == ['phy1-ap0', -48, 86670000, 120090000, 5000000000, 7000000000, 6], st)
    check('its own addresses are listed', s['macs'] == ['02:aa:00:00:00:01'] and s['mac'] == '02:aa:00:00:00:01' and s['ap'] is True, s['macs'])
    check('UniSense was seen just now', 0 <= local('info')['seen'] <= 5)

    # ---- names
    rc, d = rpc(sid, 'unisense.ap', 'names', {'sig': 'ab12', 'names': {
        'AA-BB-CC-00-00-01': ['Küche Tablet', '192.168.1.50'], 'aa:bb:cc:00:00:03': ['Laptop', 'not an address'], 'nonsense': ['x', ''],
        'aa:bb:cc:00:00:04': ['<script>', '192.168.1.9'], 'aa:bb:cc:00:00:05': ['x' * 300, ''], 'aa:bb:cc:00:00:06': ['two\nlines', ''],
        'aa:bb:cc:00:00:07': ['', 'fe80::1'], 'aa:bb:cc:00:00:08': 5}})
    check('names are taken, bad ones left out', rc == 0 and d.get('ok') and d['kept'] == 3, (rc, d))
    k = local('known')
    check('the router\'s own page gets them', k['paired'] and k['names'] == {'aa:bb:cc:00:00:01': ['Küche Tablet', '192.168.1.50'],
          'aa:bb:cc:00:00:03': ['Laptop', ''], 'aa:bb:cc:00:00:07': ['', 'fe80::1']}, k)
    check('status tells which names it has', rpc(sid, 'unisense.ap', 'status')[1]['names_sig'] == 'ab12')
    check('names are in memory only, readable by root only', oct(os.stat('/tmp/unisense/names.json').st_mode & 0o777) == '0o600' and
          sorted(os.listdir(T + '/config')) == ['network', 'rpcd', 'system', 'uhttpd', 'wireless'])
    many = {'aa:bb:%02x:%02x:00:01' % (i >> 8, i & 255): ['Device %d' % i, '192.168.1.1'] for i in range(700)}
    check('at most 500 names are kept', rpc(sid, 'unisense.ap', 'names', {'sig': 'cd', 'names': many})[1].get('kept') == 500)

    # ---- what the account can not do
    refused = [('uci', 'get', {'config': 'wireless'}), ('uci', 'get', {'config': 'rpcd'}), ('uci', 'set', {'config': 'uniwrt', 'section': 'global', 'values': {'mode': 'dark'}}),
               ('file', 'read', {'path': '/etc/config/wireless'}), ('file', 'exec', {'command': '/bin/ls'}), ('file', 'list', {'path': '/'}),
               ('hostapd.phy0-ap0', 'del_client', {'addr': 'aa:bb:cc:00:00:01'}), ('hostapd.phy0-ap0', 'get_clients', {}),
               ('system', 'board', {}), ('network.interface', 'dump', {}), ('session', 'list', {}), ('session', 'grant', {}),
               ('unisense.ap', 'pair', {}), ('unisense.ap', 'unpair', {}), ('unisense.ap', 'known', {}), ('unisense.ap', 'info', {})]
    allowed = ['%s.%s' % (o, m) for o, m, a in refused if rpc(sid, o, m, a)[0] == 0]
    check('everything else is refused (%d calls)' % len(refused), not allowed, allowed)
    anon = [m for m in ('status', 'names', 'pair', 'unpair', 'known', 'info') if rpc(NOBODY, 'unisense.ap', m)[0] == 0]
    check('nothing without signing in', not anon, anon)
    check('the Wi-Fi password is in none of its answers', not any(PSK in x for x in REPLIES))

    # ---- a new code, then disconnecting
    code2 = decode(local('pair')['code'])
    check('a new code ends the old key', code2['k'] != code['k'] and sign_in(code['k']) is None and bool(sign_in(code2['k'])))
    d = rpc(sid, 'unisense.ap', 'status')[1]
    check('and the old key\'s open session', d and d.get('error') == 'not-paired', d)
    check('one account, not two', open(T + '/config/rpcd').read().count("config login") == 2)
    sid2 = sign_in(code2['k'])
    check('the new key works', rpc(sid2, 'unisense.ap', 'status')[1].get('host') == 'Upstairs AP')
    rpc(sid2, 'unisense.ap', 'names', {'sig': 'ab', 'names': {'aa:bb:cc:00:00:01': ['TV', '']}})
    check('disconnect', local('unpair').get('ok') is True)
    conf = open(T + '/config/rpcd').read()
    check('the account is gone', 'unisense' not in conf and "option username 'root'" in conf and sign_in(code2['k']) is None, conf)
    check('its open session gets nothing', rpc(sid2, 'unisense.ap', 'status')[1].get('error') == 'not-paired')
    check('the names are gone', local('known')['names'] == {} and not os.path.exists('/tmp/unisense/names.json'))

    managing()

    # ---- UniSense's own client, first without and then with UniWRT on the router
    if len(sys.argv) > 2:
        managed_by_unisense(sys.argv[2])
        with_unisense(sys.argv[2])
        ver = '/usr/share/ucode/luci/template/themes/uniwrt'
        os.makedirs('/usr/share/ucode', exist_ok=True)
        subprocess.check_call(['mount', '-t', 'tmpfs', 'tmpfs', '/usr/share/ucode'])
        os.makedirs(ver)
        shutil.copy(os.path.join(PKG, '../../../../ucode/template/themes/uniwrt/version'), ver + '/version')
        with_unisense(sys.argv[2])
        subprocess.check_call(['umount', '/usr/share/ucode'])

    # ---- a guest network, with real packets
    if ROOT and os.environ.get('ONLY') != 'core':        # (ONLY=guests runs these)
        guests()
        smart_home()

    # ---- when something is missing
    good = open(T + '/uhttpd').read()
    with open(T + '/uhttpd', 'w') as f:
        f.write('#!/bin/sh\nexit 1\n')
    d = local('pair')
    check('no hash, no account (an empty one would let anyone in)', d.get('error') == 'no-hash' and 'unisense' not in open(T + '/config/rpcd').read(), d)
    with open(T + '/uhttpd', 'w') as f:
        f.write(good)
    shutil.copy(T + '/crt.pem', T + '/crt')
    d = decode(local('pair')['code'])
    check('a PEM certificate gives the same fingerprint', d['f'] == code['f'], d)
    sh('uci', 'delete', 'uhttpd.main.listen_https')
    sh('uci', 'commit', 'uhttpd')
    d = local('pair')
    check('without HTTPS the code says so', d['tls'] is False and decode(d['code'])['u'].startswith('http://192.168.1.2:18080') and decode(d['code'])['f'] == '', d)
    sh('uci', 'delete', 'uhttpd.main.ubus_prefix')
    sh('uci', 'commit', 'uhttpd')
    check('without /ubus it explains instead of failing', local('pair').get('error') == 'no-ubus')
    STATE['bss']['phy0-ap0']['clients'] = {'aa:bb:%02x:%02x:00:02' % (i >> 8, i & 255): sta(-50, 1, 1) for i in range(600)}
    write_state()
    t = time.time()
    s = local('status')
    check('a very busy access point: capped, and quick (%.0f ms)' % ((time.time() - t) * 1000), len(s['stations']) == 512 and time.time() - t < 3)
    STATE['bss']['phy0-ap0']['clients'] = {}
    # ---- a Wi-Fi daemon that hangs: SIGSTOP the stand-in, as good as never answering
    ROUTER.send_signal(19)
    t = time.time()
    s = local('status')
    took = time.time() - t
    ROUTER.send_signal(18)
    check('nothing answers: rpcd is held up for a few seconds at most (%.1f s)' % took, took < 9 and s.get('stations', []) == [], s)
    time.sleep(0.5)
    write_state()

    # ---- unisense-connect.sh: a router without UniWRT
    local('unpair')
    script = T + '/unisense-connect.sh'
    subprocess.check_call(['sh', HERE + '/../../scripts/make-connect.sh', script], stdout=subprocess.DEVNULL)
    share = PREFIX + '/share/rpcd'
    os.makedirs(T + '/r/usr/share')
    os.makedirs(T + '/r/usr/lib/rpcd')
    os.symlink(share, T + '/r/usr/share/rpcd')
    os.makedirs(T + '/init.d')
    with open(T + '/init.d/rpcd', 'w') as f:
        f.write('#!/bin/sh\nkill -HUP $(cat %s/rpcd.pid)\n' % T)
    os.chmod(T + '/init.d/rpcd', 0o755)
    os.makedirs('/etc/init.d', exist_ok=True)
    subprocess.check_call(['mount', '--bind', T + '/init.d', '/etc/init.d'])
    with open(T + '/jsonfilter', 'w') as f:              # OpenWrt's jsonfilter, for "@.key"
        f.write('#!%s\nimport json, sys\nv = json.load(sys.stdin).get(sys.argv[2][2:])\n'
                'print("true" if v is True else "false" if v is False else v) if v is not None else sys.exit(1)\n' % sys.executable)
    os.chmod(T + '/jsonfilter', 0o755)
    ENV.update(UNISENSE_ROOT=T + '/r', PATH=T + ':' + ENV['PATH'])
    os.unlink(share + '/ucode/unisense-ap')
    os.unlink(share + '/acl.d/unisense-ap.json')
    sh('/etc/init.d/rpcd', 'reload')
    time.sleep(1)
    check('(the router starts without the helper)', 'unisense.ap' not in sh('ubus', 'list').stdout)
    r = sh('sh', script)
    check('a missing package is named', r.returncode == 1 and 'rpcd-mod-ucode' in r.stderr and 'unisense.ap' not in sh('ubus', 'list').stdout, r)
    open(T + '/r/usr/lib/rpcd/ucode.so', 'w').close()
    open(T + '/r/usr/lib/uhttpd_ubus.so', 'w').close()
    sh('uci', 'set', 'uhttpd.main.ubus_prefix=/ubus')
    sh('uci', 'commit', 'uhttpd')
    r = sh('sh', script)
    line = [x for x in r.stdout.splitlines() if x.startswith('USAP1.')]
    check('the script connects a plain OpenWrt router, to look only while it has no HTTPS', r.returncode == 0 and len(line) == 1 and 'only look, not manage' in r.stdout and 'luci-ssl' in r.stdout and
          local('info')['manage'] is False, r)
    sh('uci', 'add_list', 'uhttpd.main.listen_https=0.0.0.0:%d' % HTTPS)
    sh('uci', 'commit', 'uhttpd')
    r = sh('sh', script)
    check('with HTTPS UniSense may manage it', r.returncode == 0 and local('info')['manage'] is True and 'may manage' in r.stdout, r)
    r = sh('sh', script, '--look')
    line = [x for x in r.stdout.splitlines() if x.startswith('USAP1.')]
    check('--look: it may not', r.returncode == 0 and len(line) == 1 and local('info')['manage'] is False and 'only look' in r.stdout, r)
    check('an unknown option changes nothing', sh('sh', script, '--manage').returncode == 1 and bool(sign_in(decode(line[0])['k'])))
    sid = sign_in(decode(line[0])['k'])
    d = rpc(sid, 'unisense.ap', 'status')[1]
    check('its code works, and says there is no UniWRT', d.get('host') == 'Upstairs AP' and d.get('uniwrt') is None, d)
    check('both files are the package\'s own', open(share + '/ucode/unisense-ap').read() == open(PKG + '/ucode/unisense-ap').read() and
          json.load(open(share + '/acl.d/unisense-ap.json')) == json.load(open(PKG + '/acl.d/unisense-ap.json')))
    check('it survives a firmware upgrade', open(T + '/r/lib/upgrade/keep.d/unisense-ap').read().split() ==
          ['/usr/share/rpcd/ucode/unisense-ap', '/usr/share/rpcd/acl.d/unisense-ap.json', '/etc/init.d/unisense-guest', '/etc/rc.d/S19unisense-guest', '/etc/rc.d/K91unisense-guest',
           '/usr/share/nftables.d/chain-pre/input/unisense-guest.nft', '/usr/share/nftables.d/chain-pre/forward/unisense-guest.nft', '/lib/upgrade/keep.d/unisense-ap'])
    top = os.path.join(PKG, '..', '..', '..')
    check('with the guest network\'s service and rules, the package\'s own', all(open(T + '/r' + f).read() == open(top + f).read() for f in (
          '/etc/init.d/unisense-guest', '/usr/share/nftables.d/chain-pre/input/unisense-guest.nft', '/usr/share/nftables.d/chain-pre/forward/unisense-guest.nft')) and
          os.access(T + '/r/etc/init.d/unisense-guest', os.X_OK))
    r = sh('sh', script, '--remove')
    check('--remove takes everything away', r.returncode == 0 and 'unisense' not in open(T + '/config/rpcd').read() and 'unisense.ap' not in sh('ubus', 'list').stdout and
          not os.path.exists(share + '/ucode/unisense-ap') and not os.path.exists(T + '/r/lib/upgrade/keep.d/unisense-ap') and
          not os.path.exists(T + '/r/etc/init.d/unisense-guest') and not os.path.exists(T + '/r/usr/share/nftables.d/chain-pre/forward/unisense-guest.nft'), r)
    log = open(T + '/log').read()
    check('no script errors', 'exception' not in log.lower() and 'error' not in log.lower(), log[-1500:])


try:
    main()
finally:
    for p in reversed(procs):
        p.kill()
        p.wait()
    shutil.rmtree('/tmp/unisense', ignore_errors=True)
    for f in ('/var/run/fw4.state', '/var/run/fw4.lock'):
        if os.path.exists(f):
            os.unlink(f)
    subprocess.call(['umount', '/etc/config'])
    subprocess.call(['umount', '/etc/init.d'], stderr=subprocess.DEVNULL)
    shutil.rmtree(T, ignore_errors=True)
print('%d passed, %d failed' % (npass, len(fails)))
sys.exit(1 if fails else 0)
