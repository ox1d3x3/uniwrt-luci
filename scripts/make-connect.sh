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
awk -v plugin="$D/ucode/unisense-ap" -v acl="$D/acl.d/unisense-ap.json" '
	function put(f,   l) { while ((getline l < f) > 0) print l; close(f) }
	$0 == "@PLUGIN@" { put(plugin); next }
	$0 == "@ACL@" { put(acl); next }
	{ print }' scripts/unisense-connect.in.sh > "${1:?usage: $0 <out>}"
grep -q "'unisense.ap': {" "$1" && grep -q '"unisense-ap": {' "$1" || { echo "error: $1 is incomplete" >&2; exit 1; }
sh -n "$1"
echo "Built $(basename "$1"), $(wc -c < "$1" | tr -d ' ') bytes"
