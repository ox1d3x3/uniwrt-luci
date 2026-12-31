#!/bin/sh
#
# make-standalone.sh <package.ipk> <out.tar.gz> [translation-package.ipk ...]
# make-standalone.sh --addon <luci-theme-uniwrt-full.ipk> <out.tar.gz>
#
# --addon cuts the Full edition add-on, which uniwrt-apply.sh --full unpacks
# on top of the standalone archive.
#
# Cuts the standalone archive used by `uniwrt-apply.sh` out of a built .ipk,
# so standalone installs get exactly the files the package ships (minified JS,
# cache-busted templates and all). Used by CI; safe to run locally.
#
set -eu

ADDON=0
[ "${1:-}" = --addon ] && { ADDON=1; shift; }

IPK="${1:?usage: $0 <package.ipk> <out.tar.gz> [translation-package.ipk ...]}"
OUT="${2:?usage: $0 <package.ipk> <out.tar.gz> [translation-package.ipk ...]}"
shift 2

case "$IPK" in /*) ;; *) IPK="$(pwd)/$IPK" ;; esac
case "$OUT" in /*) ;; *) OUT="$(pwd)/$OUT" ;; esac

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

mkdir "$WORK/root"

extract_package() {
	package="$1"
	name="$2"
	pkgdir="$WORK/$name"
	mkdir "$pkgdir"

	# An .ipk is either a gzipped tar (current SDKs) or an ar archive (older ones).
	if tar -tzf "$package" >/dev/null 2>&1; then
		tar -xzf "$package" -C "$pkgdir"
	else
		( cd "$pkgdir" && ar x "$package" )
	fi
	[ -f "$pkgdir/data.tar.gz" ] || { echo "error: $package has no data.tar.gz" >&2; exit 1; }
	tar -xzf "$pkgdir/data.tar.gz" -C "$WORK/root"
}

extract_package "$IPK" theme
n=0
for I18N_IPK in "$@"; do
	[ -n "$I18N_IPK" ] || continue
	case "$I18N_IPK" in /*) ;; *) I18N_IPK="$(pwd)/$I18N_IPK" ;; esac
	n=$((n + 1)); extract_package "$I18N_IPK" "i18n$n"
done

if [ "$ADDON" = 1 ]; then
	[ -s "$WORK/root/www/luci-static/uniwrt/makers.bin.gz" ] || { echo "error: the list of makers is missing" >&2; exit 1; }
	[ -f "$WORK/root/usr/share/rpcd/ucode/uniwrt-traffic" ] || { echo "error: not a luci-theme-uniwrt-full package" >&2; exit 1; }
	VERSION_FILE=""
else
	VERSION_FILE="$WORK/root/usr/share/ucode/luci/template/themes/uniwrt/version"
	[ -f "$VERSION_FILE" ] || { echo "error: not a luci-theme-uniwrt package" >&2; exit 1; }
fi

# Deterministic archive: sorted, root-owned, fixed mtimes.
( cd "$WORK/root" && find . \( -type f -o -type l \) | LC_ALL=C sort > "$WORK/list" )
tar --owner=0 --group=0 --numeric-owner --mtime='@0' \
	-C "$WORK/root" -czf "$OUT" -T "$WORK/list"

if [ -n "$VERSION_FILE" ]; then
	echo "Built $(basename "$OUT") — UniWRT $(tr -d '[:space:]' < "$VERSION_FILE"), $(wc -l < "$WORK/list" | tr -d ' ') files"
else
	echo "Built $(basename "$OUT") — Full edition add-on, $(wc -l < "$WORK/list" | tr -d ' ') files"
fi
