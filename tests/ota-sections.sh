# The update button (uniwrt-ota). Sourced by tests/test-apply.sh, which provides
# the fake router, BusyBox applets, stub downloader and helpers used here.

export FAKE_GH="${T:?}/gh-ota"; NEW=99.0.1
ota() { PATH="$BB" "$BUSYBOX" sh "$UNIWRT_ROOT/usr/libexec/uniwrt-ota" "$@" > "$T/ota.json" 2>"$T/ota.err"; }
jq_() { python3 -c 'import json,sys; s=json.load(open(sys.argv[1])); print(eval(sys.argv[2], {"s": s}))' "$T/ota.json" "$1"; }
is() { local got; got="$(jq_ "$1")"; [ "$got" = "$2" ] || { echo "      $1 = $got (wanted $2)"; return 1; }; }
settle() { local i; for i in $(seq 60); do ota status; [ "$(jq_ 's["checking"] or s.get("run",{}).get("state")=="running"')" = False ] && return 0; sleep .5; done; return 1; }
router() { # openwrt-release — what the safety checks look at
	mkdir -p "$UNIWRT_ROOT/proc"; echo "DISTRIB_RELEASE='$1'" > "$UNIWRT_ROOT/etc/openwrt_release"
	echo "MemAvailable:     120000 kB" > "$UNIWRT_ROOT/proc/meminfo"
	echo "overlayfs:/overlay / overlay rw,noatime 0 0" > "$UNIWRT_ROOT/proc/mounts"
}
RELNO=0
ota_release() { # release v$NEW as CI publishes it, in a fresh fake GitHub
	RELNO=$((RELNO + 1)); export FAKE_GH="${T:?}/gh-ota$RELNO"; local n="${T:?}/n$RELNO"
	mkdir -p "$FAKE_GH/v$NEW" "$n"
	tar xzf "$ARCHIVE" -C "$n"; echo "$NEW" > "$n/usr/share/ucode/luci/template/themes/uniwrt/version"
	echo "new file" > "$n/www/luci-static/uniwrt/new-in-99.txt"
	tar czf "$FAKE_GH/v$NEW/luci-theme-uniwrt-standalone.tar.gz" -C "$n" .
	cp "$ADDON_IN" "$FAKE_GH/v$NEW/luci-theme-uniwrt-full.tar.gz"; cp "$SCRIPT" "$FAKE_GH/v$NEW/uniwrt-apply.sh"
	sh "$HERE/../scripts/make-ota-manifest.sh" "$NEW" "$FAKE_GH/v$NEW" "$FAKE_GH/v$NEW/uniwrt-ota.txt"
	echo 'note=Say "hi" \ <b>x</b>' >> "$FAKE_GH/v$NEW/uniwrt-ota.txt"
	( cd "$FAKE_GH/v$NEW" && sha256sum -- * > SHA256SUMS ); ln -s "v$NEW" "$FAKE_GH/latest"
}
manifest() { sed -i "s/^$1=.*/$1=$2/" "$FAKE_GH/v$NEW/uniwrt-ota.txt"; }
installed_ver() { cat "$UNIWRT_ROOT/usr/share/ucode/luci/template/themes/uniwrt/version"; }
OLD="$(cat "$T/x/usr/share/ucode/luci/template/themes/uniwrt/version")"
FD="$T/ota-full"; mkdir -p "$FD"; cp "$ARCHIVE" "$FD/luci-theme-uniwrt-standalone.tar.gz"; cp "$ADDON_IN" "$FD/luci-theme-uniwrt-full.tar.gz"

