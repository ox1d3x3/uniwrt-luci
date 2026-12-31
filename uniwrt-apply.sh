#!/bin/sh
#
# uniwrt-apply.sh — install, update or remove UniWRT Portal on OpenWrt.
#
#   sh uniwrt-apply.sh               Interactive menu (when run in a terminal);
#                                    otherwise install or update the latest release
#   sh uniwrt-apply.sh --uninstall   Remove a standalone install
#   sh uniwrt-apply.sh --status      Show how UniWRT is installed and check its files
#   sh uniwrt-apply.sh --package     Install the .apk / .ipk package instead
#
# Options for a standalone install:
#   --standard         Standard edition (the default; light on any router)
#   --full             Full edition: Standard plus Traffic Map and device makers
#   --version vX.Y.Z   Install that release instead of the latest
#   --file PATH        Install from a downloaded luci-theme-uniwrt-standalone.tar.gz
#                      (for --full, luci-theme-uniwrt-full.tar.gz must sit beside it)
#   --keep-theme       Update UniWRT's files but leave LuCI on its current theme
#   --ota              Used by the update button in LuCI: never touches any
#                      package other than UniWRT's own
#
# Why "standalone"?
#   Attended Sysupgrade (the LuCI upgrade page and owut) asks OpenWrt's build
#   servers for an image containing every installed *package*. They only know
#   packages from the official feeds, so a manually installed theme package
#   makes the request fail ("Impossible package selection: missing ...").
#
#   A standalone install copies the theme's files into place without
#   registering a package, and lists them in /lib/upgrade/keep.d so sysupgrade
#   carries them into the new firmware when "Keep settings" is on. The upgrade
#   request never mentions UniWRT, and the theme is still there after reboot.
#
# The archive is cut from the same build as the .ipk, so the files are
# byte-identical to the package. Written for BusyBox ash with OpenWrt's
# default applet set.
#
set -eu

REPO="ox1d3x3/uniwrt-luci"
ARCHIVE="luci-theme-uniwrt-standalone.tar.gz"
ADDON="luci-theme-uniwrt-full.tar.gz"
PKG="luci-theme-uniwrt"
LANG_PKGS="luci-i18n-uniwrt-zh-cn luci-i18n-uniwrt-es"
# Removed together with the theme package when switching to standalone.
EXTRA_PKGS="luci-theme-uniwrt-full $LANG_PKGS"

# UNIWRT_ROOT lets the test suite run against a fake root; empty on a router.
R="${UNIWRT_ROOT:-}"
KEEP="/lib/upgrade/keep.d/uniwrt-standalone"
VERSION_FILE="/usr/share/ucode/luci/template/themes/uniwrt/version"
CONFIG="/etc/config/uniwrt"
GUEST="/etc/init.d/unisense-guest"
FULL_MARK="/usr/share/rpcd/ucode/uniwrt-traffic"
SYSCTL_FULL="/etc/sysctl.d/90-uniwrt-traffic.conf"

if [ -t 1 ]; then
	say()  { printf '\033[1;34m[uniwrt]\033[0m %s\n' "$*"; }
	warn() { printf '\033[1;33m[uniwrt]\033[0m %s\n' "$*" >&2; }
	die()  { printf '\033[1;31m[uniwrt]\033[0m %s\n' "$*" >&2; exit 1; }
else
	say()  { printf '[uniwrt] %s\n' "$*"; }
	warn() { printf '[uniwrt] %s\n' "$*" >&2; }
	die()  { printf '[uniwrt] %s\n' "$*" >&2; exit 1; }
fi

usage() { sed -n '3,14p' "$0" 2>/dev/null | sed 's/^# \{0,1\}//'; }

TMP=""
cleanup() { [ -n "$TMP" ] && rm -rf "$TMP"; return 0; }
trap cleanup EXIT
trap 'cleanup; exit 130' INT TERM

# ------------------------------------------------------------------ helpers --

# OpenWrt's BusyBox has no tr character classes, so trim with sed.
read_version() { sed -n '1{s/[[:space:]]//g;p;q;}' "$1" 2>/dev/null; }

installed_version() {
	v="$(read_version "$R$VERSION_FILE")"
	echo "${v:-unknown}"
}

# Is the theme registered in the package database? This reads the same files
# rpcd's packagelist reads — the list Attended Sysupgrade sends to the build
# server — so "not registered" here means "not in the upgrade request".
pkg_in_db() {
	if [ -f "$R/lib/apk/db/installed" ] && grep -q -x "P:${1:-$PKG}" "$R/lib/apk/db/installed"; then
		return 0
	fi
	if [ -f "$R/usr/lib/opkg/status" ] && awk -v p="${1:-$PKG}" '
		/^Package: / { cur = $2 }
		/^Status: / && cur == p && / installed/ { found = 1 }
		END { exit !found }' "$R/usr/lib/opkg/status"; then
		return 0
	fi
	return 1
}

# Either the database files or the package manager saying so is enough: a
# false "not installed" would leave the package in the upgrade request.
pkg_installed() {
	pkg_in_db "${1:-$PKG}" && return 0
	if command -v apk >/dev/null 2>&1; then
		apk info -e "${1:-$PKG}" >/dev/null 2>&1
	elif command -v opkg >/dev/null 2>&1; then
		opkg status "${1:-$PKG}" 2>/dev/null | grep -q '^Status:.* installed'
	else
		return 1
	fi
}

standalone_installed() { [ -f "$R$KEEP" ]; }

# Files recorded in the keep list, minus comments, the config and the list itself.
manifest_files() {
	[ -f "$1" ] || return 0
	sed -e '/^[[:space:]]*$/d' -e '/^#/d' "$1" | grep -v -x -F -e "$CONFIG" -e "$KEEP" || true
}

# Only ever remove directories that belong to the theme (path contains "uniwrt").
dir_is_ours() { case "$1" in *uniwrt*) return 0 ;; *) return 1 ;; esac; }

prune_dirs() { # file — remove the theme's now-empty parent directories
	d="$(dirname "$1")"
	while dir_is_ours "$d" && rmdir "$R$d" 2>/dev/null; do d="$(dirname "$d")"; done
	return 0
}

