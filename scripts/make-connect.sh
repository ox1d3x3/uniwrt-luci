#!/bin/sh
#
# make-connect.sh <out>
#
# Puts the UniSense helper (the same files the UniWRT package ships) into
# unisense-connect.sh, the one-command connection for OpenWrt without UniWRT.
#
set -eu
cd "$(dirname "$0")/.."
D=luci-theme-uniwrt/root/usr/share/rpcd
G=luci-theme-uniwrt/root/etc/init.d/unisense-guest
N=luci-theme-uniwrt/root/usr/share/nftables.d/chain-pre
cmp -s "$N/input/unisense-guest.nft" "$N/forward/unisense-guest.nft" || { echo "error: the two parts for fw4 differ" >&2; exit 1; }
awk -v plugin="$D/ucode/unisense-ap" -v acl="$D/acl.d/unisense-ap.json" -v guest="$G" -v chain="$N/input/unisense-guest.nft" '
	function put(f,   l) { while ((getline l < f) > 0) print l; close(f) }
	$0 == "@PLUGIN@" { put(plugin); next }
	$0 == "@ACL@" { put(acl); next }
	$0 == "@GUEST@" { put(guest); next }
	$0 == "@CHAIN@" { put(chain); next }
	{ print }' scripts/unisense-connect.in.sh > "${1:?usage: $0 <out>}"
grep -q "'unisense.ap': {" "$1" && grep -q '"unisense-ap": {' "$1" && grep -q 'table inet unisense_guest' "$1" && grep -q 'table bridge unisense_home' "$1" && ! grep -qE '^@[A-Z]+@$' "$1" || { echo "error: $1 is incomplete" >&2; exit 1; }
sh -n "$1"
echo "Built $(basename "$1"), $(wc -c < "$1" | tr -d ' ') bytes"
