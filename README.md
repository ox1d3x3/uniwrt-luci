<div align="center">

<img src="luci-theme-uniwrt/htdocs/luci-static/uniwrt/img/uniwrt-logo.svg" width="84" alt="UniWRT logo">

# UniWRT Portal

**A clean, controller-style theme for the OpenWrt LuCI web interface.**

Icon sidebar · live dashboard · network map · light, dark and auto modes · one small package, zero external requests.

[![Build](https://github.com/ox1d3x3/uniwrt-luci/actions/workflows/build.yml/badge.svg)](https://github.com/ox1d3x3/uniwrt-luci/actions/workflows/build.yml)
[![Release](https://img.shields.io/github/v/release/ox1d3x3/uniwrt-luci?color=006fff)](https://github.com/ox1d3x3/uniwrt-luci/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/ox1d3x3/uniwrt-luci/total?color=006fff&label=downloads)](https://github.com/ox1d3x3/uniwrt-luci/releases)
[![Stars](https://img.shields.io/github/stars/ox1d3x3/uniwrt-luci?color=006fff)](https://github.com/ox1d3x3/uniwrt-luci/stargazers)
[![License](https://img.shields.io/github/license/ox1d3x3/uniwrt-luci?color=blue)](./LICENSE)
![OpenWrt](https://img.shields.io/badge/OpenWrt-23.05%20%7C%2024.10%20%7C%2025.12-orange)

[Screenshots](#screenshots) · [Install](#installation) · [Configure](#configuration) · [FAQ](#faq) · [Build](#building-from-source) · [Releases](https://github.com/ox1d3x3/uniwrt-luci/releases/latest)

<br>

<img src="docs/screenshots/dashboard-dark.png" width="100%" alt="UniWRT dashboard in dark mode">

</div>

### Quick install

Run on your router over SSH — installs or updates to the latest release ([standalone](#standalone-install-recommended), so firmware upgrades keep working). It shows your router's details and asks which [edition](#editions-standard-and-full) to install:

```sh
wget -T 20 -O /tmp/uniwrt-apply.sh https://github.com/ox1d3x3/uniwrt-luci/releases/latest/download/uniwrt-apply.sh && sh /tmp/uniwrt-apply.sh
```

If it stops at *Connecting to … Connection timed out* while the router otherwise has Internet, OpenWrt's built-in downloader is having trouble with github.com on your router. Use curl instead (install it with `apk add curl` on 25.12, or `opkg update && opkg install curl` on 23.05 / 24.10). The installer then uses curl for its own downloads too:

```sh
curl -fsSL -o /tmp/uniwrt-apply.sh https://github.com/ox1d3x3/uniwrt-luci/releases/latest/download/uniwrt-apply.sh && sh /tmp/uniwrt-apply.sh
```

---

## What's new

- **v2.10.1 — patient with a busy router.** The header waits for an answer before it asks again, so pages stay usable while the router is busy. *Upgrade all* follows upgrades that take longer than a minute and shows how they really ended.
- **v2.10.0 — who made it.** In the [Full edition](#editions-standard-and-full) the Network Map shows the maker of every device: a device without a name says *Espressif* or *Hikvision* instead of only an address. Dev Logs notes when the router is busy for a while.
- **v2.9.2 — less work for the router.** The Network Map and the Overview ask for device names, Wi-Fi networks and interfaces only when they can have changed, and pages open with fewer requests.
- **v2.9.1 — safer smart-home Wi-Fi, guests and backups.** Fixes from an audit of 2.6 to 2.9: the smart-home Wi-Fi can't come back without its rules after an undone change, a firmware upgrade or a restored backup, *no Internet* has no way around it any more, and it now says which package it needs (`kmod-nft-bridge`); a backup leaves out private keys under any file name.
- **v2.9.0 — help for devices that move, with OPNsense.** [UniSense](https://github.com/ox1d3x3/unisense) 1.53 can tell this access point about your others with the same Wi-Fi. A device that asks gets the list and decides by itself; none is moved. [How it works](#with-an-opnsense-firewall-unisense).
- **v2.8.0 — old WPA networks, from OPNsense.** [UniSense](https://github.com/ox1d3x3/unisense) 1.52 shows which of this access point's networks still allow WPA and can change them to WPA2 or WPA3 with the password they have. It can also switch this router's lights off at night and restart it once a week, if you want that. [How it works](#with-an-opnsense-firewall-unisense).
- **v2.7.0 — backups and updates from OPNsense.** [UniSense](https://github.com/ox1d3x3/unisense) 1.50 can fetch this access point's settings as one file and install a new UniWRT when you press the button. [How it works](#with-an-opnsense-firewall-unisense).
- **v2.6.0 — smart-home Wi-Fi from OPNsense.** [UniSense](https://github.com/ox1d3x3/unisense) 1.49 can keep TVs, plugs and cameras on a Wi-Fi of their own: they answer your devices, but can't open anything on your computers, phones or firewall. No VLAN needed. [How it works](#with-an-opnsense-firewall-unisense).
- **v2.5.0 — Safer guest Wi-Fi, and reports that find problems.** Guest rules load again after a firmware upgrade, and a bad Wi-Fi change is undone even after a power cut. A Dev Logs report now says first what stands out: radios, channels, cables, guest network, memory.
- **v2.4.0 — health and controls in OPNsense.** [UniSense](https://github.com/ox1d3x3/unisense) 1.48 shows this access point's processor, memory, storage, temperature and network ports, and can restart only its Wi-Fi, blink or switch off its lights and read its log. [How it works](#with-an-opnsense-firewall-unisense).
- **v2.3.0 — guest Wi-Fi from OPNsense.** [UniSense](https://github.com/ox1d3x3/unisense) 1.47 can now make a guest Wi-Fi on this access point in one tap: Internet only, no VLAN needed, with an end and a speed limit. [How it works](#with-an-opnsense-firewall-unisense).
- **v2.2.1 — Clearer Dev Logs reports.** Requests blocked by an antivirus or a lost connection no longer count as speed, and the report says how to get the missing part.
- **v2.2.0 — run this access point from OPNsense.** With [UniSense](https://github.com/ox1d3x3/unisense) 1.46 you can change its Wi-Fi networks, passwords and channels, block devices and restart it from the firewall, once you allow that here. [How it works](#with-an-opnsense-firewall-unisense).
- **v2.1.1 — Package installs keep their settings.** Updating UniWRT as a package on OpenWrt 23.05 and 24.10 no longer resets it, and removing the package cleans up after itself.
- **v2.1.0 — works with UniSense.** For access points behind an OPNsense firewall with [UniSense](https://github.com/ox1d3x3/unisense): connect with one button, and every Wi-Fi device appears under its access point on the firewall's map, while this router's own map shows the names and addresses OPNsense knows. [How it works](#with-an-opnsense-firewall-unisense).
- **v2.0.68 — Fixes from the first Dev Logs reports.** Renamed devices stay out of the report, *Update OpenWrt* selects the new version, and new pages appear in the menu right after an update.
- **v2.0.67 — Dev Logs.** See how fast and stable UniWRT runs on your router, and export a report to attach to an issue when something is slow or breaks. Recorded in your browser, so it adds no load on the router.
- **v2.0.66 — updates on the home page.** A new Updates card shows UniWRT and OpenWrt versions side by side. The router checks for both every night at 12 am, warns you with the details, and lets you start the update with a click.
- **v2.0.65 — data usage on the Network Map.** See how much each device downloaded and uploaded, the total through your router, and facts such as the biggest user and weak Wi-Fi signals.
- **v2.0.64 — update from the dashboard.** UniWRT tells you when a new version is out and [updates itself with one click](#updating-from-luci-ota), the way you installed it. Risky updates are refused with the reason. Also: safer installs that put the old version back if copying fails.
- **v2.0.63 — smoother Live Throughput graph.** The graph fills the whole box from the moment the Overview opens, with no empty strip on the left, and scrolls smoothly while its history builds up.
- **v2.0.62 — fixes.** Pages from other LuCI apps that use LuCI's standard theme colours, such as luci-mod-dashboard, now follow UniWRT's dark mode, and the Traffic Map has proper spacing between the map and the table.
- **v2.0.61 — smarter installer.** The installer now tells a main router from an access point, recommends Standard or Full for your router with the reason, checks free flash first, and has an **Advanced** menu for package installs, specific versions and keeping your current theme.
- **v2.0.60 — Full edition and Traffic Map.** A new optional [Full edition](#editions-standard-and-full) adds the Traffic Map: where your internet traffic goes, by country, live on a world map. Plus the **Internet light** in the header (green online, red offline) and the installer menu.

Every release is on the [Releases](https://github.com/ox1d3x3/uniwrt-luci/releases) page.

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/dashboard-light.png" alt="Dashboard in light mode"></td>
    <td width="50%"><img src="docs/screenshots/sidebar-collapsed.png" alt="Dashboard with the sidebar collapsed to an icon rail"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Light mode</b></sub></td>
    <td align="center"><sub><b>Collapsed icon rail</b></sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/network-map.png" alt="Network Map showing Wi-Fi and LAN devices with live traffic"></td>
    <td width="50%"><img src="docs/screenshots/network-map-device.png" alt="Device details with a choice of icons"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Network Map</b></sub></td>
    <td align="center"><sub><b>Rename any device and pick its icon</b></sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/network-usage.png" alt="Data used by each device, with totals and a summary"></td>
    <td width="50%"><img src="docs/screenshots/network-usage-light.png" alt="Data used by device in light mode"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Data used by device</b></sub></td>
    <td align="center"><sub><b>Data used by device, light mode</b></sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/config-page.png" alt="Firewall port forwards page with an unsaved-changes badge"></td>
    <td width="50%"><img src="docs/screenshots/settings.png" alt="UniWRT theme settings page"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Standard LuCI pages, fully styled</b></sub></td>
    <td align="center"><sub><b>Theme settings</b></sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/traffic-map.png" alt="Traffic Map: a world map of where internet traffic goes, by country"></td>
    <td width="50%"><img src="docs/screenshots/traffic-map-light.png" alt="Traffic Map in light mode"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Traffic Map (Full edition)</b></sub></td>
    <td align="center"><sub><b>Traffic Map, light mode</b></sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/update.png" alt="Update dialog showing the installed and new version"></td>
    <td width="50%"><img src="docs/screenshots/update-rejected.png" alt="A risky update is refused with the reasons"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>One-click updates</b></sub></td>
    <td align="center"><sub><b>Risky updates are refused, with the reason</b></sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/updates-card.png" alt="Overview with an update notice and the Updates card for UniWRT and OpenWrt"></td>
    <td width="50%"><img src="docs/screenshots/update-openwrt.png" alt="OpenWrt update dialog with version, kind of release and warnings"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>UniWRT and OpenWrt updates on the home page</b></sub></td>
    <td align="center"><sub><b>OpenWrt update details</b></sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/devlogs.png" alt="Dev Logs with slowest pages, requests and errors"></td>
    <td width="50%"><img src="docs/screenshots/devlogs-report.png" alt="Report preview before downloading it"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Dev Logs</b></sub></td>
    <td align="center"><sub><b>The report is shown before you share it</b></sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/login.png" alt="Login page"></td>
    <td width="50%"><img src="docs/screenshots/mobile.png" alt="Dashboard and menu on a phone"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Sign-in page</b></sub></td>
    <td align="center"><sub><b>Phones and tablets</b></sub></td>
  </tr>
</table>

---

## Features

**Navigation**
- Sidebar that collapses to a slim icon rail — click any icon to jump straight to that section
- Sticky sub-navigation for the current section, and a menu that remembers its state between pages
- Optionally open every menu section at once instead of only the current one
- In single-section mode, opening a section closes its siblings; expanded mode lets sections toggle independently
- Off-canvas menu on phones and tablets
- UniWRT's overview, network map and settings links appear only in UniWRT's navigation; its settings page is available only while UniWRT is active

**Dashboard**
- System, CPU usage, memory and uptime at a glance, with the chip temperature where the router has a sensor
- Network interfaces with the number of active connections, and wireless networks with how many devices are on each and how busy each Wi-Fi channel is
- **Check Internet** button: pings the gateway (on an access point, the main router) and `1.1.1.1`, looks up `openwrt.org` with the router's own DNS, and says which step fails. It only runs when you press it
- Connected clients: Wi-Fi stations first with their signal, including stations on other access points when usteer is installed, plus the busiest Wi-Fi devices right now with their live speed
- Flash, RAM and swap usage
- Live WAN throughput with a five-minute download/upload graph, peak, last-24-hour and since-boot totals
- Smooth live figures: numbers count, bars glide and the traffic graph scrolls continuously; the uptime card ticks every second. **Enhanced animation** (on automatically for routers with 2+ CPU cores, adjustable under *System → UniWRT Theme*) refreshes CPU, memory and traffic every 2 s instead of 5 s
- Quick-action tiles for the pages you use most

**Network Map**
- Live map of your network: Internet → router → each Wi-Fi network and the LAN → every connected device
- Animated links show where traffic is flowing right now, with per-device speed, signal and connection time
- **Data used by device**: download, upload and total for each device, biggest first, plus the total through the router and a summary (biggest user, busiest now, weak signals, last to join). Wi-Fi devices are counted since they last connected; wired devices since the router started, when they have a LAN port to themselves
- Shows which LAN port each wired device is plugged into, and works on access points too: behind another router it shows that router as the uplink and looks up device IP addresses itself
- Device types detected automatically: phones (including iPhones and Androids that hide their real address), tablets, laptops, computers, TVs, cameras, smart plugs, printers, NAS boxes, consoles and more
- Tap any device to rename it or pick its icon (CCTV, TV, appliance, IoT, …); choices are saved on the router and kept across upgrades
- Full edition: who made each device, from the public [IEEE registry](https://standards.ieee.org/products-programs/regauth/) (55,000 address ranges, refreshed with every release, by way of [oui-data](https://github.com/silverwind/oui-data)). Your browser looks it up in a file on your router, so no address leaves your network. Phones that hide their real address have no maker
- Disconnect a Wi-Fi device, or block it from every Wi-Fi network of the router (saved in the standard Wi-Fi MAC filter, so it survives restarts). Blocked devices are listed at the top of the map, where they can be allowed again
- Built for low-end routers: one small batched request per refresh, nothing polled when the page is closed or the tab is in the background, all drawing done in your browser

**With an OPNsense firewall** — [UniSense](#with-an-opnsense-firewall-unisense)
- One button connects an access point to UniSense: its Network Map places every Wi-Fi device under the right access point, with network, band, signal and link speed
- This router's own map shows the device names and addresses the firewall knows, which an access point cannot find out itself

**Traffic Map** — Full edition
- World map of where this router's internet traffic goes right now: countries light up by how much they carry, with animated arcs from your country to the busiest ones
- Live download and upload, countries, connections, and a table of the top countries with speed, data transferred and connection count
- The router only reads its connection table, only while the page is open; the country lookup, the map and the animation all run in your browser. No address ever leaves your network
- Country data: [IP Geolocation by DB-IP](https://db-ip.com) (CC BY 4.0), refreshed with every release; map: Natural Earth (public domain)
- On an access point the main router handles internet traffic, so the map stays mostly empty there

**Appearance**
- Light, dark, or automatic (follows your operating system), switchable from the header
- Separate accent colours for light and dark mode
- Adjustable base font size
- Simplified Chinese and Spanish translations for the theme's settings, dashboard, network map and sign-in screens
- No flash of the wrong theme while a page loads

**Updates (OTA)**
- **Updates card** on the Overview: your UniWRT and OpenWrt versions, whether they are current, and a button to check or update. The router looks for new versions every day at 12 am
- **OpenWrt updates**: shows the new version, what kind of release it is and what to watch out for, then opens OpenWrt's own Attended Sysupgrade with the search started. Refused with the reason when it would be risky
- An **Update** button in the header and a notice on the Overview when a new version is out: click, read what is new, update. No SSH needed
- Detects how UniWRT is installed (standalone or package, Standard or Full, which translations) and updates exactly that; your settings and chosen theme stay as they are
- Checks first whether the update is safe on this router, and refuses with the reason if it is not
- Nothing installs without your click, and the check can be switched off

**Dev Logs** — *System → UniWRT Dev Logs*
- Slowest pages and requests, freezes, errors and router load, recorded in your browser while you use LuCI
- A short speed test, and detailed recording (every request, frame rate, memory) that stops by itself after 24 hours
- One-click report with a snapshot of the router, shown in full before you download it. Nothing is sent anywhere
- *Look at this first*: the router checks its Wi-Fi, ports, guest network, memory and storage, and says what stands out

**Software page**
- **Upgrade all** button on *System → Software → Updates* (OpenWrt 25.12+, apk): upgrades every package with an update in one go, with the package count and a confirmation first. It runs the page's own `apk upgrade` helper. With opkg (23.05 / 24.10) it is not offered, because OpenWrt warns that upgrading every package there can break a router.

**Under the hood**
- Live status bar in the header: an **Internet light** (green when the router can reach the internet, red when it cannot), CPU, memory, throughput and uptime. The light reuses its last answer across pages and also shows on the Network Map's router
- Every stock LuCI component styled — tables, tabs, dialogs, tooltips, badges, progress bars, validation states — with checkboxes rendered as switches
- Settings stored in UCI (`/etc/config/uniwrt`) and kept across upgrades
- Architecture-independent `.ipk` and `.apk` packages
- Fully self-contained: no web fonts, no CDNs, no telemetry. The only outside traffic is the Internet light (one ping to `1.1.1.1`, or `8.8.8.8` if that fails, every 30 seconds while LuCI is open in a visible tab), the update check (small version files from GitHub and openwrt.org, once a day at 12 am), and the Internet check when you press it. The first two can be switched off

---

## Installation

There are two ways to install UniWRT. Both install exactly the same files — the difference is whether the theme is registered with the package manager, which decides whether **Attended Sysupgrade** keeps working.

| | Standalone (recommended) | Package (`.apk` / `.ipk`) |
|---|---|---|
| Attended Sysupgrade (LuCI page and `owut`) | ✅ Works | ❌ Fails until you remove the theme from the request |
| After a firmware upgrade with *Keep settings* | ✅ Theme is still installed | ❌ Theme is gone and must be reinstalled |
| Update | **Update** button in LuCI, or run the script again | **Update** button in LuCI, or `apk add` / `opkg install` the new file |
| Uninstall | `sh uniwrt-apply.sh --uninstall` | `apk del` / `opkg remove` |

### Editions: Standard and Full

| | Standard (recommended) | Full |
|---|---|---|
| Dashboard, Network Map, live header, themes, settings | ✅ | ✅ |
| Traffic Map (countries on a world map) | — | ✅ |
| Device makers on the Network Map | — | ✅ |
| Extra flash | — | about 2.3 MB |
| Best for | any router | 2+ CPU cores and 128 MB+ RAM, routing your internet connection |

Run in a terminal, the installer looks at the router first: model, OpenWrt version, CPU cores, RAM, free flash, what is installed, and whether this box is the **main router** (its internet route leaves through a NAT/masquerading firewall zone) or an **access point** behind another router. It then recommends an edition and says why in one line — Full on a main router with 2+ cores and enough RAM and flash, Standard everywhere else — and warns when Full is a poor fit.

```
  1) Install Standard edition
  2) Install Full edition  (recommended)
  3) Advanced — package install, a specific version, keep current theme
  4) Status — check the installed files
  5) Remove UniWRT
  0) Exit
```

**Advanced** covers everything else: install as an apk/opkg package (downloaded and checksum-verified for your OpenWrt version), install or roll back to a specific version, or install without switching the active theme. Each asks which edition. Updates keep the edition you picked; switching back to Standard removes the Full files. The installer refuses before changing anything if the files would not fit in the free flash.

The Full edition turns on per-connection byte counting (`net.netfilter.nf_conntrack_acct=1`), which the Traffic Map needs.

### Standalone install (recommended)

Paste this one line into an SSH session on the router. Works on OpenWrt 23.05, 24.10 and 25.12:

```sh
wget -T 20 -O /tmp/uniwrt-apply.sh https://github.com/ox1d3x3/uniwrt-luci/releases/latest/download/uniwrt-apply.sh && sh /tmp/uniwrt-apply.sh
```

It fetches the installer from the latest release, which then downloads the theme, verifies it against the release's `SHA256SUMS`, installs it and activates it. Run the same line again any time to update to the newest release. If UniWRT is already installed as a package, it switches it over to a standalone install and keeps your settings.

| Command | What it does |
|---|---|
| `sh uniwrt-apply.sh` | In a terminal: show the menu. Otherwise install, or update to the latest release, and make UniWRT the active theme |
| `sh uniwrt-apply.sh --standard` / `--full` | Install or update that edition without the menu |
| `sh uniwrt-apply.sh --package [--full]` | Install as an apk/opkg package instead (downloads the right files for your OpenWrt version) |
| `sh uniwrt-apply.sh --keep-theme` | Update UniWRT's files but leave LuCI on whichever theme it is using |
| `sh uniwrt-apply.sh --version v2.0.39` | Install a specific release |
| `sh uniwrt-apply.sh --file /tmp/luci-theme-uniwrt-standalone.tar.gz` | Install from a downloaded archive (no internet needed on the router). For `--full`, put `luci-theme-uniwrt-full.tar.gz` from the same release next to it |
| `sh uniwrt-apply.sh --status` | Show the installed version, how it is installed, and check that every file is present |
| `sh uniwrt-apply.sh --uninstall` | Remove UniWRT and switch LuCI back to Bootstrap |

<details>
<summary><b>How it works</b></summary>
<br>

Attended Sysupgrade asks OpenWrt's build servers for a firmware image containing every installed **package**. The servers only know packages from the official feeds, so a theme installed from a downloaded package makes the request fail.

The standalone install copies the theme's files into place without registering a package, so the upgrade request never mentions it. When switching from the package, the script removes it and then checks the package database — the same files the upgrade tools read — to confirm it is really gone. It records the files in `/lib/upgrade/keep.d/uniwrt-standalone` — OpenWrt's standard list of extra files to keep — so `sysupgrade` carries the theme and your settings into the new firmware whenever *Keep settings* is enabled. The archive uses the same built theme files as the `.ipk` and also bundles UniWRT's Simplified Chinese and Spanish catalogs for standalone installs.
</details>

### Updating from LuCI (OTA)

From v2.0.64 on, UniWRT updates itself from the web interface. When a new version is out, an **Update** button appears in the header. You can also look yourself under *System → UniWRT Theme → Check for updates*.

The update downloads the new release's own installer, verifies it against the release's `SHA256SUMS`, and installs the same type and edition you have now. A standalone install keeps the old files in memory until the new ones are verified, and puts them back if anything fails to copy.

It is **refused, with nothing changed**, when it would be risky:

| Reason | |
|---|---|
| OpenWrt version | The release was not tested with it (snapshots included) |
| Space | Not enough free flash, or not enough free memory to unpack safely |
| Storage | Read-only, or running from RAM (failsafe, or still starting up) |
| Busy | Another package installation or firmware upgrade is running |
| Installation | UniWRT is installed twice, or was built into the firmware |
| Other packages | `apk` / `opkg` would also change packages that are not UniWRT's |
| The release | The author marked it as needing a manual update, or your version is too old to jump to it |

After updating **to** v2.0.64 by hand, sign out of LuCI and in again once, so your session gets permission to use the button.

### OpenWrt updates and the nightly check

The installer adds one line to the router's scheduled tasks (`/etc/crontabs/root`), which runs the check at 12 am in the router's time zone, spread over the first five minutes so that not every router asks at the same second. Uninstalling removes the line again, and other scheduled tasks are left alone. With *Tell me about new versions* off, the check does nothing.

UniWRT never flashes firmware itself. For an OpenWrt update it checks that a firmware for your model exists, that UniWRT is tested with that OpenWrt series and is installed standalone, and then hands over to OpenWrt's own **Attended Sysupgrade**, which builds the firmware with your packages and asks before installing. Snapshot builds have no version number to compare, so they are not checked.

### With an OPNsense firewall (UniSense)

[UniSense](https://github.com/ox1d3x3/unisense) is an OPNsense theme by the same author, with a Network Map of its own. A firewall cannot see Wi-Fi, and an access point does not know device names. Connected, each tells the other what it is missing, and if you allow it, you run the access point's Wi-Fi from the firewall.

1. On the access point: *System → UniWRT Theme → UniSense firewall*. Choose **Connect and manage from UniSense** or **Connect, look only**, and copy the code.
2. In OPNsense: *Lobby → Wi-Fi → Access points* (UniSense 1.46 or newer; in 1.45 *Lobby → Network Map → Access points*). Paste it and press **Connect**.

Connected before UniWRT 2.2? Press **Allow managing** there; the code stays the same. Repeat for every access point. It works for any number up to 16, on OpenWrt 23.05, 24.10 and 25.12.

**What UniSense may do.** The button makes a separate account called `unisense` with a random key, of which only a hash is stored. Until you allow managing, it may make two calls and is refused everything else:

| Call | |
|---|---|
| `unisense.ap status` | Read: this router's model, versions, uptime, load and memory, its Wi-Fi network names and channels, the MAC address, signal, link speed and byte count of each connected device, and the MAC addresses plugged in behind it |
| `unisense.ap names` | Write: the names and addresses of your devices, kept in memory for this router's own map |

With managing allowed, also these:

| Call | |
|---|---|
| `unisense.ap wifi`, `iwinfo` | Read: the Wi-Fi settings (without passwords), the channels and power the radios can do, other networks nearby |
| `unisense.ap wifi_set`, `wifi_keep`, `wifi_undo` | Change Wi-Fi networks and radios |
| `unisense.ap guest` | Make, change or remove the guest network (its own addresses and firewall rules) |
| `unisense.ap home` | Make, change or remove the rules of the smart-home Wi-Fi |
| `unisense.ap wifi_key` | Read the password of one network, when you press *Show* or *Share* in UniSense |
| `unisense.ap block`, `kick` | Keep devices off the Wi-Fi, or make one connect again |
| `unisense.ap reboot` | Restart the router |
| `unisense.ap tool` | Restart only the Wi-Fi, blink or switch the lights, read the last 300 lines of the log |
| `unisense.ap roam` | Write, in memory only: which other access points have the same networks (802.11k and v), for a device that asks. `own` returns what the others need to know of this one, `off` empties the list |
| `unisense.ap backup` | Read: the settings in one file, with the Wi-Fi passwords and whatever else `/etc/config` has (a WireGuard key or an Internet password, for example), but without this router's sign-ins and the files with private keys |
| `unisense.ap update` | Look for new versions, or start UniWRT's own updater |

- **Guest Wi-Fi.** The guest network lives in this access point: its own bridge (`br-usguest`), addresses, DNS and firewall rules, all named `usguest` or `unisense_guest`. Guests reach the Internet through this router's own address, and no private address: not your devices, not this router's pages, not each other. A guest Wi-Fi is only accepted while those rules are loaded, and routing rules keep private addresses out of reach even if the firewall is stopped. It needs nftables and dnsmasq, which OpenWrt has by default. Deleting the guest Wi-Fi in UniSense, or removing this package, takes all of it away.
- **Smart-home Wi-Fi.** Its devices stay in your home network, and this router filters what passes between them and the rest where they enter its bridge (nftables, table `bridge unisense_home`, interfaces `ushome0`, `ushome1`, …). They get DHCP, DNS and, if you allow it, the Internet; at home they can only answer: a connection or question from one of your devices, or a search for devices. They can't claim the address of the firewall or of another device, or hand out addresses. IPv6 is kept out. The settings are in `/etc/config/unisense`. It needs the package `kmod-nft-bridge`, which OpenWrt does not have by itself: `apk update && apk add kmod-nft-bridge`, or on 23.05 and 24.10 `opkg update && opkg install kmod-nft-bridge`. Without its rules this Wi-Fi is switched off, also at the next start, and also on a new firmware or a router with your backup where UniWRT is not installed (the same goes for the guest Wi-Fi).
- **What this can't stop.** Smart devices on the same access point reach each other. A hacked one that copies the hardware address (MAC) of another device can take that device's place in your network. And for this router the public address of your firewall is a part of the Internet: if the firewall's own pages answer there from inside, guests and smart devices with Internet can open the sign-in page. A rule on the firewall's LAN that blocks the *WAN address* closes that.
- **A change that goes wrong is undone by the router itself.** It keeps a copy of the settings and puts it back after 90 seconds (longer on radar channels), unless UniSense has seen every network come back up. If the router is switched off before that, it puts the settings back when it starts.
- **A block ends by itself** within minutes when the firewall is gone, so nobody is locked out by a firewall that is off.
- **Managing needs HTTPS** and the certificate from the code; without it the router refuses.
- **Look only** and **Disconnect** on the same page end the access at once, also for a session that is still open.

The router asks nothing by itself and sends nothing to the internet; UniSense asks it (1.45: every 30 seconds while its map is open; 1.46: also once a minute for the Wi-Fi history).

**Without UniWRT.** Any OpenWrt access point with LuCI can connect too. Run this on it over SSH and paste the code it prints (add `--look` at the end if UniSense should not manage it):

```sh
wget -T 20 -O /tmp/unisense-connect.sh https://github.com/ox1d3x3/uniwrt-luci/releases/latest/download/unisense-connect.sh && sh /tmp/unisense-connect.sh
```

`sh /tmp/unisense-connect.sh --remove` undoes it. UniSense shows the same for such an access point; the names on the router's own map are part of UniWRT.

### Reporting a slow or unstable router

1. Open *System → UniWRT Dev Logs*. If the problem comes and goes, press **Record in detail for 24 hours** and use LuCI as usual until it happens.
2. Press **Create report**, read through it, and press **Download**.
3. Press **Open issue page** and drop the file into the form.

Recording happens in the browser and stays there: totals per page and request, errors, and anything slow. It never contains what a request returned. For the report, the router adds its model, versions, load, memory, storage, UniWRT settings, installed LuCI apps, the names of the busiest programs, and log lines about the web interface, Wi-Fi, memory and storage. It also checks its Wi-Fi radios, network ports, UniSense connection and guest network, and lists what stands out under *Look at this first*. Addresses, Wi-Fi names, device names and the hostname are replaced on the router, before anything reaches the browser. GitHub issues are public, so please look through the file before attaching it.

LuCI does nothing while no page is open, and neither does Dev Logs: it is not a background service on the router.

### Package install

Download the package for your OpenWrt release from the [latest release](https://github.com/ox1d3x3/uniwrt-luci/releases/latest), copy it to the router (for example to `/tmp`), then install it:

| OpenWrt | Package manager | File |
|---|---|---|
| **25.12** and newer | apk | `luci-theme-uniwrt-<version>-r<build>.apk` |
| **24.10** | opkg | `luci-theme-uniwrt_<version>-r<build>_all.ipk` |
| **23.05** | opkg | `luci-theme-uniwrt_<version>_all.ipk` |

```sh
# OpenWrt 25.12 and newer
apk add --allow-untrusted /tmp/luci-theme-uniwrt-[0-9]*.apk

# OpenWrt 23.05 / 24.10
opkg install /tmp/luci-theme-uniwrt_*_all.ipk
```

For the **Full edition**, also install `luci-theme-uniwrt-full` from the same release (`luci-theme-uniwrt-full-<version>-r<build>.apk`, or `luci-theme-uniwrt-full_<version>…_all.ipk`).

Not sure which you have? Run `command -v apk` on the router — if it prints a path, use the `.apk`. `--allow-untrusted` is needed because the package comes from GitHub rather than a signed OpenWrt feed.

UniWRT follows LuCI's selected language. Translations: **简体中文** (Simplified Chinese) and **Español** (Spanish, by [@Alexeiare21](https://github.com/Alexeiare21)).

| Language | UniWRT package | LuCI's own translation |
|:---|:---|:---|
| 简体中文 | `luci-i18n-uniwrt-zh-cn` | `luci-i18n-base-zh-cn` |
| Español | `luci-i18n-uniwrt-es` | `luci-i18n-base-es` |

The recommended standalone archive already includes both. When installing the theme as a package, also install the UniWRT language package from the same release; for an IPK, pick the file whose name includes your OpenWrt release. Either way, install LuCI's own translation too (e.g. `apk add luci-i18n-base-es`) so the rest of LuCI switches with the theme, then choose the language under *System → System → Language and Style*.

To uninstall the packages, run `apk del luci-i18n-uniwrt-es luci-i18n-uniwrt-zh-cn luci-theme-uniwrt` (25.12+) or `opkg remove …` with the same names (23.05 / 24.10), leaving out any language package you didn't install.

### Selecting the theme

Running the installer makes UniWRT the active theme, including when it is already installed and you switched to another theme in the meantime (add `--keep-theme` to update without switching). Package upgrades through `apk`/`opkg` keep whatever theme you have chosen. To select it yourself, go to *System → System → Language and Style*, or run:

```sh
uci set luci.main.mediaurlbase='/luci-static/uniwrt'
uci commit luci
```

After installing or updating, do one hard refresh in the browser (<kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>R</kbd>, or <kbd>Cmd</kbd>+<kbd>Shift</kbd>+<kbd>R</kbd> on macOS).

---

## Configuration

Open *System → UniWRT Theme* in the web interface, or edit `/etc/config/uniwrt`:

| Option | Values | Default | Description |
|---|---|---|---|
| `mode` | `auto` · `light` · `dark` | `auto` | Default theme mode; `auto` follows the operating system |
| `accent` | `#RGB` or `#RRGGBB` | `#006fff` | Accent colour in light mode |
| `dark_accent` | `#RGB` or `#RRGGBB` | `#4797ff` | Accent colour in dark mode |
| `font_size` | `13` · `14` · `16` · `18` | `14` | Base font size in pixels |
| `status_bar` | `0` · `1` | `1` | Show the live status bar in the header |
| `overview` | `0` · `1` | `1` | Show the UniWRT dashboard in the menu |
| `internet_light` | `0` · `1` | `1` | Green/red Internet light in the header (pings `1.1.1.1` every 30 s while LuCI is open) |
| `devlog` | `0` · `1` | `1` | Record page and request timings and errors in the browser (System → UniWRT Dev Logs) |
| `ota_check` | `0` · `1` | `1` | Look for new UniWRT and OpenWrt versions every day at 12 am and show the update button |
| `rail_collapsed` | `0` · `1` | `0` | Start with the sidebar collapsed on desktop |
| `menu_expanded` | `0` · `1` | `0` | Open one section at a time (0), or start with all sections open and toggle each independently (1) |
| `netmap_interval` | `3` – `60` | `5` | Seconds between Network Map refreshes while the map is open |
| `netmap_animate` | `0` · `1` | `1` | Animate live traffic on the Network Map (browser only) |
| `netmap_discover` | `0` · `1` | `1` | On an access point, ping-sweep the LAN every 5 min while the map is open to learn device IPs |

Invalid values are ignored and the default is used instead.

Example — dark mode with a green accent:

```sh
uci set uniwrt.global.mode='dark'
uci set uniwrt.global.dark_accent='#38cc65'
uci commit uniwrt
```

Device names and icons chosen on the Network Map are stored as `config host` sections in the same file, so they are kept across upgrades too.

The theme toggle in the header and the sidebar collapse button are remembered per browser and take precedence over the defaults above.

---

## FAQ

<details>
<summary><b>Attended Sysupgrade fails with “Impossible package selection: missing (luci-theme-uniwrt)”</b></summary>
<br>

This happens when UniWRT is installed as a **package**. Attended Sysupgrade asks the OpenWrt build servers for an image containing every installed package, and those servers only know packages from the official feeds.

**Fix it for good:** switch to the [standalone install](#standalone-install-recommended). It keeps your settings, removes the package, and from then on upgrades work from both the LuCI page and `owut`, with the theme carried into the new firmware:

```sh
wget -T 20 -O /tmp/uniwrt-apply.sh https://github.com/ox1d3x3/uniwrt-luci/releases/latest/download/uniwrt-apply.sh && sh /tmp/uniwrt-apply.sh
```

**Or, to keep the package,** leave it out of each upgrade and reinstall it afterwards:

1. Enable advanced mode:
   ```sh
   uci set attendedsysupgrade.client.advanced_mode='1'
   uci commit attendedsysupgrade
   ```
2. Reload the Attended Sysupgrade page, remove `luci-theme-uniwrt` from the **Packages** list, then build and flash with *Keep settings* enabled.
3. After the reboot, reinstall the package. Your settings are preserved.

On the command line, `owut upgrade --remove luci-theme-uniwrt` does the same.
</details>

<details>
<summary><b>LuCI is unstyled after a firmware upgrade</b></summary>
<br>

A firmware upgrade removes manually installed packages but keeps `/etc/config`, so LuCI is still set to a theme that is no longer there. Reinstall UniWRT — ideally with the [standalone install](#standalone-install-recommended), which survives future upgrades — or switch back to the stock theme:

```sh
uci set luci.main.mediaurlbase='/luci-static/bootstrap'
uci commit luci
```

A standalone install is only carried over when *Keep settings* is enabled during the upgrade.
</details>

<details>
<summary><b>The install line prints “Connection timed out” or does nothing</b></summary>
<br>

The router can't reach GitHub. The installer retries three times, then tells you the reason it got. Check that the router itself has working internet and DNS (`ping -c 3 github.com`), that its clock is right (`date`), and, if it runs a VPN such as Tailscale or WireGuard, that it isn't sending traffic through an exit node or tunnel that's down. A brief GitHub hiccup usually clears if you try again a minute later.

To install without the router downloading anything, download `uniwrt-apply.sh` and `luci-theme-uniwrt-standalone.tar.gz` from the [latest release](https://github.com/ox1d3x3/uniwrt-luci/releases/latest) on a PC, copy both to the router's `/tmp`, and run:

```sh
sh /tmp/uniwrt-apply.sh --file /tmp/luci-theme-uniwrt-standalone.tar.gz
```
</details>

<details>
<summary><b>The page looks broken or half-updated after upgrading the theme</b></summary>
<br>

The browser is using a cached stylesheet from the previous version. Do one hard refresh (<kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>R</kbd> / <kbd>Cmd</kbd>+<kbd>Shift</kbd>+<kbd>R</kbd>). Assets are versioned per release, so this should only be needed once.
</details>

<details>
<summary><b>A menu entry doesn’t appear or disappear after changing a setting</b></summary>
<br>

LuCI caches its menu. Clear the cache and reload:

```sh
rm -f /tmp/luci-indexcache* /tmp/luci-modulecache/*
```
</details>

<details>
<summary><b>Does the theme make any external requests?</b></summary>
<br>

No fonts, scripts, analytics or telemetry are loaded from anywhere: all assets are served from the router, and every figure on the dashboard comes from your device over `ubus`. The router itself makes three small requests, none of which carry any data about you:

- the **Internet light** pings `1.1.1.1` (or `8.8.8.8`) every 30 seconds while LuCI is open in a visible tab
- the **update check** downloads small version files from this project's GitHub releases and from downloads.openwrt.org every day at 12 am (or when LuCI is next opened, if the router was off). When a new OpenWrt release appears, it also downloads the list of models that release supports; your model is looked up in it on the router
- **Check Internet** runs only when you press it

Switch the first two off under *System → UniWRT Theme*.
</details>

---

## Compatibility

| | |
|---|---|
| **OpenWrt** | 23.05, 24.10, 25.12 and newer |
| **Packages** | `.ipk` (opkg) and `.apk` (apk), architecture-independent |
| **Requirements** | `luci-base` with the ucode template engine (default on all supported releases) |
| **Browsers** | Current Chrome, Edge, Firefox and Safari, desktop and mobile |

Third-party LuCI apps generally work without changes, since UniWRT styles the standard LuCI components they are built from. If one doesn’t render correctly, please [open an issue](https://github.com/ox1d3x3/uniwrt-luci/issues).

---

## Building from source

Every push to `main` runs a static QA gate, builds packages for all supported releases with the OpenWrt SDK, cuts the standalone archive from the 24.10 `.ipk`, tests `uniwrt-apply.sh` against it with the router's own tools, and refreshes the rolling [`nightly`](https://github.com/ox1d3x3/uniwrt-luci/releases/tag/nightly) pre-release.

**Releasing** is automatic: bump the version in [`luci-theme-uniwrt/ucode/template/themes/uniwrt/version`](luci-theme-uniwrt/ucode/template/themes/uniwrt/version) and push to `main`. When CI sees a version that has no `v<version>` tag yet, it tags the commit, publishes the release with all packages, checksums and generated notes, and marks it **Latest**. Pushing a `v*` tag by hand still works too.

To build locally inside an OpenWrt SDK:

```sh
echo "src-link uniwrt /path/to/uniwrt-luci" >> feeds.conf.default
./scripts/feeds update uniwrt
./scripts/feeds install -a -p uniwrt

make menuconfig                              # LuCI → 4. Themes → luci-theme-uniwrt
make package/luci-theme-uniwrt/compile V=s
```

The package is written to `bin/packages/<arch>/uniwrt/`.

<details>
<summary><b>Repository layout</b></summary>
<br>

```
luci-theme-uniwrt/
├── Makefile                         package definition (version read from ucode/.../version)
├── htdocs/luci-static/
│   ├── uniwrt/css/                  cascade.css (light + layout), dark.css (inlined at runtime)
│   ├── uniwrt/img/                  logo
│   └── resources/                   menu and status-bar renderers; dashboard, network map and settings views
├── ucode/template/themes/uniwrt/    header.ut, footer.ut, sysauth.ut, version
└── root/                            default config, uci-defaults, menu and ACL entries
scripts/make-standalone.sh           cuts the standalone archive from the built .ipk
scripts/check-packages.py            makes sure the built packages keep settings and clean up on removal
scripts/make-ota-manifest.sh         writes uniwrt-ota.txt, which the update button reads (settings: .github/ota.conf)
tests/test-apply.sh                  tests uniwrt-apply.sh in a simulated router
tests/unisense/                      tests the UniSense connection on the rpcd, uhttpd and ucode each release ships
scripts/make-connect.sh              builds unisense-connect.sh (the connection for OpenWrt without UniWRT)
tests/setup-openwrt-tools.sh         builds OpenWrt's BusyBox, uci and apk for those tests
qa-static.sh                         static checks run in CI
uniwrt-apply.sh                      on-router installer (standalone / package / uninstall)
```
</details>

---

## Contributing

Bug reports and pull requests are welcome. For rendering issues, please include:

- the page you were on (for example *Network → Firewall → Port Forwards*)
- your OpenWrt version and router model
- the browser you used and a screenshot

Run the static checks before opening a pull request:

```sh
./qa-static.sh
```

Changes to `uniwrt-apply.sh` are tested in CI with `tests/test-apply.sh`, using BusyBox built with OpenWrt's configuration, OpenWrt's `uci`, and the apk version OpenWrt 25.12 ships — including a real migration of the built 25.12 package. Run `tests/setup-openwrt-tools.sh` to get the same tools locally.

## Security

Please don’t report security problems in public issues. Use [private vulnerability reporting](https://github.com/ox1d3x3/uniwrt-luci/security/advisories/new) instead — see [SECURITY.md](./SECURITY.md).

## Changelog

Release notes for every version are on the [Releases](https://github.com/ox1d3x3/uniwrt-luci/releases) page.

---

<div align="center">

Made by [ox1d3x3](https://github.com/ox1d3x3) · Licensed under [Apache 2.0](./LICENSE)

UniWRT is an independent project and is not affiliated with or endorsed by OpenWrt or any network equipment vendor.

If UniWRT is useful to you, a ⭐ helps others find it.

</div>
