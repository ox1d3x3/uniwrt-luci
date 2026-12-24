#!/usr/bin/env python3
"""
check-packages.py <package>...

Opens built .ipk / .apk files and makes sure the parts are in there that keep a
user's settings on an update and clean up on removal. A Makefile that defines
them too late builds without any warning, just without them.
"""
import io
import os
import sys
import tarfile
import zlib

NEED = {
    'luci-theme-uniwrt': {
        'conffiles': ['/etc/config/uniwrt'],
        'prerm': ['uniwrt-ota cron off', 'delete rpcd.unisense', 'unisense-guest purge', 'PKG_UPGRADE'],
        'postrm': ['delete luci.themes.UniWRT', 'PKG_UPGRADE'],
        'postinst': ['luci-indexcache'],
    },
    'luci-theme-uniwrt-full': {
        'postinst': ['90-uniwrt-traffic.conf'],
        'postrm': ['rpcd reload'],
    },
}


def parts(path):
    """what the package manager gets besides the files: { name: text }"""
    data = open(path, 'rb').read()
    if data[:4] == b'ADBd':                       # apk: one compressed database, scripts are plain text in it
        whole = zlib.decompressobj(-15).decompress(data[4:]).decode('latin-1')
        listed = '/etc/config/uniwrt' if 'luci-theme-uniwrt.conffiles' in whole else ''
        return dict(dict.fromkeys(('prerm', 'postrm', 'postinst'), whole), conffiles=listed)
    if data[:4] in (b'ADB.', b'ADBc'):
        sys.exit('%s: a kind of apk this check does not know' % path)
    with tarfile.open(fileobj=io.BytesIO(data)) as outer:
        control = outer.extractfile('./control.tar.gz').read()
    out = {}
    with tarfile.open(fileobj=io.BytesIO(control)) as t:
        for m in t.getmembers():
            if m.isfile():
                name = os.path.basename(m.name).replace('-pkg', '')
                out[name] = out.get(name, '') + t.extractfile(m).read().decode()
    return out


bad = seen = 0
for path in sys.argv[1:]:
    base = os.path.basename(path)
    pkg = 'luci-theme-uniwrt-full' if base.startswith('luci-theme-uniwrt-full') else 'luci-theme-uniwrt'
    have, seen = parts(path), seen + 1
    missing = ['%s: %s' % (part, text) for part, texts in NEED[pkg].items() for text in texts if text not in have.get(part, '')]
    bad += bool(missing)
    print('%s  %s%s' % ('FAIL' if missing else 'ok  ', base, ''.join('\n        missing in ' + m for m in missing)))
if not seen:
    sys.exit('no packages given')
sys.exit(1 if bad else 0)