# Pick the downloader once, before any output is redirected, so a router
# without one gets a visible message. curl comes first when installed: on
# some routers OpenWrt's own uclient-fetch (its "wget") times out against
# github.com while curl works. -T only where this uclient-fetch supports it.
FETCHER=""
pick_fetcher() {
	if command -v curl >/dev/null 2>&1; then FETCHER=curl
	elif command -v uclient-fetch >/dev/null 2>&1; then
		FETCHER=uclient-fetch
		if uclient-fetch --help 2>&1 | grep -q -- '--timeout'; then FETCHER="uclient-fetch -T 20"; fi
	elif command -v wget >/dev/null 2>&1; then FETCHER=wget
	else die "No downloader found (curl, uclient-fetch or wget)."
	fi
}

# One attempt. Status and error lines go to stderr, which the caller keeps
# in a log, so a failure can say why (-q would hide "Connection error").
fetch_once() { # url out
	case "$FETCHER" in
		curl) curl -fsSL --connect-timeout 20 -o "$2" "$1" ;;
		wget) wget -q -O "$2" "$1" ;;
		*)    $FETCHER -O "$2" "$1" ;;
	esac
}

# Up to three attempts: a stalled connection to GitHub usually works on the
# next try, and DNS may hand out a different GitHub address.
fetch() { # url out
	[ -n "$FETCHER" ] || pick_fetcher
	_try=1
	while ! fetch_once "$1" "$2"; do
		[ "$_try" -ge 3 ] && return 1
		_try=$((_try + 1))
		say "Download did not complete — retrying ($_try/3)"
		sleep 2
	done
}

# The downloader's own explanation of the last failure, if it gave one.
fetch_reason() {
	grep -iE 'error|timed out|failed|refused|unreachable|resolve|not found|denied|certificate' "$TMP/fetch.err" 2>/dev/null | tail -n 1
}

verify_sum() { # dir [name] — checks name (default $ARCHIVE) against SHA256SUMS in the same dir
	( cd "$1" && grep "  ${2:-$ARCHIVE}\$" SHA256SUMS > SHA256SUMS.one 2>/dev/null && [ -s SHA256SUMS.one ] \
		&& sha256sum -c SHA256SUMS.one >/dev/null 2>&1 )
}

clear_caches() {
	rm -rf "$R"/tmp/luci-indexcache* "$R"/tmp/luci-modulecache 2>/dev/null || true
	[ -x "$R/etc/init.d/rpcd" ] && "$R/etc/init.d/rpcd" reload >/dev/null 2>&1 || true
	# LuCI versions every script URL with the package database's mtime
	# (luci.js?v=<version>-<pkgs_update_time>), so browsers keep cached theme
	# scripts until it changes. A package install bumps it; a standalone
	# install must do the same or browsers keep running the old theme code.
	for db in "$R/lib/apk/db/installed" "$R/usr/lib/opkg/status"; do
		if [ -f "$db" ]; then touch "$db" 2>/dev/null || true; break; fi
	done
	return 0
}

# A permanent owut "remove" entry for the theme makes owut versions before
# July 2026 fail once the package is gone ("not installed and cannot be
# removed"). The standalone install makes it unnecessary, so drop it.
drop_owut_remove() {
	if uci -q get attendedsysupgrade.owut.remove 2>/dev/null | grep -q -w "$PKG"; then
		uci -q del_list attendedsysupgrade.owut.remove="$PKG" || true
		uci -q del_list attendedsysupgrade.owut.remove="$PKG/if-installed" || true
		uci -q commit attendedsysupgrade || true
		say "Removed $PKG from owut's remove list (no longer needed)"
	fi
}

# Point LuCI at a theme that exists, if it is currently set to UniWRT.
leave_uniwrt_theme() {
	[ "$(uci -q get luci.main.mediaurlbase 2>/dev/null || true)" = "/luci-static/uniwrt" ] || return 0
	fallback=/luci-static/bootstrap
	[ -d "$R/www/luci-static/bootstrap" ] || \
		fallback="$(uci -q show luci.themes 2>/dev/null | sed -n "s/^luci\.themes\.[^=]*='\{0,1\}\([^']*\)'\{0,1\}$/\1/p" \
			| grep -v -x /luci-static/uniwrt | head -n1)"
	[ -n "$fallback" ] || fallback=/luci-static/bootstrap
	uci -q set luci.main.mediaurlbase="$fallback"
	say "Switched LuCI to $fallback"
}

installed_edition() { [ -f "$R$FULL_MARK" ] && echo full || echo standard; }
edition_name() { [ "$1" = full ] && echo "Full edition" || echo "Standard edition"; }

# ---------------------------------------------------------------- locate ----

locate_archive() {
	if [ -n "$FILE" ]; then
		[ -f "$FILE" ] || die "Archive not found: $FILE"
		say "Using $FILE"
		cp "$FILE" "$TMP/$ARCHIVE"
		# Verify against a SHA256SUMS sitting next to the archive, when there is one.
		if [ -f "$(dirname "$FILE")/SHA256SUMS" ]; then
			cp "$(dirname "$FILE")/SHA256SUMS" "$TMP/"
			verify_sum "$TMP" || die "Checksum mismatch for $FILE — download it again."
			say "Checksum OK"
		fi
		if [ "$EDITION" = full ]; then
			a="$(dirname "$FILE")/$ADDON"
			[ -f "$a" ] || die "The Full edition needs $ADDON next to $FILE — download it from the same release."
			cp "$a" "$TMP/$ADDON"
			if [ -f "$TMP/SHA256SUMS" ]; then
				verify_sum "$TMP" "$ADDON" || die "Checksum mismatch for $a — download it again."
			fi
		fi
		return
	fi

	# Always download unless --file is given: a leftover archive in /tmp must
	# never be mistaken for the latest release.
	if [ -n "$WANT" ]; then
		base="https://github.com/$REPO/releases/download/$WANT"
	else
		base="https://github.com/$REPO/releases/latest/download"
	fi
	pick_fetcher
	say "Downloading ${WANT:-the latest release} from GitHub"
	if ! fetch "$base/$ARCHIVE" "$TMP/$ARCHIVE" 2>"$TMP/fetch.err"; then
		why="$(fetch_reason)"
		[ -n "$WANT" ] && case "$why" in *404*|*"not found"*|*"Not Found"*)
			die "Could not download $ARCHIVE for $WANT. Standalone archives exist from v2.0.39 onward." ;; esac
		die "Download failed${why:+ ($why)}. Check that the router can reach github.com (internet, DNS, clock, VPN/exit node), or download the files on a PC and use --file."
	fi
	if ! fetch "$base/SHA256SUMS" "$TMP/SHA256SUMS" 2>>"$TMP/fetch.err"; then
		why="$(fetch_reason)"; die "Download failed: SHA256SUMS${why:+ ($why)}"
	fi
	verify_sum "$TMP" || die "Checksum mismatch — the download is incomplete or corrupt. Nothing was changed."
	if [ "$EDITION" = full ]; then
		if ! fetch "$base/$ADDON" "$TMP/$ADDON" 2>>"$TMP/fetch.err"; then
			why="$(fetch_reason)"
			die "Could not download the Full edition add-on${why:+ ($why)}. The Full edition exists from v2.0.60 onward. Nothing was changed."
		fi
		verify_sum "$TMP" "$ADDON" || die "Checksum mismatch for the Full edition add-on. Nothing was changed."
	fi
	say "Checksum OK"
}

