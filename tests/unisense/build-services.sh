#!/bin/bash
#
# tests/unisense/build-services.sh <openwrt-tag> <prefix>
#
# Builds the services the UniSense connection runs on (ubus, uci, ucode, rpcd,
# uhttpd with HTTPS) at exactly the revisions an OpenWrt release pins, so
# tests/unisense/test.py talks to what a router really runs.
# Needs: git, cmake, gcc, pkg-config, json-c, openssl and zlib headers.
#
set -eu
T="${1:?usage: $0 <openwrt-tag> <prefix>}"; P="$(mkdir -p "${2:?usage: $0 <openwrt-tag> <prefix>}" && cd "$2" && pwd)"
W="$P/work"; mkdir -p "$W"; cd "$W"
export PKG_CONFIG_PATH="$P/lib/pkgconfig" CMAKE_PREFIX_PATH="$P" LD_LIBRARY_PATH="$P/lib"

if [ ! -d openwrt ]; then
	git clone -q --depth 1 --branch "$T" --filter=blob:none --sparse https://github.com/openwrt/openwrt.git openwrt
	git -C openwrt sparse-checkout set package/libs/libubox package/libs/ustream-ssl package/system package/utils/ucode package/network/services/uhttpd package/network/config/firewall4 package/base-files
fi

build() { # repo, OpenWrt package dir, cmake options
	repo="$1"; dir="$2"; shift 2; n="${repo#*/}"
	rev="$(sed -n 's/^PKG_SOURCE_VERSION:=//p' "openwrt/$dir/Makefile")"
	if [ ! -d "$n" ]; then
		git init -q "$n"
		git -C "$n" fetch -q --depth 1 "https://github.com/$repo.git" "$rev"
		git -C "$n" checkout -q FETCH_HEAD
		# older sources give new warnings with a newer compiler: no reason to stop
		find "$n" -name CMakeLists.txt -exec sed -i -E 's/-Werror(=[a-z-]+)?//g' {} +
	fi
	( cd "$n" && cmake -S . -B b -DCMAKE_INSTALL_PREFIX="$P" -DCMAKE_BUILD_TYPE=Release -DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
		-DCMAKE_C_FLAGS="-I$P/include" -DCMAKE_EXE_LINKER_FLAGS="-L$P/lib" \
		-DCMAKE_SHARED_LINKER_FLAGS="-L$P/lib" -DCMAKE_MODULE_LINKER_FLAGS="-L$P/lib" "$@" \
		&& cmake --build b -j"$(nproc)" && cmake --install b ) > "$W/$n.log" 2>&1 \
		|| { echo "building $n $rev failed" >&2; grep -iE 'error' "$W/$n.log" | head -5 >&2; tail -5 "$W/$n.log" >&2; exit 1; }
	echo "[services] $T $n ${rev:0:10}" >&2
}

build openwrt/libubox package/libs/libubox -DBUILD_LUA=OFF -DBUILD_EXAMPLES=OFF
build openwrt/ubus package/system/ubus -DBUILD_LUA=OFF -DBUILD_EXAMPLES=OFF
build openwrt/uci package/system/uci -DBUILD_LUA=OFF
build jow-/ucode package/utils/ucode
build openwrt/rpcd package/system/rpcd -DIWINFO_SUPPORT=OFF -DUCODE_SUPPORT=ON -DFILE_SUPPORT=ON -DRPCSYS_SUPPORT=OFF
build openwrt/ustream-ssl package/libs/ustream-ssl
build openwrt/uhttpd package/network/services/uhttpd -DTLS_SUPPORT=ON -DUBUS_SUPPORT=ON -DLUA_SUPPORT=OFF -DUCODE_SUPPORT=OFF

# the parts of the root file system a service needs: rc.common, procd's shell side and the firewall
rev="$(sed -n 's/^PKG_SOURCE_VERSION:=//p' openwrt/package/network/config/firewall4/Makefile)"
if [ ! -d firewall4 ]; then
	git init -q firewall4
	git -C firewall4 fetch -q --depth 1 https://github.com/openwrt/firewall4.git "$rev"
	git -C firewall4 checkout -q FETCH_HEAD
fi
R="$P/root"; mkdir -p "$R/etc/init.d" "$R/etc/config" "$R/sbin" "$R/usr/lib/functions" "$R/usr/share/libubox" "$R/usr/share/ucode"
B=openwrt/package/base-files/files
cp "$B/etc/rc.common" "$R/etc/"
cp "$B/lib/functions.sh" "$R/usr/lib/"
cp "$B"/lib/functions/*.sh openwrt/package/system/procd/files/procd.sh "$R/usr/lib/functions/"
cp "$P/share/libubox/jshn.sh" "$R/usr/share/libubox/"
cp -r firewall4/root/usr/share/. "$R/usr/share/"
cp firewall4/root/sbin/fw4 "$R/sbin/"
cp firewall4/root/etc/init.d/firewall "$R/etc/init.d/"
cp firewall4/root/etc/config/firewall "$R/etc/config/"
echo "$T" > "$P/release"
