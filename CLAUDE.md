# UniWRT: notes for AI assistants

LuCI theme for OpenWrt 23.05, 24.10 and 25.12, for routers that may be slow. Read this instead of exploring the repository; open only the files a task needs.

## Commands (quiet: they print failures and one last line)

| Command | What it does |
|---|---|
| `scripts/dev.sh check` | Static QA and installer tests, about a minute. Before every push. |
| `scripts/dev.sh services` | UniSense connection on OpenWrt's real services, about 5 minutes. After changes to `root/`. Needs root; `ONLY=core` or `ONLY=guests` runs half. |
| `scripts/dev.sh ci` | Waits for the CI run of HEAD. Do not poll by hand or read whole logs. Exit code 2: still running, call it again. |

Do not print `README.md` (45 KB), `tests/unisense/test.py` or CI logs as a whole. Use `grep -n` and line ranges.

## Where things are

| Path | What |
|---|---|
| `luci-theme-uniwrt/htdocs/luci-static/uniwrt/css/cascade.css` | All styles |
| `luci-theme-uniwrt/htdocs/luci-static/resources/*-uniwrt.js` | Menu, header status, updates, Dev Logs, UniSense button |
| `luci-theme-uniwrt/htdocs/luci-static/resources/slow-uniwrt.js` | Names, Wi-Fi networks and interfaces, shared by the pages and asked for rarely |
| `…/resources/view/uniwrt/` | Pages: overview, network map, settings, Dev Logs |
| `luci-theme-uniwrt/ucode/template/themes/uniwrt/` | Header, footer, sign-in, **`version`** |
| `luci-theme-uniwrt/root/usr/libexec/` | `uniwrt-ota` (updates), `uniwrt-report` (Dev Logs, router part) |
| `luci-theme-uniwrt/root/usr/share/uniwrt/diag.uc` | "Look at this first" checks in a report |
| `luci-theme-uniwrt/root/usr/share/rpcd/ucode/unisense-ap` | Everything UniSense may ask or change |
| `luci-theme-uniwrt/root/etc/init.d/unisense-guest` | Guest network and its rules |
| `luci-theme-uniwrt-full/` | Full edition add-on (Traffic Map, device makers). `scripts/make-geo.py` and `make-makers.py` build its data, not in git |
| `uniwrt-apply.sh` | Installer, updater and uninstaller |

## Release

1. New number in the `version` file, `.github/release-notes/<version>.md` for users, one line under *What's new* in `README.md`.
2. `scripts/dev.sh check`, commit, push to `main`, `scripts/dev.sh ci`. CI publishes a version that has no tag yet.
3. A push runs only the jobs its files need (`scripts/ci-plan.sh`); a new version runs all of them. Changes to CI, tests or docs need no new version. Several fixes go in one release.

More than one chat works on `main`: `git fetch` and fast-forward before starting and before pushing.

## Rules

- No change of the look unless asked. No extra work for the router: no new polling, nothing in the background.
- New texts need Spanish and Chinese translations (`po/`), or QA fails.
- A new command for the browser needs an entry in the ACL file; users then have to sign in again.
- ucode: check complete values with `whole(v, /^…$/)`, never `match()`. Since OpenWrt 25.12.7 `^` and `$` also match at a line break.
- `unisense-ap` runs inside rpcd: never call `iwinfo`, `luci-rpc`, `session` or `uci` over ubus from it, or LuCI hangs. The replies of `status` and `names` and the pairing code are read by UniSense: do not change their format.
- Smart-home and guest Wi-Fi: never on the air without their rules. While a Wi-Fi change can be undone (`/tmp/unisense-undo/wireless.*`) their rules must not go. `/etc/uci-defaults/01-unisense-apart` fails on purpose, so it runs at every start and switches them off on a firmware without UniWRT.
- The bridge rules need `kmod-nft-bridge`, which OpenWrt does not ship; Ubuntu's kernel has it, so only `.github/workflows/roaming.yml` (OpenWrt in a virtual machine: restart, power cut, upgrade) shows what a router does.
- Makefiles: `conffiles`, `prerm` and `postrm` go above `include luci.mk`, or they are silently left out.
- The web server hangs up on a program after 60 seconds (`script_timeout`), but the program goes on: see `pkgall-uniwrt.js`. procd newer than OpenWrt 25.12.7's also ends everything a service started when that service stops, so an upgrade of `uhttpd` started from the browser would then be cut off. Check this before supporting the next release.
- Whatever asks the router again and again must return its promise to `poll.add` and never ask while an answer is still due (`tests/test-patience.js`).
- Reports must not contain names, addresses or passwords. Say honestly what was not tested on a real router.