# --------------------------------------------------------------- install ----

# Copy the unpacked tree into place. Every step is checked explicitly, and
# each file is written beside its target and renamed, so the web server never
# serves a half-written file.
copy_files() {
	( cd "$TMP/root" && find . \( -type f -o -type l \) ) | sed 's,^\.,,' | sort > "$TMP/all" || return 1
	: > "$TMP/files"
	while IFS= read -r f; do
		case "$f" in
			/etc/uci-defaults/*) continue ;;    # registration is done below, without a boot hook
			"$CONFIG")
				# never overwrite the user's settings
				if [ -f "$R$f" ]; then echo "$f" >> "$TMP/files"; continue; fi ;;
		esac
		mkdir -p "$R$(dirname "$f")" || return 1
		cp -p "$TMP/root$f" "$R$f.uniwrt-new" || { rm -f "$R$f.uniwrt-new"; return 1; }
		mv -f "$R$f.uniwrt-new" "$R$f" || return 1
		echo "$f" >> "$TMP/files"
	done < "$TMP/all"
}

# Every installed file must match the release (a full or failing flash can
# leave short files without cp noticing).
verify_copy() {
	( cd "$TMP/root" && grep -v -x -F "$CONFIG" "$TMP/files" | sed 's,^,.,' | tr '\n' '\0' | xargs -0 sha256sum ) > "$TMP/sums" 2>/dev/null || return 1
	( cd "$R/" && sha256sum -c "$TMP/sums" >/dev/null 2>&1 )
}

# Keep a copy of the current standalone files in RAM while they are replaced.
backup_files() {
	HAVE_BACKUP=0
	standalone_installed || return 0
	{ manifest_files "$R$KEEP"; echo "$KEEP"; } > "$TMP/old.all"
	while IFS= read -r f; do
		[ -f "$R$f" ] || continue
		{ mkdir -p "$TMP/backup$(dirname "$f")" && cp -p "$R$f" "$TMP/backup$f"; } 2>/dev/null \
			|| { rm -rf "$TMP/backup"; return 0; }
	done < "$TMP/old.all"
	HAVE_BACKUP=1
}

# Put the previous version back. New files go first, to free the space.
rollback() {
	[ "${HAVE_BACKUP:-0}" = 1 ] || return 1
	while IFS= read -r f; do
		[ "$f" = "$CONFIG" ] && continue
		grep -q -x -F "$f" "$TMP/old.all" || { rm -f "$R$f"; prune_dirs "$f"; }
	done < "$TMP/files"
	while IFS= read -r f; do
		[ -f "$TMP/backup$f" ] || continue
		mkdir -p "$R$(dirname "$f")" && cp -p "$TMP/backup$f" "$R$f.uniwrt-new" && mv -f "$R$f.uniwrt-new" "$R$f" \
			|| { rm -f "$R$f.uniwrt-new"; return 1; }
	done < "$TMP/old.all"
	clear_caches
}

do_install() {
	TMP="$(mktemp -d "$R/tmp/uniwrt.XXXXXX" 2>/dev/null || mktemp -d)"
	locate_archive

	mkdir -p "$TMP/root"
	tar -xzf "$TMP/$ARCHIVE" -C "$TMP/root" 2>/dev/null || die "Could not unpack the archive."
	[ -f "$TMP/root$VERSION_FILE" ] || die "That is not a UniWRT standalone archive."
	if [ "$EDITION" = full ]; then
		tar -xzf "$TMP/$ADDON" -C "$TMP/root" 2>/dev/null || die "Could not unpack the Full edition add-on."
		[ -f "$TMP/root$FULL_MARK" ] || die "That is not a UniWRT Full edition add-on."
	fi
	NEWVER="$(read_version "$TMP/root$VERSION_FILE")"
	OLDVER="$(installed_version)"

	# Pre-flight: everything that can fail without side effects happens before
	# anything on the router is touched.
	need="$(du -sk "$TMP/root" | awk '{print $1}')"
	avail="$(df -P -k "$R/www" 2>/dev/null | awk 'END{print $4}')"
	case "$avail" in ''|*[!0-9]*) avail="" ;; esac
	if [ -n "$avail" ] && [ "$avail" -lt $((need + 64)) ]; then
		die "Not enough free space: need about $((need + 64)) KB, ${avail} KB available. Nothing was changed.$( [ "$EDITION" = full ] && echo " The Standard edition needs about 1.5 MB less.")"
	fi

	fresh=1
	standalone_installed && fresh=0

	# Switching from the package: remove it first, so it is no longer
	# registered in the package database (that is what breaks sysupgrade).
	migrated=0
	if pkg_installed; then
		set -- "$PKG"
		for l in $EXTRA_PKGS; do pkg_installed "$l" && set -- "$l" "$@"; done
		fresh=0
		say "Removing the $PKG package (replaced by the standalone install)"
		[ -f "$R$CONFIG" ] && cp -p "$R$CONFIG" "$TMP/uniwrt.config"
		# removing the package also ends a UniSense connection: keep it here
		if uci -q get rpcd.unisense >/dev/null; then cp -p "$R/etc/config/rpcd" "$TMP/rpcd.config" || true; fi
		# ... and a guest or smart-home Wi-Fi: not when the package finds no script to do it with
		if kept_apart && [ -f "$R$GUEST" ]; then mv -f "$R$GUEST" "$TMP/unisense-guest"; fi
		if command -v apk >/dev/null 2>&1; then
			apk del "$@" > "$TMP/pm.log" 2>&1 || {
				[ ! -f "$TMP/unisense-guest" ] || cp -p "$TMP/unisense-guest" "$R$GUEST"
				cat "$TMP/pm.log" >&2
				die "apk could not remove $PKG — nothing else was changed. If apk mentions packages that are no longer available, 'cat /etc/apk/world' and 'apk del' those names first."
			}
		else
			opkg remove "$@" > "$TMP/pm.log" 2>&1 || {
				[ ! -f "$TMP/unisense-guest" ] || cp -p "$TMP/unisense-guest" "$R$GUEST"
				cat "$TMP/pm.log" >&2
				die "opkg could not remove $PKG — nothing else was changed."
			}
		fi
		migrated=1
		[ -f "$TMP/uniwrt.config" ] && cp -p "$TMP/uniwrt.config" "$R$CONFIG"
		[ -f "$TMP/rpcd.config" ] && cp -p "$TMP/rpcd.config" "$R/etc/config/rpcd"
		# The whole point: the package must be gone from what sysupgrade reports.
		still=0
		for l in "$PKG" $EXTRA_PKGS; do pkg_installed "$l" && still=1; done
		if [ "$still" = 1 ]; then
			leave_uniwrt_theme; uci -q commit luci || true
			die "A UniWRT package is still registered after removal — please report this. LuCI has been switched to a working theme."
		fi
	fi

	if [ "$OLDVER" = "$NEWVER" ] && [ "$fresh" = 0 ] && [ "$migrated" = 0 ]; then
		say "UniWRT $NEWVER is already installed — refreshing its files"
	else
		say "Installing UniWRT $NEWVER"
	fi

	backup_files
	if ! { copy_files && verify_copy; }; then
		if rollback; then
			die "Copying the new files failed (is the overlay full?). The previous version, UniWRT $OLDVER, was put back and keeps working."
		fi
		# Out of space or a read-only filesystem mid-way: make sure LuCI stays
		# usable, then report. Re-running the script completes the install.
		leave_uniwrt_theme; uci -q commit luci || true
		die "Copying files failed (is the overlay full?). LuCI has been switched to a working theme; free some space and run this script again."
	fi

	# Drop files that an earlier version installed but this one no longer ships.
	manifest_files "$R$KEEP" > "$TMP/old"
	while IFS= read -r f; do
		grep -q -x -F "$f" "$TMP/files" || { rm -f "$R$f"; prune_dirs "$f"; say "Removed obsolete $f"; }
	done < "$TMP/old"

	# The keep list doubles as the install manifest. sysupgrade reads every file
	# in keep.d, so it must list itself to survive into the new firmware.
	mkdir -p "$R$(dirname "$KEEP")"
	{
		echo "# UniWRT Portal $NEWVER — standalone install (uniwrt-apply.sh)."
		echo "# Kept across sysupgrade. Remove with: sh uniwrt-apply.sh --uninstall"
		grep -v -x -F "$CONFIG" "$TMP/files"
		echo "$CONFIG"
		echo "$KEEP"
	} > "$R$KEEP.uniwrt-new"
	mv -f "$R$KEEP.uniwrt-new" "$R$KEEP"
	sync

	# Always list the theme. Running the installer means "use UniWRT", so make
	# it the active theme too — also when it is already installed and another
	# theme was picked since — unless --keep-theme asks to leave LuCI as it is.
	# (Package upgrades, which run without anyone asking, keep the choice.)
	uci -q set luci.themes.UniWRT=/luci-static/uniwrt
	# The standalone archive includes UniWRT's translations. Offer a locale in
	# LuCI's language selector only where LuCI itself is translated too
	# (luci-i18n-base-<lang>); otherwise picking it would switch only UniWRT's
	# own pages. Installing LuCI's translation later registers it by itself.
	# Entries: catalog suffix | luci.languages key | name, as LuCI's own packages set them.
	for l in 'zh-cn|zh_cn|简体中文 (Simplified Chinese)' 'es|es|Español (Spanish)'; do
		f="${l%%|*}"; k="${l#*|}"; n="${k#*|}"; k="${k%%|*}"
		if [ -f "$R/usr/lib/lua/luci/i18n/uniwrt.$f.lmo" ] && [ -f "$R/usr/lib/lua/luci/i18n/base.$f.lmo" ]; then
			uci -q get luci.languages >/dev/null || uci -q set luci.languages=internal
			uci -q set "luci.languages.$k=$n"
		fi
	done
	prev_theme="$(uci -q get luci.main.mediaurlbase 2>/dev/null || true)"
	switched=0
	if [ "$KEEPTHEME" != 1 ] && [ "$prev_theme" != /luci-static/uniwrt ]; then
		uci -q set luci.main.mediaurlbase=/luci-static/uniwrt
		switched=1
	fi
	uci -q commit luci
	if [ "$EDITION" = full ] && [ -z "$R" ] && [ -f "$SYSCTL_FULL" ]; then
		# Byte counts per connection, for the Traffic Map.
		sysctl -q -p "$SYSCTL_FULL" >/dev/null 2>&1 || true
	fi
	# The nightly look for updates. Going back to a version without it removes the line.
	OTA_HELPER="$R/usr/libexec/uniwrt-ota"
	if grep -q 'daily)' "$OTA_HELPER" 2>/dev/null; then sh "$OTA_HELPER" cron on || true
	elif grep -q 'uniwrt-ota daily' "$R/etc/crontabs/root" 2>/dev/null; then sed -i '/uniwrt-ota daily/d' "$R/etc/crontabs/root"; fi
	drop_owut_remove
	adopt_unisense
	guard_guests
	clear_caches

	if [ "$EDITION" = full ]; then
		say "Edition: Full (Traffic Map is under its own menu entry, makers are on the Network Map)"
	else
		say "Edition: Standard"
	fi
	if [ "$fresh" = 1 ]; then
		if [ "$(uci -q get luci.main.mediaurlbase 2>/dev/null || true)" = /luci-static/uniwrt ]; then say "Done — UniWRT $NEWVER is installed and active."
		else say "Done — UniWRT $NEWVER is installed."; fi
	elif [ "$migrated" = 1 ]; then
		say "Done — switched to the standalone install (UniWRT $NEWVER). Your settings were kept."
	else
		say "Done — UniWRT is now $NEWVER."
	fi
	if [ "$switched" = 1 ] && [ "$fresh" = 0 ] && [ -n "$prev_theme" ]; then
		say "LuCI was using the ${prev_theme##*/} theme — UniWRT is the active theme again."
		say "(Run with --keep-theme to update UniWRT without switching.)"
	elif [ "$switched" = 0 ] && [ -n "$prev_theme" ] && [ "$prev_theme" != /luci-static/uniwrt ]; then
		say "LuCI stays on the ${prev_theme##*/} theme (--keep-theme); pick UniWRT under System → System → Language and Style."
	fi
	say "Attended Sysupgrade will now work, and the theme stays installed across"
	say "firmware upgrades made with \"Keep settings\" enabled."
	say "Reload LuCI in your browser (Ctrl/Cmd+Shift+R)."
}

