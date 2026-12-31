#
# Copyright (C) 2026 ox1d3x3 <https://github.com/ox1d3x3>
#
# UniWRT Portal Full: optional extras for routers with more headroom
# (the Traffic Map, and who made each device on the Network Map). Requires luci-theme-uniwrt.
# This is free software, licensed under the Apache License 2.0.
#

include $(TOPDIR)/rules.mk

LUCI_TITLE:=UniWRT Portal Full - Traffic Map, device makers and other extras for stronger routers
LUCI_DEPENDS:=+luci-theme-uniwrt +rpcd-mod-ucode
LUCI_PKGARCH:=all

PKG_NAME:=luci-theme-uniwrt-full
# build-sdk.sh copies the theme's version file in; ../ works in a source checkout
PKG_VERSION:=$(shell (cat $(CURDIR)/version 2>/dev/null || cat $(CURDIR)/../luci-theme-uniwrt/ucode/template/themes/uniwrt/version) | tr -d '[:space:]')
PKG_RELEASE:=$(if $(THEME_RELEASE),$(THEME_RELEASE),1)
PKG_LICENSE:=Apache-2.0 CC-BY-4.0
PKG_LICENSE_FILES:=
PKG_MAINTAINER:=ox1d3x3 <https://github.com/ox1d3x3>

CONFIG_LUCI_CSSTIDY:=

define Package/luci-theme-uniwrt-full/postinst
#!/bin/sh
[ -n "$${IPKG_INSTROOT}" ] || {
	sysctl -q -p /etc/sysctl.d/90-uniwrt-traffic.conf >/dev/null 2>&1
	/etc/init.d/rpcd reload >/dev/null 2>&1
	rm -rf /tmp/luci-indexcache* /tmp/luci-modulecache 2>/dev/null
}
exit 0
endef

define Package/luci-theme-uniwrt-full/postrm
#!/bin/sh
[ -n "$${IPKG_INSTROOT}" ] || {
	/etc/init.d/rpcd reload >/dev/null 2>&1
	rm -rf /tmp/luci-indexcache* /tmp/luci-modulecache 2>/dev/null
}
exit 0
endef

# luci.mk builds the package at its very end: everything the package should have
# must be defined above this line, or it is silently left out
# (scripts/check-packages.py makes sure of it).
include $(TOPDIR)/feeds/luci/luci.mk

# call BuildPackage - OpenWrt buildroot signature
