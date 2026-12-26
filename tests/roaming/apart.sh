#!/bin/sh
# The smart-home Wi-Fi's rules on a real OpenWrt (x86, in a virtual machine, made-up radio): at a start, after a power
# cut in the middle of a change, and after a firmware upgrade that comes without UniWRT. After guest.sh, by roaming.yml
P=0; F=0
t() { if eval "$2"; then P=$((P + 1)); echo "  ok  $1"; else F=$((F + 1)); echo "FAIL  $1  $3"; fi; }
till() { n=0; until eval "$1"; do n=$((n + 1)); [ $n -lt "${2:-40}" ] || return 1; sleep 1; done; }
rules() { nft list table bridge unisense_home 2>/dev/null | grep -q 'goto home_out'; }
guests() { [ "$(ubus call unisense.ap diag | jsonfilter -e '@.guest.rate' -e '@.guest.error')" = 0 ] && nft list table inet unisense_guest | grep -q masquerade; }
on_air() { [ -d /sys/class/net/ushome0/brport ] && ubus list hostapd.ushome0 >/dev/null 2>&1; }
SVC=/etc/init.d/unisense-guest; AGAIN=/etc/uci-defaults/01-unisense-apart; BOOT=/etc/uci-defaults/00-unisense-undo

case "$1" in
make)
	cp /root/unisense-guest $SVC; chmod 755 $SVC
	sed 's/^function may_manage(req) {/&\n	return true;/' /root/unisense-ap > /usr/share/rpcd/ucode/unisense-ap
	/etc/init.d/rpcd restart
	$SVC home 1 all; sleep 2
	t "as OpenWrt comes, a module is missing: no rules, and it says which package" '! rules && [ "$(ubus call unisense.ap diag | jsonfilter -e "@.home.error" -e "@.home.need" | tr "\n" " ")" = "rules kmod-nft-bridge " ] && logread | grep -q "needs the package kmod-nft-bridge"' "$(ubus call unisense.ap diag | jsonfilter -e '@.home'; logread | tail -5)"
	if command -v apk >/dev/null; then apk add kmod-nft-bridge; else opkg update; opkg install kmod-nft-bridge; fi >/dev/null 2>&1
	$SVC home 1 all
	t "with it, OpenWrt's own kernel and nft take the rules" 'till rules 10' "$(cat /var/run/unisense-guest/home.*; nft -f "$(ls /var/run/unisense-guest/home.nft.* | head -1)" 2>&1 | head -30)"
	$SVC create - 0
	t "the guest network needs nothing extra" 'till guests' "$(ubus call unisense.ap diag | jsonfilter -e '@.guest'; logread | tail -10)"
	uci set wireless.visitors=wifi-iface; uci set wireless.visitors.device="$(uci get wireless.net1.device)"; uci set wireless.visitors.mode=ap
	uci set wireless.visitors.network=usguest; uci set wireless.visitors.ssid=Visitors; uci set wireless.visitors.encryption=psk2; uci set wireless.visitors.key='only for this test'
	uci set wireless.things=wifi-iface; uci set wireless.things.device="$(uci get wireless.net0.device)"; uci set wireless.things.mode=ap
	uci set wireless.things.network=lan; uci set wireless.things.ifname=ushome0; uci set wireless.things.ssid=Things
	uci set wireless.things.encryption=psk2; uci set wireless.things.key='only for this test'
	uci commit wireless; wifi reload
	t "its Wi-Fi is on the air" 'till on_air' "$(ubus list 'hostapd.*'; logread | tail -20)"
	sysupgrade -l > /tmp/kept
	t "an upgrade keeps its settings, its start and the look at every start" 'grep -qx /etc/config/unisense /tmp/kept && grep -qx /etc/rc.d/S19unisense-guest /tmp/kept && grep -qx $AGAIN /tmp/kept && ! grep -qx $SVC /tmp/kept' "$(cat /tmp/kept)"
	sync ;;
started)
	t "after a restart: the rules stand, and its Wi-Fi is on the air" 'till "rules && on_air" 60' "$(uci show wireless.things; logread | grep -i unisense)"
	t "so does the guest network" 'till guests 60' "$(ubus call unisense.ap diag | jsonfilter -e '@.guest')"
	t "the look at every start stays, and changed nothing" '[ -s $AGAIN ] && [ "$(uci -q get wireless.things.disabled)" != 1 ]' "$(ls -la /etc/uci-defaults)"
	till 'ubus list unisense.ap >/dev/null 2>&1' 20
	rev="$(ubus call unisense.ap wifi | jsonfilter -e '@.rev')"
	r="$(ubus call unisense.ap wifi_set "{\"rev\":\"$rev\",\"ops\":[{\"op\":\"del\",\"id\":\"things\"}]}")"
	t "its Wi-Fi is deleted, not confirmed yet" 'echo "$r" | grep -q token && [ -z "$(uci -q get wireless.things)" ]' "$r"
	r="$(ubus call unisense.ap home '{"on":false}')"
	t "its rules can not be taken away meanwhile" 'echo "$r" | grep -q busy && rules' "$r"
	sleep 4 ;;                    # the power goes now
cut)
	t "after a power cut the Wi-Fi settings from before are back" '[ "$(uci -q get wireless.things.ifname)" = ushome0 ] && [ "$(uci show wireless | grep -c =wifi-iface)" = 4 ] && [ ! -e $BOOT ]' "$(uci show wireless; ls -la /etc/uci-defaults /etc/config)"
	t "with the rules" 'till "rules && on_air" 60' "$(logread | grep -i unisense)"
	t "and the log tells it" 'logread | grep -q "started before a Wi-Fi change was confirmed"' "$(logread | grep -i unisense)"
	sync ;;
upgraded)
	t "a new firmware, without UniWRT" '[ ! -e $SVC ] && [ ! -e /root/unisense-guest ] && [ "$(uci -q get unisense.home)" = home ]' "$(ls -la /etc/init.d /root)"
	t "its Wi-Fi and the one for guests are switched off, the others are not" '[ "$(uci -q get wireless.things.disabled)$(uci -q get wireless.visitors.disabled)" = 11 ] && [ "$(uci -q get wireless.net0.disabled)" != 1 ]' "$(uci show wireless; ls -la /etc/uci-defaults)"
	t "the log says why, and it is looked at again next time" 'logread | grep -q "UniWRT is missing" && [ -s $AGAIN ]' "$(logread | grep -i unisense)" ;;
esac
echo "$1: $P passed, $F failed"
[ $F = 0 ]