# is there a guest or a smart-home Wi-Fi that UniSense made?
kept_apart() { uci -q get network.usguest >/dev/null || uci -q get unisense.home >/dev/null; }

# Those are only as good as their rules, so they have to
# load at every start. A firmware upgrade may have dropped that (up to 2.4.0).
guard_guests() {
	[ -x "$R$GUEST" ] && kept_apart || return 0
	"$R$GUEST" enable >/dev/null 2>&1 || true
	"$R$GUEST" start >/dev/null 2>&1 || true
}

# unisense-connect.sh (the UniSense connection for OpenWrt without UniWRT) puts
# the same files in place: from now on they are UniWRT's.
adopt_unisense() {
	k="$R/lib/upgrade/keep.d/unisense-ap"
	[ -f "$k" ] || return 0
	rm -f "$k"
	[ "${1:-}" != package ] || rm -f "$R/usr/share/rpcd/ucode/unisense-ap" "$R/usr/share/rpcd/acl.d/unisense-ap.json" \
		"$R/etc/init.d/unisense-guest" "$R/usr/share/nftables.d/chain-pre/input/unisense-guest.nft" "$R/usr/share/nftables.d/chain-pre/forward/unisense-guest.nft"
}

# ------------------------------------------------------------- uninstall ----

# The account made for a UniSense firewall (System -> UniWRT Theme). Only a
# real uninstall ends that connection, not a switch between the two installs.
# a guest or smart-home Wi-Fi that UniSense made must not stay without its rules
drop_guests() {
	g="$R/etc/init.d/unisense-guest"
	[ -x "$g" ] && standalone_installed || return 0
	"$g" purge >/dev/null 2>&1 || true
	"$g" disable >/dev/null 2>&1 || true
}