SECTION="15. update button: standalone"; echo "== 15. update button: standalone =="
ota_release
for ed in standard full; do
	new_root 15; run --file "$FD/luci-theme-uniwrt-standalone.tar.gz" --$ed; router 24.10.6
	uci_ set luci.main.mediaurlbase=/luci-static/bootstrap; uci_ commit luci; echo "# mine" >> "$UNIWRT_ROOT/etc/config/uniwrt"
	ota status; check "$ed: status alone downloads nothing" [ ! -e "$UNIWRT_ROOT/fetch.log" ]
	ota check; settle
	check "$ed: update offered" is 's["update"], s["latest"], s["type"], s["edition"], s["block"]' "(True, '$NEW', 'standalone', '$ed', [])"
	check "$ed: notes survive quoting" is 's["notes"][-1]' 'Say "hi" \ <b>x</b>'
	n=$(wc -l < "$UNIWRT_ROOT/fetch.log"); ota check; settle
	check "$ed: GitHub is asked once a day" test "$(wc -l < "$UNIWRT_ROOT/fetch.log")" = "$n"
	ota start; settle
	check "$ed: update succeeds" is 's["run"]["state"], s["version"], s["update"], s["edition"]' "('done', '$NEW', False, '$ed')"
	check "$ed: chosen theme and settings untouched" bash -c "[ '$(uciget luci.main.mediaurlbase)' = /luci-static/bootstrap ] && grep -qx '# mine' '$UNIWRT_ROOT/etc/config/uniwrt'"
	check "$ed: files stay readable, nothing left behind" bash -c "[ \"\$(stat -c %a '$UNIWRT_ROOT/$KEEP')\" = 644 ] && [ ! -e '$UNIWRT_ROOT/tmp/uniwrt-ota/work' ] && [ ! -e '$UNIWRT_ROOT/tmp/uniwrt-ota/lock' ]"
	ota start; check "$ed: nothing to do afterwards" test "$(installed_ver)" = "$NEW"
done

SECTION="16. update button: risky updates are rejected"; echo "== 16. update button: risky updates are rejected =="
reject() { # name id
	ota check force; settle; check "$1: rejected" is "[b['id'] for b in s['block']]" "['$2']"
	ota start; settle; check "$1: start refuses, nothing changed" test "$(installed_ver)" = "$OLD"
}
fresh_old() { new_root 16; run --file "$ARCHIVE" --standard; router "${1:-24.10.6}"; ota_release; }
fresh_old 26.05.0;   reject "untested OpenWrt" openwrt
fresh_old SNAPSHOT;  reject "snapshot" openwrt
fresh_old; manifest hold "Needs a manual step"; reject "held back by the author" hold
fresh_old; manifest min_version 50.0.0; reject "too old" too-old
fresh_old; manifest standard_kb 999999999; ota check force; settle
check "too big for the flash: rejected" is '"flash" in [b["id"] for b in s["block"]]' True
fresh_old; echo "MemAvailable: 4000 kB" > "$UNIWRT_ROOT/proc/meminfo"; reject "little memory" ram
fresh_old; echo "overlayfs:/tmp/root / overlay rw 0 0" > "$UNIWRT_ROOT/proc/mounts"; reject "running from RAM" volatile
fresh_old; echo "/dev/root / ext4 ro,noatime 0 0" > "$UNIWRT_ROOT/proc/mounts"; reject "read-only" readonly
fresh_old; mkdir -p "$UNIWRT_ROOT/lib/apk/db"; echo "P:luci-theme-uniwrt" > "$UNIWRT_ROOT/lib/apk/db/installed"; reject "installed twice" mixed
fresh_old; mv "$UNIWRT_ROOT/$KEEP" "$T/keep.moved"; reject "unknown install" unknown
fresh_old; ota check force; settle; manifest hold "Stopped just now"; ota start; settle
check "release stopped after the check: update stops too" is 's["run"]["state"], s["version"]' "('failed', '$OLD')"
fresh_old; echo "exit 0" >> "$FAKE_GH/v$NEW/uniwrt-apply.sh"; ota check force; settle; ota start; settle
check "tampered installer is not run" is 's["run"]["state"], s["version"], "Checksum" in s["run"]["line"]' "('failed', '$OLD', True)"
fresh_old; echo x >> "$FAKE_GH/v$NEW/luci-theme-uniwrt-standalone.tar.gz"; ota check force; settle; ota start; settle
check "damaged archive changes nothing" is 's["run"]["state"], s["version"]' "('failed', '$OLD')"
fresh_old; mv "$FAKE_GH/v$NEW/uniwrt-ota.txt" "$FAKE_GH/gone"; ota check force; settle
check "no answer from GitHub is reported" is 's["update"], s["error"] != ""' "(False, True)"
fresh_old; printf '<html>login</html>\n' > "$FAKE_GH/v$NEW/uniwrt-ota.txt"; ota check force; settle
check "a captive portal's page is not taken for a release" is 's["latest"], s["error"] != ""' "('', True)"

