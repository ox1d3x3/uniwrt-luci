#!/usr/bin/env python3
"""
make-makers.py OUT.bin.gz [oui-data.tgz]

Builds the list of device makers (UniWRT Full) from the IEEE's public
registry of hardware addresses (MA-L, MA-M and MA-S), as the npm package
"oui-data" publishes it every few days. Only its data file is read; nothing
of the package is run. Without a file the newest one is downloaded and
checked against the registry's checksum.

The browser downloads the result once, unpacks it and looks addresses up
itself, so the router only stores and serves it. Format, big-endian:

  "UMAK" u8 version=1  "YYYY-MM-DD"
  u32 length of the names, UTF-8, one per line, the most frequent first
  3 x, for prefixes of 6, 7 and 9 hex digits:
     u32 count   u32 length of the steps
     steps: distance from the prefix before, 7 bits a byte, high bit = more
     count x u8 name number (high)   count x u8 name number (low)

A name number of 65535 means: known, but without a maker of its own ("Private",
or a block that the IEEE hands out in smaller parts: look at the longer prefix).
"""
import base64, collections, datetime, gzip, hashlib, io, json, re, struct, sys, tarfile, urllib.request

REG = 'https://registry.npmjs.org/oui-data/latest'
NONE = 65535

# what these companies are called on the box: the start of the registered name, in lower case
BRANDS = [
    ('guangdong oppo', 'OPPO'), ('oneplus', 'OnePlus'), ('vivo mobile', 'vivo'), ('realme', 'realme'), ('xiaomi', 'Xiaomi'), ('beijing xiaomi', 'Xiaomi'),
    ('huawei', 'Huawei'), ('honor device', 'Honor'), ('zte', 'ZTE'), ('samsung', 'Samsung'), ('lg electronics', 'LG'), ('lg innotek', 'LG Innotek'),
    ('sony interactive', 'Sony PlayStation'), ('sony', 'Sony'), ('nintendo', 'Nintendo'), ('microsoft', 'Microsoft'), ('apple', 'Apple'), ('google', 'Google'),
    ('nest labs', 'Google Nest'), ('amazon', 'Amazon'), ('intel corp', 'Intel'), ('dell', 'Dell'), ('hewlett packard enterprise', 'HPE'), ('hewlett packard', 'HP'),
    ('hp inc', 'HP'), ('lenovo', 'Lenovo'), ('asustek', 'ASUS'), ('micro-star', 'MSI'), ('giga-byte', 'Gigabyte'), ('asrock', 'ASRock'),
    ('tp-link', 'TP-Link'), ('tp link', 'TP-Link'), ('d-link', 'D-Link'), ('netgear', 'NETGEAR'), ('ubiquiti', 'Ubiquiti'), ('routerboard', 'MikroTik'), ('mikrotik', 'MikroTik'),
    ('cisco-linksys', 'Linksys'), ('cisco meraki', 'Cisco Meraki'), ('cisco', 'Cisco'), ('avm ', 'AVM (FRITZ!)'), ('avm audiovisuelles', 'AVM (FRITZ!)'),
    ('hangzhou hikvision', 'Hikvision'), ('zhejiang dahua', 'Dahua'), ('hangzhou ezviz', 'EZVIZ'), ('reolink', 'Reolink'), ('zhejiang uniview', 'Uniview'),
    ('axis communications', 'Axis'), ('arlo', 'Arlo'), ('ring llc', 'Ring'), ('wyze', 'Wyze'),
    ('espressif', 'Espressif'), ('tuya', 'Tuya'), ('shelly', 'Shelly'), ('allterco', 'Shelly'), ('signify', 'Philips Hue (Signify)'), ('philips lighting', 'Philips Hue (Signify)'),
    ('sonos', 'Sonos'), ('bose', 'Bose'), ('roku', 'Roku'), ('vizio', 'VIZIO'), ('hisense', 'Hisense'), ('qingdao hisense', 'Hisense'), ('tcl', 'TCL'),
    ('raspberry pi', 'Raspberry Pi'), ('synology', 'Synology'), ('qnap', 'QNAP'), ('western digital', 'Western Digital'),
    ('seiko epson', 'Epson'), ('brother industries', 'Brother'), ('canon', 'Canon'), ('kyocera', 'Kyocera'), ('lexmark', 'Lexmark'),
    ('tesla', 'Tesla'), ('irobot', 'iRobot'), ('beijing roborock', 'Roborock'), ('dreame', 'Dreame'), ('ecovacs', 'Ecovacs'), ('garmin', 'Garmin'), ('fitbit', 'Fitbit'),
    ('motorola mobility', 'Motorola'), ('hmd global', 'Nokia (HMD)'), ('nothing technology', 'Nothing'), ('realtek', 'Realtek'), ('mediatek', 'MediaTek'),
    ('qualcomm', 'Qualcomm'), ('texas instruments', 'Texas Instruments'), ('azurewave', 'AzureWave'), ('liteon', 'Lite-On'), ('hon hai', 'Foxconn'), ('vmware', 'VMware'),
    ('proxmox', 'Proxmox'), ('fn-link', 'FN-Link'), ('shenzhen bilian', 'Bilian'), ('murata', 'Murata'), ('gl technologies', 'GL.iNet'),
]
LEGAL = re.compile(r"""[\s,.;]*(?:\(?\b(?:co|company|corp|corporation|corporate|inc|incorporated|ltd|limited|private|llc|l\.l\.c|gmbh|ag|kg|sa|s\.a|sas|s\.a\.s|srl|s\.r\.l|spa|s\.p\.a|
    bv|b\.v|nv|n\.v|ab|a/s|aps|oy|oyj|plc|pty|pte|pvt|sdn|bhd|kk|k\.k|s\.r\.o|sp\.?\s*z\s*o\.?\s*o|e\.k|as|sl|s\.l|lda|ltda|inh|mbh|jsc|ooo)\b\.?\)?)$""", re.I | re.X)