forget_unisense() {
	if uci -q delete rpcd.unisense; then uci -q commit rpcd; fi
	rm -rf "$R/tmp/unisense"
}

do_uninstall() {
	standalone_installed || {
		pkg_installed && die "UniWRT is installed as a package — remove it with: apk del $PKG  (or: opkg remove $PKG)"
		die "No standalone UniWRT install found."
	}
	say "Removing UniWRT $(installed_version)"

	grep -q 'daily)' "$R/usr/libexec/uniwrt-ota" 2>/dev/null && sh "$R/usr/libexec/uniwrt-ota" cron off || true
	list="$(mktemp "$R/tmp/uniwrt.files.XXXXXX" 2>/dev/null || mktemp)"
	manifest_files "$R$KEEP" > "$list"
	echo "$CONFIG" >> "$list"
	while IFS= read -r f; do rm -f "$R$f"; done < "$list"
	while IFS= read -r f; do prune_dirs "$f"; done < "$list"
	rm -f "$list" "$R$KEEP"
	rm -rf "$R/tmp/uniwrt-ota"

	uci -q delete luci.themes.UniWRT || true
	leave_uniwrt_theme
	uci -q commit luci
	clear_caches
	say "Done — UniWRT has been removed."
}

# --------------------------------------------------------------- package ----

# Download the package files of a release (names come from its SHA256SUMS).
download_packages() {
	TMP="$(mktemp -d "$R/tmp/uniwrt.XXXXXX" 2>/dev/null || mktemp -d)"
	if [ -n "$WANT" ]; then base="https://github.com/$REPO/releases/download/$WANT"
	else base="https://github.com/$REPO/releases/latest/download"; fi
	pick_fetcher
	say "Downloading the package files of ${WANT:-the latest release} from GitHub"
	fetch "$base/SHA256SUMS" "$TMP/SHA256SUMS" 2>"$TMP/fetch.err" || die "Download failed: SHA256SUMS $(fetch_reason)"
	rel="$(sed -n "s/^DISTRIB_RELEASE=['\"]\{0,1\}\([^'\"]*\).*/\1/p" "$R/etc/openwrt_release" 2>/dev/null || true)"
	if command -v apk >/dev/null 2>&1; then
		pat='^luci-theme-uniwrt-[0-9].*\.apk$'; fpat='^luci-theme-uniwrt-full-[0-9].*\.apk$'
	else
		case "$rel" in 23.*|22.*|21.*) r='_[0-9.]*_all' ;; *) r='_[0-9.]*-r[0-9]*_all' ;; esac
		pat="^luci-theme-uniwrt${r}\\.ipk\$"; fpat="^luci-theme-uniwrt-full${r}\\.ipk\$"
	fi
	names="$(awk '{print $2}' "$TMP/SHA256SUMS" | grep -E "$pat" | head -n1)"
	[ -n "$names" ] || die "This release has no package for this OpenWrt version."
	if [ "$EDITION" = full ]; then
		n="$(awk '{print $2}' "$TMP/SHA256SUMS" | grep -E "$fpat" | head -n1)"
		[ -n "$n" ] || die "This release has no Full edition package for this OpenWrt version."
		names="$names $n"
	fi
	# Translations that are installed now stay installed, in the same version.
	for l in $LANGS; do
		if command -v apk >/dev/null 2>&1; then lpat="^$l-[0-9].*\\.apk\$"
		else lpat="^${l}_.*_openwrt-$(echo "$rel" | cut -d. -f1,2)\\.[^_]*_all\\.ipk\$"; fi
		n="$(awk '{print $2}' "$TMP/SHA256SUMS" | grep -E "$lpat" | head -n1)"
		[ -z "$n" ] || names="$names $n"
	done
	for n in $names; do
		fetch "$base/$n" "$TMP/$n" 2>>"$TMP/fetch.err" || die "Download failed: $n"
		verify_sum "$TMP" "$n" || die "Checksum mismatch for $n. Nothing was changed."
	done
	PKGDIR="$TMP"
}

