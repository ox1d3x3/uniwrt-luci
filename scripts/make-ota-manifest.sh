#!/bin/sh
#
# make-ota-manifest.sh <version> <release-dir> <out.txt>
#
# Writes uniwrt-ota.txt, the small text file the update button reads:
# version, supported OpenWrt releases, unpacked sizes and the headlines of
# .github/release-notes/<version>.md. Run before SHA256SUMS is made.
#
set -eu
VER="$1"; DIR="$2"; OUT="$3"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT

size() { ( cd "$W/root" && find . -type f -exec wc -c {} + | awk '$2 != "total" { s += int(($1 + 4095) / 4096) * 4 } END { print s }' ); }
mkdir "$W/root"
tar -xzf "$DIR/luci-theme-uniwrt-standalone.tar.gz" -C "$W/root"; std="$(size)"
tar -xzf "$DIR/luci-theme-uniwrt-full.tar.gz" -C "$W/root"; full="$(size)"

{
	echo "version=$VER"
	grep -E '^(openwrt|min_version|hold)=' "$HERE/.github/ota.conf"
	echo "standard_kb=$std"
	echo "full_kb=$full"
	# the bold lead of every bullet, or the section headings if there are none
	N="$HERE/.github/release-notes/$VER.md"
	if [ -f "$N" ]; then
		sed -n 's/^- \*\*\([^*]*\)\*\*.*/\1/p' "$N" > "$W/n"
		[ -s "$W/n" ] || sed -n 's/^### //p' "$N" | grep -v -i '^upgrading' > "$W/n" || true
		sed -e 's/\[\([^]]*\)\]([^)]*)/\1/g' -e 's/`//g' -e 's/[.:]$//' -e 's/^/note=/' "$W/n" | head -n 8
	fi
} > "$OUT"