SECTION="17. failed copy puts the old version back"; echo "== 17. failed copy puts the old version back =="
fresh_old; ota check force; settle
mv "$BB/mv" "$BB/mv.real"
cat > "$BB/mv" <<EOF
#!/bin/sh
case "\$*" in */themes/uniwrt/version) [ -e "\$UNIWRT_ROOT/broken" ] || { touch "\$UNIWRT_ROOT/broken"; exit 1; } ;; esac
exec "$BUSYBOX" mv "\$@"
EOF
chmod +x "$BB/mv"
ota start; settle
check "update fails and says the old version is back" is 's["run"]["state"], s["version"], "put back" in s["run"]["line"]' "('failed', '$OLD', True)"
check "every old file is as it was" bash -c "for f in $(echo $FILES | tr '\n' ' '); do [ \$f = /etc/config/uniwrt ] || cmp -s \"$T/x\$f\" \"$UNIWRT_ROOT\$f\" || exit 1; done"
check "no new files left" bash -c "[ ! -e '$UNIWRT_ROOT/www/luci-static/uniwrt/new-in-99.txt' ] && ! find '$UNIWRT_ROOT' -name '*.uniwrt-new' | grep -q ."
check "LuCI stays on UniWRT" [ "$(uciget luci.main.mediaurlbase)" = /luci-static/uniwrt ]
mv -f "$BB/mv.real" "$BB/mv"
ota start; settle; check "trying again works" is 's["run"]["state"], s["version"]' "('done', '$NEW')"