# UniWRT translations in use: packages, or catalogs of a standalone install
# for languages LuCI itself is translated to.
installed_langs() {
	for l in $LANG_PKGS; do
		c="${l#luci-i18n-uniwrt-}"
		if pkg_installed "$l"; then echo "$l"
		elif standalone_installed && [ -f "$R/usr/lib/lua/luci/i18n/base.$c.lmo" ]; then echo "$l"; fi
	done
}

newest() { ls -1t "$@" 2>/dev/null | head -n1 || true; }

# Ask the package manager what it would do, without doing it. The update
# button in LuCI must never change, add or remove anybody else's packages.
dry_run() { # files...
	if command -v apk >/dev/null 2>&1; then
		apk add --allow-untrusted --simulate "$@" > "$TMP/dry" 2>&1 || {
			cat "$TMP/dry" >&2; die "apk cannot install this update on this router. Nothing was changed."; }
		foreign="$(sed -n 's/^([0-9 ]*\/[0-9]*) [A-Za-z]* \([^ ]*\).*/\1/p' "$TMP/dry")"
	else
		opkg --noaction install "$@" > "$TMP/dry" 2>&1 || {
			cat "$TMP/dry" >&2; die "opkg cannot install this update on this router. Nothing was changed."; }
		foreign="$(sed -n 's/^\(Installing\|Upgrading\|Downgrading\|Removing\)\( package\)\{0,1\} \([^ ]*\).*/\3/p' "$TMP/dry")"
	fi
	foreign="$(echo "$foreign" | grep -v -x -e "$PKG" -e luci-theme-uniwrt-full -e 'luci-i18n-uniwrt-.*' -e '' | tr '\n' ' ' || true)"
	[ -z "$foreign" ] || die "Rejected: the package manager would also change other packages ($foreign). Nothing was changed."
}

do_package() {
	command -v apk >/dev/null 2>&1 || command -v opkg >/dev/null 2>&1 || die "Neither apk nor opkg found — is this an OpenWrt device?"
	LANGS="$(installed_langs)"
	PKGDIR="$(cd "$(dirname "$0")" && pwd)"
	if [ -n "$WANT" ] || [ "$OTA" = 1 ]; then download_packages     # a file lying around is some other version
	elif command -v apk >/dev/null 2>&1; then
		ls "$PKGDIR/$PKG"-[0-9]*.apk >/dev/null 2>&1 || download_packages
	else
		ls "$PKGDIR/$PKG"_*_all.ipk >/dev/null 2>&1 || download_packages
	fi
	[ -n "$TMP" ] || TMP="$(mktemp -d "$R/tmp/uniwrt.XXXXXX" 2>/dev/null || mktemp -d)"

	cd "$PKGDIR"
	set --
	if command -v apk >/dev/null 2>&1; then
		P="$(newest "$PKG"-[0-9]*.apk)"; F="$(newest luci-theme-uniwrt-full-[0-9]*.apk)"
	else
		P="$(newest "$PKG"_*_all.ipk)"; F="$(newest luci-theme-uniwrt-full_*_all.ipk)"
	fi
	[ -n "$P" ] || die "No $PKG package file found in $(pwd)"
	set -- "./$P"
	if [ "$EDITION" = full ]; then
		[ -n "$F" ] || die "No luci-theme-uniwrt-full package file found in $(pwd)"
		set -- "$@" "./$F"
	fi
	for l in $LANGS; do
		n="$(newest "$l"[-_][0-9]*.[ai]pk)"; [ -z "$n" ] || set -- "$@" "./$n"
	done

	if [ "$OTA" = 1 ]; then
		standalone_installed && die "UniWRT is also installed standalone. Run the installer over SSH to sort that out. Nothing was changed."
		dry_run "$@"
	fi
	if standalone_installed; then
		say "Removing the standalone install first (your settings are kept)"
		[ -f "$R$CONFIG" ] && cp -p "$R$CONFIG" "$TMP/uniwrt.config"
		( do_uninstall ) >/dev/null
		[ -f "$TMP/uniwrt.config" ] && cp -p "$TMP/uniwrt.config" "$R$CONFIG"
	elif [ "$EDITION" = standard ] && pkg_installed luci-theme-uniwrt-full; then
		say "Removing the Full edition add-on"
		if command -v apk >/dev/null 2>&1; then apk del luci-theme-uniwrt-full; else opkg remove luci-theme-uniwrt-full; fi
	fi
	adopt_unisense package
	# packages up to 2.1.0 did not list the settings as the user's own file, and
	# opkg then replaces them with the new defaults
	[ -f "$TMP/uniwrt.config" ] || [ ! -f "$R$CONFIG" ] || cp -p "$R$CONFIG" "$TMP/uniwrt.config"
	say "Installing $*"
	if command -v apk >/dev/null 2>&1; then apk add --allow-untrusted "$@" || die "apk could not install UniWRT (see above)."
	else opkg install "$@" || die "opkg could not install UniWRT (see above)."; fi
	pkg_installed || die "The package manager finished, but $PKG is not installed."
	if [ -f "$TMP/uniwrt.config" ]; then cp -p "$TMP/uniwrt.config" "$R$CONFIG"; rm -f "$R$CONFIG-opkg" "$R$CONFIG.apk-new"; fi
	uci -q set luci.themes.UniWRT=/luci-static/uniwrt
	[ "$KEEPTHEME" = 1 ] || uci -q set luci.main.mediaurlbase=/luci-static/uniwrt
	uci -q commit luci
	guard_guests
	clear_caches
	sync
	if [ "$EDITION" = full ] && [ -f "$SYSCTL_FULL" ]; then sysctl -q -p "$SYSCTL_FULL" >/dev/null 2>&1 || true; fi
	say "Done — UniWRT is now $(installed_version)."
	say "Note: Attended Sysupgrade cannot build firmware while the package"
	say "is installed — see the README FAQ, or use the standalone install."
}

# ---------------------------------------------------------------- status ----

