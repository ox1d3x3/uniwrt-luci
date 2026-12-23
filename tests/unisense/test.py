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
PSK = 'planted-wifi-password-4711'
ENV = dict(os.environ, LD_LIBRARY_PATH=PREFIX + '/lib', PATH=PREFIX + '/bin:' + PREFIX + '/sbin:' + os.environ['PATH'],
           UNISENSE_UHTTPD=T + '/uhttpd', UNISENSE_UHTTPD_UBUS=PREFIX + '/lib/uhttpd_ubus.so',
           UNISENSE_TLS_LIB=PREFIX + '/lib/libustream-ssl.so', ROUTER_STATE=T + '/state.json')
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
                bytes={'rx': rx, 'tx': tx}, airtime={'rx': 1, 'tx': 1}, packets={'rx': 1, 'tx': 1}, rate={'rx': 866700, 'tx': 1200900}, signal=signal)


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
        'phy1-ap0': bss('Home', 5180, 36, {'AA:BB:CC:00:00:03': sta(-48, 5000000000, 7000000000)}),
        'phy2-ap0': bss('Café 6E <b>', 5975, 5, {}),
    }}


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
        f.write("config wifi-iface 'default_radio0'\n\toption ssid 'Home'\n\toption encryption 'sae-mixed'\n\toption key '%s'\n" % PSK)
    with open(T + '/config/uhttpd', 'w') as f:
        f.write("config uhttpd 'main'\n\tlist listen_http '0.0.0.0:%d'\n\tlist listen_https '0.0.0.0:%d'\n\toption cert '%s/crt'\n\toption key '%s/key'\n"
                "\toption ubus_prefix '/ubus'\n" % (HTTP, HTTPS, T, T))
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


def web(tls):
    return start('uhttpd', '-f', '-h', T + '/www', '-u', '/ubus', '-p', '0.0.0.0:%d' % HTTP, *tls)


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


def main():
    print('OpenWrt %s' % open(PREFIX + '/release').read().strip() if os.path.exists(PREFIX + '/release') else PREFIX)
    setup()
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
    check('nothing else was changed', sorted(os.listdir(T + '/config')) == ['rpcd', 'uhttpd', 'wireless'])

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
    check('signal, rates and 64-bit byte counts', st['aa:bb:cc:00:00:03'][1:] == ['phy1-ap0', -48, 866700, 1200900, 5000000000, 7000000000], st)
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
          sorted(os.listdir(T + '/config')) == ['rpcd', 'uhttpd', 'wireless'])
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

    # ---- UniSense's own client, first without and then with UniWRT on the router
    if len(sys.argv) > 2:
        with_unisense(sys.argv[2])
        ver = '/usr/share/ucode/luci/template/themes/uniwrt'
        os.makedirs('/usr/share/ucode', exist_ok=True)
        subprocess.check_call(['mount', '-t', 'tmpfs', 'tmpfs', '/usr/share/ucode'])
        os.makedirs(ver)
        shutil.copy(os.path.join(PKG, '../../../../ucode/template/themes/uniwrt/version'), ver + '/version')
        with_unisense(sys.argv[2])
        subprocess.check_call(['umount', '/usr/share/ucode'])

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
    check('the script connects a plain OpenWrt router', r.returncode == 0 and len(line) == 1 and 'no HTTPS' in r.stdout, r)
    sid = sign_in(decode(line[0])['k'])
    d = rpc(sid, 'unisense.ap', 'status')[1]
    check('its code works, and says there is no UniWRT', d.get('host') == 'Upstairs AP' and d.get('uniwrt') is None, d)
    check('both files are the package\'s own', open(share + '/ucode/unisense-ap').read() == open(PKG + '/ucode/unisense-ap').read() and
          json.load(open(share + '/acl.d/unisense-ap.json')) == json.load(open(PKG + '/acl.d/unisense-ap.json')))
    check('it survives a firmware upgrade', open(T + '/r/lib/upgrade/keep.d/unisense-ap').read().split() ==
          ['/usr/share/rpcd/ucode/unisense-ap', '/usr/share/rpcd/acl.d/unisense-ap.json', '/lib/upgrade/keep.d/unisense-ap'])
    r = sh('sh', script, '--remove')
    check('--remove takes everything away', r.returncode == 0 and 'unisense' not in open(T + '/config/rpcd').read() and 'unisense.ap' not in sh('ubus', 'list').stdout and
          not os.path.exists(share + '/ucode/unisense-ap') and not os.path.exists(T + '/r/lib/upgrade/keep.d/unisense-ap'), r)
    log = open(T + '/log').read()
    check('no script errors', 'exception' not in log.lower() and 'error' not in log.lower(), log[-1500:])


try:
    main()
finally:
    for p in reversed(procs):
        p.kill()
        p.wait()
    shutil.rmtree('/tmp/unisense', ignore_errors=True)
    subprocess.call(['umount', '/etc/config'])
    subprocess.call(['umount', '/etc/init.d'], stderr=subprocess.DEVNULL)
    shutil.rmtree(T, ignore_errors=True)
print('%d passed, %d failed' % (npass, len(fails)))
sys.exit(1 if fails else 0)