SECTION="19. nightly check and OpenWrt versions"; echo "== 19. nightly check and OpenWrt versions =="
export FAKE_OW="$T/ow"; mkdir -p "$FAKE_OW/releases/24.10.8/targets/mediatek/mt7622" "$FAKE_OW/releases/25.12.6/targets/mediatek/mt7622"
printf '{"stable_version": "25.12.6", "oldstable_version": "24.10.8", "upcoming_version": "26.05.0-rc1", "versions_list": ["26.05.0-rc1", "25.12.6", "24.10.8", "23.05.6"]}' > "$FAKE_OW/.versions.json"
printf '{"profiles":{"xiaomi_redmi-router-ax6s":{"supported_devices":["xiaomi,redmi-router-ax6s"]}}}' | tee "$FAKE_OW/releases/24.10.8/targets/mediatek/mt7622/profiles.json" > "$FAKE_OW/releases/25.12.6/targets/mediatek/mt7622/profiles.json"
ow_root() { # release [board]
	fresh_old "$1"; echo "DISTRIB_TARGET='mediatek/mt7622'" >> "$UNIWRT_ROOT/etc/openwrt_release"
	mkdir -p "$UNIWRT_ROOT/tmp/sysinfo"; echo "${2:-xiaomi,redmi-router-ax6s}" > "$UNIWRT_ROOT/tmp/sysinfo/board_name"
}
fw() { is 's["fw"]["latest"], s["fw"]["kind"], [b["id"] for b in s["fw"]["block"]]' "$1"; }
CT=etc/crontabs/root
ow_root 25.12.5
check "installer adds the 12 am check" bash -c "grep -qx '0 0 \* \* \* /usr/libexec/uniwrt-ota daily' '$UNIWRT_ROOT/$CT'"
printf '5 4 * * * /bin/mine' > "$UNIWRT_ROOT/$CT"; run --file "$ARCHIVE" --standard; run --file "$ARCHIVE" --standard
check "own cron jobs kept, line added once" bash -c "grep -qx '5 4 \* \* \* /bin/mine' '$UNIWRT_ROOT/$CT' && [ \$(grep -c 'uniwrt-ota daily' '$UNIWRT_ROOT/$CT') = 1 ]"
ota daily; ota status
check "nightly check finds both updates" is 's["latest"], s["fw"]["latest"], s["cron"], s["checked"] > 0' "('$NEW', '25.12.6', True, True)"
check "maintenance release, no objections" fw "('25.12.6', 'service', [])"
n=$(wc -l < "$UNIWRT_ROOT/fetch.log"); ota check; settle
check "opening LuCI afterwards asks nobody again" test "$(wc -l < "$UNIWRT_ROOT/fetch.log")" = "$n"
uci_ set uniwrt.global=global; uci_ set uniwrt.global.ota_check=0; uci_ commit uniwrt; ota daily
check "switched off: the nightly check does nothing" test "$(wc -l < "$UNIWRT_ROOT/fetch.log")" = "$n"
run --uninstall
check "uninstall removes only our cron line" bash -c "grep -q /bin/mine '$UNIWRT_ROOT/$CT' && ! grep -q uniwrt '$UNIWRT_ROOT/$CT'"
ow_root 25.12.6; ota check force; settle; check "newest OpenWrt: nothing offered" fw "('', '', [])"
ow_root 24.10.8; ota check force; settle; check "next series offered as such" fw "('25.12.6', 'series', [])"
ow_root 23.05.5; ota check force; settle; check "one series at a time" fw "('24.10.8', 'series', [])"
ow_root 25.12-SNAPSHOT; ota check force; settle; check "snapshot: nothing offered" fw "('', '', [])"
ow_root 25.12.5 acme,unknown; ota check force; settle; check "model without firmware: rejected" fw "('25.12.6', 'service', ['fw-device'])"
ow_root 24.10.8; manifest openwrt "23.05 24.10"; ota check force; settle; check "series UniWRT is not tested with: rejected" fw "('25.12.6', 'series', ['fw-theme'])"
ow_root 25.12.5; mv "$UNIWRT_ROOT/$KEEP" "$T/keep.moved"; mkdir -p "$UNIWRT_ROOT/lib/apk/db"; echo "P:luci-theme-uniwrt" > "$UNIWRT_ROOT/lib/apk/db/installed"
ota check force; settle; check "UniWRT as a package: firmware rejected" fw "('25.12.6', 'service', ['fw-package'])"
ow_root 25.12.5; echo '<html>' > "$T/portal"; FAKE_OW="$T/none"; ota check force; settle
check "openwrt.org unreachable: UniWRT part still works" is 's["latest"], s["error"], s["fw"]["error"] != ""' "('$NEW', '', True)"

