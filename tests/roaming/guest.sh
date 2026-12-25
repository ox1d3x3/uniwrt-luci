#!/bin/sh
# Runs on a real OpenWrt (x86, in a virtual machine) with made-up radios (mac80211_hwsim): real hostapd, a real
# wpa_supplicant as the device. Two access points in one: 2.4 and 5 GHz with the same name. Called by .github/workflows/roaming.yml
P=0; F=0
ok() { P=$((P + 1)); echo "  ok  $1"; }
bad() { F=$((F + 1)); echo "FAIL  $1  $2"; }
t() { if eval "$2"; then ok "$1"; else bad "$1" "$3"; fi; }

if [ "$1" = prepare ]; then
	set -e
	if command -v apk >/dev/null; then
		apk update >/dev/null; apk del wpad-basic-mbedtls >/dev/null 2>&1 || true
		apk add "$2" wpa-cli iw kmod-mac80211-hwsim >/dev/null
	else
		opkg update >/dev/null; opkg remove wpad-basic-mbedtls >/dev/null 2>&1 || true
		opkg install "$2" wpa-cli iw kmod-mac80211-hwsim >/dev/null
	fi
	f="$(grep -l mac80211_hwsim /etc/modules.d/*)"
	echo "mac80211_hwsim radios=3" > "$f"
	rm -f /etc/config/wireless
	exit 0
fi
iw phy | grep Wiphy
[ -s /etc/config/wireless ] || wifi config
dev="$(uci show wireless | sed -n 's/^wireless\.\([^.]*\)=wifi-device/\1/p')"
set -- $dev
echo "radios: $*"
for n in $(uci show wireless | sed -n 's/^wireless\.\([^.]*\)=wifi-iface/\1/p'); do uci delete "wireless.$n"; done
i=0
for r in $1 $2; do
	uci set "wireless.$r.disabled=0"; uci set "wireless.$r.country=AU"
	if [ $i = 0 ]; then uci set "wireless.$r.band=2g"; uci set "wireless.$r.channel=6"; uci set "wireless.$r.htmode=HE20"
	else uci set "wireless.$r.band=5g"; uci set "wireless.$r.channel=36"; uci set "wireless.$r.htmode=HE80"; fi
	uci set "wireless.net$i=wifi-iface"; uci set "wireless.net$i.device=$r"; uci set "wireless.net$i.mode=ap"; uci set "wireless.net$i.network=lan"
	uci set "wireless.net$i.ssid=Home & <b>"; uci set "wireless.net$i.encryption=psk2"; uci set "wireless.net$i.key=only for this test"
	i=$((i + 1))
done
uci set "wireless.$3.disabled=1"; uci set "wireless.$3.country=AU"      # 25.12 takes one country for all
uci commit wireless; logger MARK; sleep 1; wifi reload; sleep 15
ubus list 'hostapd.*'
A="$(ubus list 'hostapd.*' | grep ap0 | sed -n 1p)"; B="$(ubus list 'hostapd.*' | grep ap0 | sed -n 2p)"
[ -n "$B" ] || { echo "no two access points"; uci show wireless; logread | sed -n '/MARK/,$p' | cut -c20-150 | grep -iv "dnsmasq\|dropbear" | head -40; exit 1; }
[ "$(ubus call "$A" get_status | jsonfilter -e '@.freq')" -lt 3000 ] || { x="$A"; A="$B"; B="$x"; }

# the device
phy="$(iw phy | sed -n 's/^Wiphy //p' | while read -r p; do iw dev | grep -q "$p-ap0" || echo "$p"; done | head -1)"
echo "the device is $phy"
iw phy "$phy" interface add sta0 type managed; ip link set sta0 up
cat > /tmp/sta.conf <<X
ctrl_interface=/tmp/sta
network={
	ssid="Home & <b>"
	psk="only for this test"
	freq_list=2437
}
X
wpa_supplicant -i sta0 -c /tmp/sta.conf > /tmp/sta.out 2>&1 &
cli() { wpa_cli -p /tmp/sta -i sta0 "$@"; }
sleep 2
(sleep 300 | wpa_cli -p /tmp/sta -i sta0) > /tmp/sta.log 2>&1 &      # what it hears
for i in $(seq 20); do cli status | grep -q COMPLETED && break; sleep 1; done
t "a device is on 2.4 GHz" 'cli status | grep -q "wpa_state=COMPLETED" && cli status | grep -q "freq=2437"' "$(cli status) $(cat /tmp/sta.out)"
gone() { grep -c "CTRL-EVENT-DISCONNECTED" /tmp/sta.log; }
was="$(gone)"
t "without help it can not even ask" 'cli neighbor_rep_request | grep -q FAIL'

