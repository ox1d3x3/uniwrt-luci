#!/usr/bin/env python3
"""
make-geo.py OUT.bin.gz [CSV.gz]

Builds the Traffic Map's country database (UniWRT Full) from DB-IP's
"IP to Country Lite" (CC BY 4.0, https://db-ip.com). Without CSV.gz it
downloads this month's file (or last month's, until the new one is out).

The browser downloads the result once, unpacks it and looks addresses up
itself, so the router only stores and serves it. Format, big-endian:

  "UGEO" u8 version=1  "YYYY-MM"  u8 ncc  ncc x 2-letter codes  (pad to 4)
  u32 n4  u32 n6
  n4 x u32 first address of a range      n4 x u8 country index  (pad to 4)
  n6 x (u32,u32) first 64 bits of range  n6 x u8 country index

Country index 0 means "not located". A range runs to the next start.
Neighbouring ranges of the same country are merged; IPv6 is kept to /64
precision, which is finer than any country boundary in the data.
"""
import csv, datetime, gzip, io, ipaddress, os, struct, sys, urllib.request

URL = 'https://download.db-ip.com/free/dbip-country-lite-{}.csv.gz'


def months():
    d = datetime.date.today().replace(day=1)
    yield d.strftime('%Y-%m')
    yield (d - datetime.timedelta(days=1)).strftime('%Y-%m')


def fetch():
    for m in months():
        try:
            req = urllib.request.Request(URL.format(m), headers={'User-Agent': 'uniwrt-build'})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            print('downloaded DB-IP country lite %s (%d KB)' % (m, len(data) // 1024), file=sys.stderr)
            return m, data
        except Exception as e:
            print('DB-IP %s: %s' % (m, e), file=sys.stderr)
    sys.exit('make-geo: could not download the DB-IP database')


def ranges(rows, v6):
    """sorted (first address, country) list covering the whole address space;
    uncovered stretches get '' (not located), neighbours of one country merge"""
    top = 1 << (64 if v6 else 32)
    out, nxt = [], 0          # nxt: first address not covered yet
    for a, b, cc in rows:
        s, e = (a >> 64, b >> 64) if v6 else (a, b)
        if e < nxt:
            continue          # already covered (IPv6 truncated to /64)
        s = max(s, nxt)
        if s > nxt:
            out.append((nxt, ''))
        out.append((s, cc))
        nxt = e + 1
    if nxt < top:
        out.append((nxt, ''))
    merged = []
    for s, cc in out:
        if not merged or merged[-1][1] != cc:
            merged.append((s, cc))
    return merged or [(0, '')]


def build(month, csv_bytes):
    v4, v6 = [], []
    with gzip.open(io.BytesIO(csv_bytes), 'rt', newline='') as f:
        for row in csv.reader(f):
            if len(row) < 3:
                continue
            a, b = ipaddress.ip_address(row[0]), ipaddress.ip_address(row[1])
            cc = row[2].strip().upper()
            if cc in ('ZZ', ''):
                cc = ''
            (v6 if a.version == 6 else v4).append((int(a), int(b), cc))
    v4.sort(); v6.sort()
    r4, r6 = ranges(v4, False), ranges(v6, True)
    ccs = [''] + sorted({cc for _, cc in r4 + r6 if cc})
    if len(ccs) > 255:
        sys.exit('make-geo: too many country codes')
    idx = {cc: i for i, cc in enumerate(ccs)}

    out = io.BytesIO()
    out.write(b'UGEO' + bytes([1]) + month.encode()[:7].ljust(7, b'-') + bytes([len(ccs) - 1]))
    for cc in ccs[1:]:
        out.write(cc.encode()[:2].ljust(2, b'?'))
    out.write(b'\0' * (-out.tell() % 4))
    out.write(struct.pack('>II', len(r4), len(r6)))
    out.write(b''.join(struct.pack('>I', s) for s, _ in r4))
    out.write(bytes(idx[cc] for _, cc in r4))
    out.write(b'\0' * (-out.tell() % 4))
    out.write(b''.join(struct.pack('>II', s >> 32, s & 0xffffffff) for s, _ in r6))
    out.write(bytes(idx[cc] for _, cc in r6))
    return out.getvalue(), len(r4), len(r6), len(ccs) - 1


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    if len(sys.argv) > 2:
        month = os.environ.get('GEO_MONTH', datetime.date.today().strftime('%Y-%m'))
        data = open(sys.argv[2], 'rb').read()
    else:
        month, data = fetch()
    blob, n4, n6, ncc = build(month, data)
    os.makedirs(os.path.dirname(os.path.abspath(sys.argv[1])), exist_ok=True)
    with open(sys.argv[1], 'wb') as f:
        f.write(gzip.compress(blob, 9, mtime=0))
    print('geo %s: %d IPv4 + %d IPv6 ranges, %d countries, %d KB (%d KB packed)' % (
        month, n4, n6, ncc, len(blob) // 1024, os.path.getsize(sys.argv[1]) // 1024), file=sys.stderr)


if __name__ == '__main__':
    main()