SECTION="20. Dev Logs: the router's part of the report"; echo "== 20. Dev Logs: the router's part of the report =="
fresh_old 24.10.6
mkdir -p "$UNIWRT_ROOT/tmp/sysinfo"; echo "Xiaomi Redmi Router AX6S" > "$UNIWRT_ROOT/tmp/sysinfo/model"
echo "1700000000 aa:bb:cc:dd:ee:ff 192.168.1.23 Mahabubs-iPhone.home 01:aa" > "$UNIWRT_ROOT/tmp/dhcp.leases"
: >> "$UNIWRT_ROOT/etc/config/wireless"; : >> "$UNIWRT_ROOT/etc/config/dhcp"     # the real uci only sets into files that exist
uci_ set wireless.r0=wifi-iface; uci_ set wireless.r0.ssid='My/Wi*Fi [5G]'; uci_ set wireless.r0.key='topsecret123'
uci_ set wireless.r1=wifi-iface; uci_ set wireless.r1.ssid="Zed's Place"; uci_ commit wireless
uci_ set dhcp.h0=host; uci_ set dhcp.h0.name='Kitchen-Tablet'; uci_ commit dhcp
# a device renamed on the Network Map: the section is named after its MAC address
uci_ set uniwrt.global=global; uci_ set uniwrt.h_ac3dfa000001=host; uci_ set uniwrt.h_ac3dfa000001.mac='ac:3d:fa:00:00:01'; uci_ set uniwrt.h_ac3dfa000001.name='Garage-Camera'; uci_ commit uniwrt
mkdir -p "$UNIWRT_ROOT/proc/100" "$UNIWRT_ROOT/proc/200" "$UNIWRT_ROOT/proc/12"
printf 'Name:\tuhttpd\nVmSize:\t9000 kB\nVmRSS:\t3100 kB\n' > "$UNIWRT_ROOT/proc/100/status"
printf 'Name:\ttailscaled\nVmSize:\t1356000 kB\nVmRSS:\t48200 kB\n' > "$UNIWRT_ROOT/proc/200/status"
printf 'Name:\tkworker/0:1\n' > "$UNIWRT_ROOT/proc/12/status"
# what a connected UniSense firewall sent, as the helper writes it
mkdir -p "$UNIWRT_ROOT/tmp/unisense"
echo '{ "sig": "ab12", "at": 1, "names": { "aa:bb:cc:00:00:01": [ "Attic \"Big\" Sensor", "192.168.1.50" ], "aa:bb:cc:00:00:02": [ "", "fe80::3" ] } }' > "$UNIWRT_ROOT/tmp/unisense/names.json"
check "test Wi-Fi name is stored" [ "$(uciget wireless.r1.ssid)" = "Zed's Place" ]
for x in logread top; do [ -e "$BB/$x" ] && mv "$BB/$x" "$BB/$x.saved"; done
cat > "$BB/logread" <<'EOF'
#!/bin/sh
echo "Tue Dec 22 10:00:00 2026 daemon.err uhttpd[1]: crash for 192.168.1.23 aa:bb:cc:dd:ee:ff fe80::1234:5678 on My/Wi*Fi [5G] by Mahabubs-iPhone.home"
echo "Tue Dec 22 10:00:00 2026 daemon.err uhttpd[1]: crash on Zed's Place near Kitchen-Tablet and Garage-Camera and Attic \"Big\" Sensor"
echo "Tue Dec 22 10:00:00 2026 daemon.err uhttpd[1]: crash $(printf '%0160d' 0) Kitchen-Tablet"
echo "Tue Dec 22 10:00:01 2026 kern.err kernel: Out of memory: Killed process 12 (dnsmasq)"
echo "Tue Dec 22 10:00:02 2026 daemon.err uhttpd[1]: luci: accepted login on / for root"
echo "Tue Dec 22 10:00:03 2026 daemon.info dnsmasq: query private.example.com"
EOF
cat > "$BB/top" <<'EOF'
#!/bin/sh
echo "CPU:   0% usr"; echo "  PID  PPID USER     STAT   VSZ %VSZ %CPU COMMAND"
echo "  100     1 root     S <  5000   3%  12% /usr/sbin/pppd password hunter2 user me@isp"
echo "   12     2 root     DW       0   0%   1% [kworker/0:1]"
EOF
chmod +x "$BB/logread" "$BB/top"
PATH="$BB" "$BUSYBOX" sh "$UNIWRT_ROOT/usr/libexec/uniwrt-report" > "$T/report"
has() { grep -q -F -- "$1" "$T/report"; }; hasnt() { ! has "$1"; }
check "report names the model and versions" bash -c "grep -q 'model: Xiaomi Redmi Router AX6S' '$T/report' && grep -q 'RELEASE: 24.10.6' '$T/report' && grep -q '\"version\":\"$OLD\"' '$T/report'"
check "busiest programs by name" has "12% pppd"
check "kernel threads too" has "1% [kworker]"
check "memory in use, not reserved, biggest first" [ "$(sed -n '/^\[memory by program\]/{n;p;n;p}' "$T/report" | tr '\n' '|')" = "47.1 MB tailscaled|3.0 MB uhttpd|" ]
check "UniWRT settings are listed" has "uniwrt.global=global"
check "renamed devices are only counted" has "renamed devices: 1"
check "memory problems are included" has "Out of memory"
for x in 192.168.1.23 aa:bb:cc fe80:: Mahabubs-iPhone 'My/Wi*Fi' "Zed's" Kitc Garage Attic ac3dfa topsecret123 hunter2 me@isp private.example accepted; do check "not in the report: $x" hasnt "$x"; done
for x in logread top; do mv -f "$BB/$x" "$T/$x.stub"; [ -e "$BB/$x.saved" ] && mv "$BB/$x.saved" "$BB/$x"; done

