#!/usr/bin/env bash
# dev.sh — check UniWRT and follow CI with as little output as possible.
#
#   scripts/dev.sh check               static QA + installer tests (about a minute)
#   scripts/dev.sh services [release]  the UniSense connection on OpenWrt's own services
#                                      (root; default 25.12.7; about 5 minutes)
#   scripts/dev.sh ci [seconds]        wait for the CI run of HEAD (default 540 s): one line
#                                      when it is green, only the failing lines when it is not
#
# Prints failures and a last line. Everything else goes to $UNIWRT_WORK (default ~/.cache/uniwrt).
set -euo pipefail
cd "$(dirname "$0")/.."
W="${UNIWRT_WORK:-$HOME/.cache/uniwrt}"; mkdir -p "$W"
REPO="${UNIWRT_REPO:-ox1d3x3/uniwrt-luci}"
plain() { sed 's/\x1b\[[0-9;]*m//g'; }

# the archives a release has, made from the working tree
archives() {
	local a="$W/archives"; rm -rf "${a:?}"; mkdir -p "$a/std/www" "$a/std/usr/share/ucode/luci" "$a/full/www"
	cp -a luci-theme-uniwrt/root/. "$a/std/"; cp -a luci-theme-uniwrt/htdocs/. "$a/std/www/"; cp -a luci-theme-uniwrt/ucode/. "$a/std/usr/share/ucode/luci/"
	cp -a luci-theme-uniwrt-full/root/. "$a/full/"; cp -a luci-theme-uniwrt-full/htdocs/. "$a/full/www/"
	# no test reads the country database or the makers here, they only have to be there
	mkdir -p "$a/full/www/luci-static/uniwrt/geo"
	[ -s "$a/full/www/luci-static/uniwrt/geo/geo.bin.gz" ] || echo test | gzip > "$a/full/www/luci-static/uniwrt/geo/geo.bin.gz"
	[ -s "$a/full/www/luci-static/uniwrt/makers.bin.gz" ] || echo test | gzip > "$a/full/www/luci-static/uniwrt/makers.bin.gz"
	( cd "$a/std" && find . -type f | sort > ../l && tar -czf ../luci-theme-uniwrt-standalone.tar.gz -T ../l )
	( cd "$a/full" && find . -type f | sort > ../l && tar -czf ../luci-theme-uniwrt-full.tar.gz -T ../l )
}

check() {
	local bad=0 a="$W/archives"
	bash qa-static.sh > "$W/qa.log" 2>&1 || { bad=1; plain < "$W/qa.log" | grep -A4 -E '^(FAIL|bad)' | head -30 || tail -15 "$W/qa.log"; }
	archives
	bash tests/test-apply.sh "$a/luci-theme-uniwrt-standalone.tar.gz" "$a/luci-theme-uniwrt-full.tar.gz" > "$W/apply.log" 2>&1 || bad=1
	plain < "$W/apply.log" | grep -A3 '^FAIL' | cut -c1-300 | head -30 || true
	echo "check: $([ $bad = 0 ] && echo passed || echo FAILED) (installer $(plain < "$W/apply.log" | grep -o 'passed: .*' | tail -1); logs in $W)"
	return $bad
}

services() {
	local rel="${1:-25.12.7}" p; p="$W/owrt-$rel"
	[ -s "$p/release" ] || bash tests/unisense/build-services.sh "v$rel" "$p" > "$W/services-build.log" 2>&1 || { tail -8 "$W/services-build.log"; return 1; }
	if [ -d "$W/unisense" ]; then git -C "$W/unisense" fetch -q --depth 1 origin && git -C "$W/unisense" reset -q --hard FETCH_HEAD
	else git clone -q --depth 1 https://github.com/ox1d3x3/unisense "$W/unisense"; fi
	local rc=0; python3 tests/unisense/test.py "$p" "$W/unisense" > "$W/services-$rel.log" 2>&1 || rc=$?
	[ $rc = 0 ] || grep -A3 -E '^FAIL|Traceback' "$W/services-$rel.log" | cut -c1-400 | head -30 || true
	echo "services $rel: $(tail -1 "$W/services-$rel.log" | cut -c1-200)"
	return $rc
}

ci() {
	local until=$(( $(date +%s) + ${1:-540} )) sha id="" s=""; sha="$(git rev-parse HEAD)"
	while :; do
		[ -n "$id" ] || id="$(gh api "repos/$REPO/actions/workflows/build.yml/runs?head_sha=$sha" -q '.workflow_runs[0].id // empty' 2>/dev/null || true)"
		[ -z "$id" ] || s="$(gh api "repos/$REPO/actions/runs/$id" -q '.status + " " + (.conclusion // "")' 2>/dev/null || true)"
		case "$s" in completed*) break ;; esac
		[ "$(date +%s)" -lt "$until" ] || { echo "ci: ${sha:0:7} still running${id:+ (run $id)}"; return 2; }
		sleep 15
	done
	if [ "$s" = "completed success" ]; then
		echo "ci: ${sha:0:7} passed; latest release $(gh api "repos/$REPO/releases/latest" -q .tag_name)"; return 0
	fi
	echo "ci: ${sha:0:7} ${s#completed } (run $id)"
	gh api "repos/$REPO/actions/runs/$id/jobs?per_page=50" -q '.jobs[] | select(.conclusion == "failure") | "\(.id) \(.name)"' | while read -r j name; do
		echo "--- $name"
		gh api "repos/$REPO/actions/jobs/$j/logs" 2>/dev/null | plain | cut -c30- | grep -E -A3 '^(FAIL|bad)|##\[error\]|Traceback|[Ee]rror: |ERROR:' | cut -c1-300 | tail -25 || true
	done
	return 1
}

case "${1:-}" in
	check|services|ci) c="$1"; shift; "$c" "$@" ;;
	*) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
