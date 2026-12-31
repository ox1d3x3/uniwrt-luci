#!/usr/bin/env bash
# Run inside the release-specific OpenWrt SDK image.
set -euo pipefail
# /cache is kept between CI runs. The SDK (250 MB, never changes) comes from a public
# mirror that can take 20 minutes on a bad day. setup.sh still checks OpenWrt's
# signature and the checksum every time, whether the file is new or kept.
if [ -d /cache ]; then
    mkdir -p /cache/sdk /cache/dl "$HOME/shim"
    cat > "$HOME/shim/wget" <<'WGET'
#!/bin/bash
# setup.sh calls: wget -nv HOST/PATH [-O FILE], with or without https://
args=("$@"); url="" out=""
while [ $# -gt 0 ]; do case "$1" in -O) out="$2"; shift ;; -*) ;; *) url="$1" ;; esac; shift; done
case "$url" in http*) ;; *) url="https://$url" ;; esac
out="${out:-${url##*/}}"; keep="/cache/sdk/${out##*/}"
if [ ! -s "$keep" ]; then
    # below 1 MB/s for 20 s: ask again and go on from there, maybe from another mirror
    for try in 1 2 3 4 5 6; do
        curl -fsSL -C - --connect-timeout 20 --speed-limit 1000000 --speed-time 20 -o "$keep.part" "$url" && mv "$keep.part" "$keep" && break
        echo "[sdk] try $try for ${out##*/} was slow or failed" >&2
    done
    rm -f "$keep.part"
fi
[ -s "$keep" ] && cp "$keep" "$out" && exit 0
/usr/bin/wget "${args[@]}" && cp "$out" "$keep"
WGET
    chmod +x "$HOME/shim/wget"
fi
if [ -f setup.sh ]; then PATH="$HOME/shim:$PATH" bash setup.sh; fi
if [ -d /cache ]; then rm -rf dl; ln -s /cache/dl dl; fi
sed -e 's,https://git.openwrt.org/feed/,https://github.com/openwrt/,' \
    -e 's,https://git.openwrt.org/project/,https://github.com/openwrt/,' \
    -e 's,https://git.openwrt.org/openwrt/,https://github.com/openwrt/,' \
    feeds.conf.default | grep -vE ' (routing|telephony|video) ' > feeds.conf   # LuCI needs none of these
# Feed indexing and package preparation may write into the feed directory.
feed_dir="$(mktemp -d)"
cp -R "/feed/$PACKAGE" "$feed_dir/"
# Full edition add-on, built from the same tree and version.
FULL="${PACKAGE}-full"
cp -R "/feed/$FULL" "$feed_dir/"
cp "/feed/$PACKAGE/ucode/template/themes/uniwrt/version" "$feed_dir/$FULL/version"
test -s "$feed_dir/$FULL/htdocs/luci-static/uniwrt/geo/geo.bin.gz" || { echo "geo.bin.gz missing: run scripts/make-geo.py first" >&2; exit 1; }
test -s "$feed_dir/$FULL/htdocs/luci-static/uniwrt/makers.bin.gz" || { echo "makers.bin.gz missing: run scripts/make-makers.py first" >&2; exit 1; }
echo "src-link $FEEDNAME $feed_dir" >> feeds.conf
./scripts/feeds update -a
./scripts/feeds install -p "$FEEDNAME" "$PACKAGE" "$FULL"
# Translations: LuCI language code (po/ directory) -> package suffix
langs=(zh_Hans:zh-cn es:es)
langpkgs=()
printf 'CONFIG_PACKAGE_%s=m\nCONFIG_PACKAGE_%s=m\n' "$PACKAGE" "$FULL" >> .config
for l in "${langs[@]}"; do
    langpkgs+=("luci-i18n-uniwrt-${l#*:}")
    printf 'CONFIG_LUCI_LANG_%s=y\nCONFIG_PACKAGE_luci-i18n-uniwrt-%s=m\n' "${l%%:*}" "${l#*:}" >> .config
done
make defconfig
for pkg in "$PACKAGE" "$FULL" "${langpkgs[@]}"; do
    grep -Eq "^CONFIG_PACKAGE_${pkg}=[ym]$" .config
done
for pkg in "$PACKAGE" "$FULL"; do
    # thousands of lines nobody reads, unless it fails
    make -j"$(nproc)" "package/$pkg/compile" V=s > "/tmp/$pkg.log" 2>&1 || {
        grep -nE 'error|Error|No such file' "/tmp/$pkg.log" | tail -20; tail -40 "/tmp/$pkg.log"; echo "::error::building $pkg failed"; exit 1; }
    echo "[sdk] $pkg built"
done
for pkg in "$PACKAGE" "$FULL" "${langpkgs[@]}"; do
    mapfile -t files < <(find bin/packages -type f -name "${pkg}[-_][0-9]*.$EXT")
    if [ "${#files[@]}" -ne 1 ]; then
        echo "Expected one $pkg .$EXT package, found ${#files[@]}" >&2
        exit 1
    fi
    asset=${files[0]##*/}
    if [[ "$pkg" != "$PACKAGE" && "$pkg" != "$FULL" && "$EXT" == ipk ]]; then
        # The two SDKs can assign the same PO version. Keep both release assets.
        asset="${asset%_all.ipk}_openwrt-${SDK_RELEASE}_all.ipk"
    fi
    cp "${files[0]}" "/out/$asset"
done