def clean(name):
    s = re.sub(r'[\x00-\x1f\x7f<>&"]+', ' ', name)
    s = re.sub(r'\s+', ' ', s).strip()
    low = s.lower()
    if low in ('private', 'ieee registration authority', ''):
        return ''
    for start, brand in BRANDS:
        if low.startswith(start) and not (low[len(start):len(start) + 1].isalpha() and start[-1] != ' '):
            return brand
    while True:
        t = LEGAL.sub('', s).rstrip(' ,.;&-(')
        if not t or t == s:
            break
        s = t
    s = re.sub(r'\s*,(?=\S)', ', ', s)
    # SHOUTED NAMES: the words, not the short ones, which are often initials
    if s.upper() == s and len(s) > 5:
        s = re.sub(r"[A-Z][A-Z']{3,}", lambda m: m.group(0).capitalize(), s)
    if len(s) > 40:
        s = s[:39].rsplit(' ', 1)[0].rstrip(' ,.;&-(') + '…'
    return s


def load(path):
    if path:
        data = open(path, 'rb').read()
    else:
        get = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'uniwrt-build'}), timeout=60).read()
        meta = json.loads(get(REG))
        url, want = meta['dist']['tarball'], meta['dist']['integrity']
        if not url.startswith('https://registry.npmjs.org/oui-data/-/'):
            sys.exit('make-makers: unexpected address of the package')
        data = get(url)
        if want != 'sha512-' + base64.b64encode(hashlib.sha512(data).digest()).decode():
            sys.exit('make-makers: the checksum of the package is wrong')
        print('downloaded oui-data %s (%d KB)' % (meta['version'], len(data) // 1024), file=sys.stderr)
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        return json.load(t.extractfile('package/index.json'))


def varint(n):
    out = bytearray()
    while True:
        out.append((n & 127) | (128 if n > 127 else 0))
        n >>= 7
        if not n:
            return bytes(out)


def build(d, day):
    rows = {6: [], 7: [], 9: []}
    for k, v in d.items():
        if len(k) in rows and re.fullmatch('[0-9A-F]+', k):
            rows[len(k)].append((int(k, 16), clean(str(v).split('\n')[0])))
    if len(rows[6]) < 30000 or len(rows[7]) < 3000 or len(rows[9]) < 3000:
        sys.exit('make-makers: the list is much too short: %s' % {k: len(v) for k, v in rows.items()})
    count = collections.Counter(n for r in rows.values() for _, n in r if n)
    names = [n for n, _ in sorted(count.items(), key=lambda x: (-x[1], x[0]))]
    if len(names) >= NONE:
        sys.exit('make-makers: too many names')
    idx = {n: i for i, n in enumerate(names)}
    text = '\n'.join(names).encode()
    out = b'UMAK' + bytes([1]) + day.encode() + struct.pack('>I', len(text)) + text
    for size in (6, 7, 9):
        r, last, steps, hi, lo = sorted(rows[size]), 0, bytearray(), bytearray(), bytearray()
        for p, n in r:
            steps += varint(p - last)
            last = p
            i = idx.get(n, NONE)
            hi.append(i >> 8)
            lo.append(i & 255)
        out += struct.pack('>II', len(r), len(steps)) + bytes(steps) + bytes(hi) + bytes(lo)
    return out, len(names), sum(len(r) for r in rows.values())


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    raw, n, total = build(load(sys.argv[2] if len(sys.argv) > 2 else None), datetime.date.today().isoformat())
    with open(sys.argv[1], 'wb') as f:
        f.write(gzip.compress(raw, 9, mtime=0))
    print('%s: %d prefixes, %d makers, %d KB (unpacked %d KB)' % (sys.argv[1], total, n, len(gzip.compress(raw, 9, mtime=0)) // 1024, len(raw) // 1024))