SECTION="18. update button: packages"; echo "== 18. update button: packages =="
[ -e "$BB/apk" ] && mv "$BB/apk" "$BB/apk.saved"
cat > "$BB/apk" <<EOF
#!/bin/sh
# prints the plan in $T/plan for --simulate; "installs" by writing the new version
echo "\$*" >> "\$UNIWRT_ROOT/apk.log"
case "\$*" in
  *--simulate*) cat "$T/plan" ;;
  # packages up to 2.1.0 let opkg replace the settings with the new defaults
  "add "*) echo $NEW > "\$UNIWRT_ROOT/usr/share/ucode/luci/template/themes/uniwrt/version"; echo "config global 'global'" > "\$UNIWRT_ROOT/etc/config/uniwrt" ;;
  "info -e "*) grep -qx "P:\$3" "\$UNIWRT_ROOT/lib/apk/db/installed" ;;
esac
EOF
chmod +x "$BB/apk"
pkg_root() {
	new_root 18; mv "$BB/apk" "$BB/apk.off"; run --file "$FD/luci-theme-uniwrt-standalone.tar.gz" --full; mv "$BB/apk.off" "$BB/apk"
	mv "$UNIWRT_ROOT/$KEEP" "$T/keep.moved"; router 25.12.6
	mkdir -p "$UNIWRT_ROOT/lib/apk/db"; printf 'P:luci-theme-uniwrt\n\nP:luci-theme-uniwrt-full\n\nP:luci-i18n-uniwrt-es\n' > "$UNIWRT_ROOT/lib/apk/db/installed"
	ota_release
	( cd "$FAKE_GH/v$NEW" && for f in luci-theme-uniwrt-$NEW-r9.apk luci-theme-uniwrt-full-$NEW-r9.apk luci-i18n-uniwrt-es-0.1.apk luci-i18n-uniwrt-zh-cn-0.1.apk; do echo "$f" > "$f"; done; sha256sum -- * > "$T/sums"; cp "$T/sums" SHA256SUMS )
	printf '%s\n' "(1/2) Upgrading luci-theme-uniwrt ($OLD-r1 -> $NEW-r9)" "(2/2) Upgrading luci-theme-uniwrt-full ($OLD-r1 -> $NEW-r9)" "OK: 20 MiB in 150 packages" > "$T/plan"
}
pkg_root; echo "	option accent '#123456'" >> "$UNIWRT_ROOT/etc/config/uniwrt"; ota check force; settle
check "package install recognised" is 's["type"], s["edition"], s["pm"], s["block"]' "('package', 'full', 'apk', [])"
ota start; settle; check "package update succeeds" is 's["run"]["state"], s["version"]' "('done', '$NEW')"
check "package update keeps the settings" grep -q "#123456" "$UNIWRT_ROOT/etc/config/uniwrt"
check "same packages: theme, Full, Spanish; not Chinese" bash -c "l=\$(grep '^add --allow-untrusted \./' '$UNIWRT_ROOT/apk.log'); case \"\$l\" in *zh-cn*) exit 1 ;; *uniwrt-$NEW*uniwrt-full-$NEW*uniwrt-es-*) exit 0 ;; *) exit 1 ;; esac"
pkg_root; echo "(3/3) Purging dnsmasq (2.90-r1)" >> "$T/plan"; ota check force; settle; ota start; settle
check "a plan touching other packages is rejected" is 's["run"]["state"], s["version"], "dnsmasq" in s["run"]["line"]' "('failed', '$OLD', True)"
check "…and apk was never told to install" bash -c "! grep -q '^add --allow-untrusted \./' '$UNIWRT_ROOT/apk.log'"
mv -f "$BB/apk" "$T/apk.stub"; [ -e "$BB/apk.saved" ] && mv "$BB/apk.saved" "$BB/apk"
true