# UniSense's helper itself. Only who may call it is left out here: tests/unisense/test.py is about that
sed 's/^function may_manage(req) {/&\n	return true;/' /root/unisense-ap > /usr/share/rpcd/ucode/unisense-ap
/etc/init.d/rpcd restart; sleep 3
roam() { ubus call unisense.ap roam "$1"; }
own="$(roam '{"what":"own"}')"; echo "$own"
a="$(echo "$own" | jsonfilter -e "@.own[@[0]='${A#hostapd.}'][1]")"; b="$(echo "$own" | jsonfilter -e "@.own[@[0]='${B#hostapd.}'][1]")"
ra="$(echo "$own" | jsonfilter -e "@.own[@[0]='${A#hostapd.}'][3]")"; rb="$(echo "$own" | jsonfilter -e "@.own[@[0]='${B#hostapd.}'][3]")"
t "both tell who they are" '[ "$a" = "$(cat /sys/class/net/${A#hostapd.}/address)" ] && [ "$b" = "$(cat /sys/class/net/${B#hostapd.}/address)" ] && [ ${#rb} -ge 26 ]' "$a $b $ra $rb"
r="$(roam "{\"what\":\"set\",\"lists\":{\"${A#hostapd.}\":[[\"$b\",\"$rb\"]],\"${B#hostapd.}\":[[\"$a\",\"$ra\"]]}}")"; echo "$r"
t "told about each other" 'echo "$r" | grep -q "\"n\": 2"' "$r"
ubus call "$A" rrm_nr_list
sleep 3
t "the device stayed connected through all of it" '[ "$(gone)" = "$was" ] && cli status | grep -q COMPLETED'
# a device that comes now is told that it may ask (one that is on asks from its next connection on)
cli disconnect >/dev/null; cli bss_flush 0 >/dev/null; cli reconnect >/dev/null
for i in $(seq 20); do sleep 1; cli status | grep -q COMPLETED && break; done; sleep 1
cli neighbor_rep_request; sleep 2
grep "RRM-NEIGHBOR-REP" /tmp/sta.log
t "it asks, and hears of 5 GHz with this name" 'grep "RRM-NEIGHBOR-REP-RECEIVED" /tmp/sta.log | grep -qi "$b.*chan=36"' "$(ubus call "$A" get_status | jsonfilter -e "@.rrm" -e "@.wnm")"
if ubus -v list "$A" | grep -q bss_transition_request; then
	t "this hostapd has 802.11v too" 'echo "$r" | grep -q "\"trans\": 2"' "$r"
	w() { ubus call "$A" get_status | jsonfilter -e "@.wnm.$1"; }
	t "until now nobody was told to move" '[ "$(w bss_transition_request_tx)" = 0 ]' "$(ubus call "$A" get_status)"
	cli wnm_bss_query 0; sleep 3
	t "and it answers a device that asks where to go" '[ "$(w bss_transition_query_rx)" = 1 ] && [ "$(w bss_transition_request_tx)" = 1 ]' "$(ubus call "$A" get_status | jsonfilter -e "@.wnm")"
fi
r="$(roam '{"what":"off"}')"
t "switched off: the lists are empty" '[ "$(ubus call "$A" rrm_nr_list | jsonfilter -e "@.list[*]" | wc -l)" = 0 ]' "$(ubus call "$A" rrm_nr_list)"
kill %1 %2 2>/dev/null
echo "$P passed, $F failed"
[ $F = 0 ]