do_status() {
	sa=0; pk=0
	standalone_installed && sa=1
	pkg_installed && pk=1
	if [ "$sa" = 1 ] && [ "$pk" = 1 ]; then
		warn "UniWRT $(installed_version) is installed BOTH as a package and standalone."
		warn "Attended Sysupgrade will fail while the package is installed. Run this script without options to fix it."
	elif [ "$sa" = 1 ]; then
		say "UniWRT $(installed_version) $(edition_name "$(installed_edition)") — standalone install (kept across firmware upgrades)"
	elif [ "$pk" = 1 ]; then
		say "UniWRT $(installed_version) $(edition_name "$(installed_edition)") — installed as a package"
		warn "Attended Sysupgrade will fail until it is removed. Run this script without options to switch to the standalone install."
	else
		say "UniWRT is not installed."
		return 0
	fi
	if [ "$sa" = 1 ]; then
		missing=0
		for f in $(manifest_files "$R$KEEP"); do
			[ -e "$R$f" ] || { warn "missing: $f"; missing=$((missing + 1)); }
		done
		if [ "$missing" = 0 ]; then say "All theme files present."
		else warn "$missing file(s) missing — run this script again to repair."; fi
	fi
	if [ "$(uci -q get luci.main.mediaurlbase 2>/dev/null || true)" = "/luci-static/uniwrt" ]; then
		say "Active theme: UniWRT"
	else
		say "Active theme: $(uci -q get luci.main.mediaurlbase 2>/dev/null || echo unknown) (select UniWRT under System → System → Language and Style)"
	fi
}

# ------------------------------------------------------------------ menu ----

box_info() {
	model="$(cat "$R/tmp/sysinfo/model" 2>/dev/null || true)"
	[ -n "$model" ] || model="$(ubus call system board 2>/dev/null | sed -n 's/.*"model": *"\([^"]*\)".*/\1/p' | head -n1 || true)"
	release="$(sed -n "s/^DISTRIB_RELEASE=['\"]\{0,1\}\([^'\"]*\).*/\1/p" "$R/etc/openwrt_release" 2>/dev/null || true)"
	cores="$(grep -c '^processor' "$R/proc/cpuinfo" 2>/dev/null || true)"
	case "$cores" in ''|*[!0-9]*|0) cores=1 ;; esac
	ram_mb="$(awk '/^MemTotal:/{printf "%d", $2/1024}' "$R/proc/meminfo" 2>/dev/null || true)"
	ram_mb="${ram_mb:-0}"
	free_kb="$(free_space_kb)"
	router_role
}

free_space_kb() {
	f="$(df -P -k "$R/overlay" 2>/dev/null | awk 'END{print $4}')"
	case "$f" in ''|*[!0-9]*) f="$(df -P -k "$R/" 2>/dev/null | awk 'END{print $4}')" ;; esac
	case "$f" in ''|*[!0-9]*) f="" ;; esac
	echo "$f"
}

# role=main: the default route leaves through an interface in a firewall zone
# that masquerades (NAT) — this router connects the network to the internet.
# role=ap: it has a default route, but not through such a zone (it is a client
# of another router). role=unknown: could not tell.
router_role() {
	role=unknown; role_why=""
	command -v ip >/dev/null 2>&1 || return 0
	gwdev="$(ip -4 route show default 2>/dev/null | awk '{for(i=1;i<NF;i++) if($i=="dev"){print $(i+1); exit}}')"
	[ -n "$gwdev" ] || gwdev="$(ip -6 route show default 2>/dev/null | awk '{for(i=1;i<NF;i++) if($i=="dev"){print $(i+1); exit}}')"
	if [ -z "$gwdev" ]; then role_why="no internet route"; return 0; fi
	natnets=""
	i=0
	while uci -q get "firewall.@zone[$i]" >/dev/null 2>&1; do
		if [ "$(uci -q get "firewall.@zone[$i].masq" || true)" = 1 ]; then
			natnets="$natnets $(uci -q get "firewall.@zone[$i].network" || true)"
		fi
		i=$((i + 1))
	done
	for n in $natnets; do
		d="$(ifstatus "$n" 2>/dev/null | sed -n 's/.*"l3_device": *"\([^"]*\)".*/\1/p' | head -n1)"
		[ -n "$d" ] || d="$(ifstatus "$n" 2>/dev/null | sed -n 's/.*"device": *"\([^"]*\)".*/\1/p' | head -n1)"
		if [ "$d" = "$gwdev" ]; then role=main; role_why="routes the internet via $n ($gwdev)"; return 0; fi
	done
	role=ap; role_why="internet comes from another router via $gwdev"
}

# Pick the edition for this router and say why in one line.
recommend() {
	rec=standard
	full_fit=1; fit_why=""
	if [ "$cores" -lt 2 ]; then full_fit=0; fit_why="single-core CPU"; fi
	if [ "$ram_mb" -lt 120 ]; then full_fit=0; fit_why="${fit_why:+$fit_why, }only $ram_mb MB RAM"; fi
	if [ -n "$free_kb" ] && [ "$free_kb" -lt 3000 ]; then full_fit=0; fit_why="${fit_why:+$fit_why, }only $free_kb KB flash free"; fi
	if [ "$role" = ap ]; then full_fit=0; fit_why="${fit_why:+$fit_why, }access point — the main router handles internet traffic"; fi
	if [ "$full_fit" = 1 ] && [ "$role" = main ] && [ "$cores" -ge 2 ] && [ "$ram_mb" -ge 200 ]; then
		rec=full; rec_why="$cores cores, $ram_mb MB RAM, and this router handles your internet traffic"
	elif [ "$full_fit" = 1 ]; then
		rec_why="light on any router; Full also fits here if you want the Traffic Map"
	else
		rec_why="Full is not a good fit: $fit_why"
	fi
}

tag() { # edition -> menu suffix
	t=""
	[ "$cur" = "$1" ] && t="  [installed]"
	[ "$rec" = "$1" ] && t="$t  \033[32m(recommended)\033[0m"
	printf '%b' "$t"
}

ask() { # prompt default -> $answer
	printf '  %s [%s]: ' "$1" "$2"
	read -r answer || answer=0
	answer="${answer:-$2}"
}

ask_edition() {
	printf '\n  Which edition?\n'
	printf '  1) Standard%b\n' "$(tag standard)"
	printf '  2) Full%b\n' "$(tag full)"
	d=1; [ "$rec" = full ] && d=2
	while :; do
		ask "Choose" "$d"
		case "$answer" in 1) EDITION=standard; return ;; 2) EDITION=full; return ;; 0|q|Q) say "Nothing was changed."; exit 0 ;; esac
	done
}

advanced_menu() {
	printf '\n\033[1m  Advanced\033[0m\n\n'
	printf '  1) Install as a package (apk/opkg)\n'
	printf '       Managed by the package manager. Attended Sysupgrade cannot build\n'
	printf '       firmware while it is installed; standalone is recommended.\n'
	printf '  2) Install a specific version\n'
	printf '       Any release from v2.0.39 on, e.g. to go back to an older one.\n'
	printf '       (The Full edition exists from v2.0.60.)\n'
	printf '  3) Install without switching the theme\n'
	printf '       Installs UniWRT but leaves LuCI on the theme it uses now.\n'
	printf '  0) Back\n\n'
	while :; do
		ask "Choose" 0
		case "$answer" in
			1) MODE=package; ask_edition; return 0 ;;
			2) printf '  Version (e.g. 2.0.59): '; read -r WANT || WANT=""
			   [ -n "$WANT" ] || continue
			   case "$WANT" in v*) ;; *) WANT="v$WANT" ;; esac
			   ask_edition; return 0 ;;
			3) KEEPTHEME=1; ask_edition; return 0 ;;
			0) return 1 ;;
		esac
	done
}

