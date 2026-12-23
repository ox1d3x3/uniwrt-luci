#!/bin/sh
#
# unisense-connect.sh — connects an OpenWrt access point to a UniSense firewall
# (OPNsense), without the UniWRT theme. With UniWRT (2.1.0 or newer) you do not
# need this: use System -> UniWRT Theme -> UniSense firewall.
#
#   sh unisense-connect.sh            install the helper and show a pairing code:
#                                     UniSense can then manage this access point
#   sh unisense-connect.sh --look     the same, but UniSense can only look
#   sh unisense-connect.sh --remove   end the connection and remove the helper
#
# It adds two small files and one account. With --look that account can only tell
# who is connected to the Wi-Fi. Without it, UniSense can also change the Wi-Fi
# networks and radios, block devices and restart this router; that needs HTTPS
# (the package luci-ssl). Run it again with or without --look to change this.
# https://github.com/ox1d3x3/uniwrt-luci — Apache-2.0
#
set -u
R="${UNISENSE_ROOT:-}"
PLUGIN="/usr/share/rpcd/ucode/unisense-ap"
ACL="/usr/share/rpcd/acl.d/unisense-ap.json"
KEEP="/lib/upgrade/keep.d/unisense-ap"
UNIWRT="/usr/share/ucode/luci/template/themes/uniwrt/version"

die() { echo "Error: $*" >&2; exit 1; }
add() { if command -v apk >/dev/null 2>&1; then echo "apk update && apk add $1"; else echo "opkg update && opkg install $1"; fi; }
reload() {
	/etc/init.d/rpcd reload >/dev/null 2>&1 || true
	n=0
	until [ "$(ubus list unisense.ap 2>/dev/null)" = "$1" ]; do
		n=$((n + 1)); [ "$n" -lt 15 ] || return 1; sleep 1
	done
}

[ "$(id -u)" = 0 ] || die "run this as root"
command -v ubus >/dev/null 2>&1 && command -v uci >/dev/null 2>&1 || die "this is not OpenWrt"

if [ "${1:-}" = "--remove" ]; then
	ubus call unisense.ap unpair >/dev/null 2>&1 || true
	if uci -q delete rpcd.unisense; then uci -q commit rpcd; fi
	rm -rf "$R/tmp/unisense"
	if [ -f "$R$KEEP" ]; then
		rm -f "$R$KEEP"
		if [ ! -f "$R$UNIWRT" ]; then rm -f "$R$PLUGIN" "$R$ACL"; reload "" || true; fi
	fi
	echo "Done: this router is no longer connected to UniSense."
	exit 0
fi
manage=true
case "${1:-}" in "") ;; --look) manage=false ;; *) die "unknown option $1 (use --look, --remove, or nothing)" ;; esac

if [ -f "$R$UNIWRT" ] && [ -f "$R$PLUGIN" ]; then
	echo "UniWRT is installed: you can also do this under System -> UniWRT Theme."
else
	[ -f "$R/usr/lib/rpcd/ucode.so" ] || die "the package rpcd-mod-ucode is missing. Run: $(add rpcd-mod-ucode)"
	[ -f "$R/usr/lib/uhttpd_ubus.so" ] || die "the package uhttpd-mod-ubus is missing. Run: $(add uhttpd-mod-ubus)"
	mkdir -p "$R/usr/share/rpcd/ucode" "$R/usr/share/rpcd/acl.d" "$R/lib/upgrade/keep.d"
	cat > "$R$PLUGIN.new" <<'UNISENSE_PLUGIN' && mv -f "$R$PLUGIN.new" "$R$PLUGIN" || die "could not write $PLUGIN (is the flash full?)"
@PLUGIN@
UNISENSE_PLUGIN
	cat > "$R$ACL.new" <<'UNISENSE_ACL' && mv -f "$R$ACL.new" "$R$ACL" || die "could not write $ACL (is the flash full?)"
@ACL@
UNISENSE_ACL
	# kept across firmware upgrades with "Keep settings"
	printf '%s\n' "$PLUGIN" "$ACL" "$KEEP" > "$R$KEEP"
	reload unisense.ap || die "the helper did not start. Look at: logread | grep rpcd"
fi

pair() {
	# right after a reload the old rpcd can still be on the bus, and gone a moment later
	n=0
	until out="$(ubus call unisense.ap pair "{\"manage\":$1}" 2>/dev/null)" && [ -n "$out" ]; do
		n=$((n + 1)); [ "$n" -lt 8 ] || break; sleep 1
	done
	code="$(echo "$out" | jsonfilter -e '@.code' 2>/dev/null)"
}
pair "$manage"
if [ -z "$code" ] && [ "$(echo "$out" | jsonfilter -e '@.error' 2>/dev/null)" = no-tls ]; then
	echo "Note: this router has no HTTPS, so UniSense can only look, not manage it."
	echo "      For managing run: $(add luci-ssl), then this script again."
	manage=false; pair false
fi
if [ -z "$code" ]; then
	case "$(echo "$out" | jsonfilter -e '@.error' 2>/dev/null)" in
		no-ubus) die "LuCI's /ubus address is switched off. Run: $(add uhttpd-mod-ubus)" ;;
		no-uhttpd|no-hash) die "this needs OpenWrt's own web server, uhttpd" ;;
		no-address) die "this router has no IPv4 address UniSense could reach" ;;
		*) die "no pairing code (${out:-no answer})" ;;
	esac
fi
echo
echo "Pairing code, shown only once. In OPNsense open"
echo "Lobby -> Wi-Fi -> Access points and paste it:"
echo
echo "$code"
echo
[ "$(echo "$out" | jsonfilter -e '@.tls' 2>/dev/null)" = true ] || echo "Note: this router has no HTTPS, so UniSense signs in without encryption."
[ "$(echo "$out" | jsonfilter -e '@.ap' 2>/dev/null)" = true ] || echo "Note: this router does its own routing. UniSense can place devices only when it runs as an access point."
if [ "$manage" = true ]; then echo "UniSense may manage this access point. To let it only look: sh $0 --look"; else echo "UniSense may only look at who is connected."; fi
echo "Running this again makes a new code and ends the old one. To undo: sh $0 --remove"