show_menu() {
	box_info
	cur=""; curv="$(installed_version || true)"
	if standalone_installed || pkg_installed; then cur="$(installed_edition)"; fi
	recommend
	while :; do
		printf '\n\033[1m  UniWRT Portal installer\033[0m\n\n'
		printf '  Router     %s\n' "${model:-unknown}"
		printf '  OpenWrt    %s\n' "${release:-unknown}"
		printf '  CPU / RAM  %s core(s), %s MB\n' "$cores" "$ram_mb"
		[ -n "$free_kb" ] && printf '  Free flash %s\n' "$(awk -v k="$free_kb" 'BEGIN{ if (k >= 1024) printf "%.1f MB", k/1024; else printf "%d KB", k }')"
		case "$role" in
			main) printf '  Role       main router (%s)\n' "$role_why" ;;
			ap)   printf '  Role       access point / client (%s)\n' "$role_why" ;;
		esac
		if [ -n "$cur" ]; then printf '  Installed  UniWRT %s, %s\n' "${curv:-?}" "$(edition_name "$cur")"
		else printf '  Installed  not installed\n'; fi
		printf '\n  Recommended: \033[1m%s\033[0m — %s\n\n' "$(edition_name "$rec")" "$rec_why"
		verb=Install; [ -n "$cur" ] && verb="Install / update"
		printf '  1) %s Standard edition%b\n' "$verb" "$(tag standard)"
		printf '       Overview dashboard, Network Map, live header, themes and settings.\n'
		printf '       Light on any router; about 1 MB of flash.\n'
		printf '  2) %s Full edition%b\n' "$verb" "$(tag full)"
		printf '       Everything in Standard plus the Traffic Map: which countries your\n'
		printf '       internet traffic goes to, live on a world map, and who made each\n'
		printf '       device on the Network Map. About 2.3 MB more flash; for a main\n'
		printf '       router with 2+ CPU cores and 128 MB+ RAM.\n'
		[ "$full_fit" = 0 ] && printf '       \033[33mNot recommended here: %s.\033[0m\n' "$fit_why"
		printf '  3) Advanced — package install, a specific version, keep current theme\n'
		printf '  4) Status — check the installed files\n'
		if [ -n "$cur" ]; then printf '  5) Remove UniWRT\n'
		else printf '  \033[2m5) Remove UniWRT (not installed)\033[0m\n'; fi
		printf '  0) Exit\n\n'
		d=1; [ "$rec" = full ] && d=2
		ask "Choose" "$d"
		case "$answer" in
			1) EDITION=standard; break ;;
			2) EDITION=full; break ;;
			3) advanced_menu && break ;;
			4) MODE=status; break ;;
			5) if [ -n "$cur" ]; then
				   ask "Remove UniWRT and switch LuCI back to the default theme? (y/N)" n
				   case "$answer" in y|Y|yes) MODE=uninstall; break ;; esac
			   else printf '  UniWRT is not installed.\n'; fi ;;
			0|q|Q) say "Nothing was changed."; exit 0 ;;
			*) printf '  Please type a number from the menu.\n' ;;
		esac
	done
	printf '\n'
}

# ------------------------------------------------------------------ main ----

MODE=install; WANT=""; FILE=""; KEEPTHEME=0; EDITION=""; ASKED=0; OTA=0; LANGS=""; HAVE_BACKUP=0
while [ $# -gt 0 ]; do
	case "$1" in
		--uninstall|--remove) MODE=uninstall ;;
		--status)             MODE=status ;;
		--package)            MODE=package ;;
		--version)            shift; WANT="${1:-}"; [ -n "$WANT" ] || die "--version needs a tag, e.g. v2.0.39" ;;
		--file)               shift; FILE="${1:-}"; [ -n "$FILE" ] || die "--file needs a path" ;;
		--keep-theme)         KEEPTHEME=1 ;;
		--ota)                OTA=1; ASKED=1 ;;
		--standard)           EDITION=standard; ASKED=1 ;;
		--full)               EDITION=full; ASKED=1 ;;
		-h|--help)            usage; exit 0 ;;
		*)                    usage; die "Unknown option: $1" ;;
	esac
	shift
done
case "$WANT" in ""|v*) ;; *) WANT="v$WANT" ;; esac

# Interactive menu: only when nothing was asked for on the command line and
# someone is at a terminal (never in scripts, pipes or the test suite).
if [ "$MODE" = install ] && [ "$ASKED" = 0 ] && [ -z "$WANT$FILE" ] && [ "$KEEPTHEME" = 0 ] \
   && [ -t 0 ] && [ -t 1 ] && [ -z "${UNIWRT_NO_MENU:-}" ]; then
	show_menu
fi
# Updates keep the edition that is installed; a first install is Standard.
if [ -z "$EDITION" ]; then
	if standalone_installed || pkg_installed; then EDITION="$(installed_edition)"; else EDITION=standard; fi
fi

case "$MODE" in
	install)   do_install ;;
	uninstall) drop_guests; do_uninstall; forget_unisense ;;
	status)    do_status ;;
	package)   do_package ;;
esac
