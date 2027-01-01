#!/usr/bin/env bash
#
# Static QA for luci-theme-uniwrt. Runs in CI (and locally) with no network
# and no OpenWrt SDK. Fails fast on any regression.
#
set -uo pipefail

PKG_DIR="luci-theme-uniwrt"
FULL_DIR="luci-theme-uniwrt-full"
fail=0
note() { printf '  %s\n' "$*"; }
ok()   { printf '\033[32mok\033[0m   %s\n' "$*"; }
bad()  { printf '\033[31mFAIL\033[0m %s\n' "$*"; fail=1; }

NODE="$(command -v node || command -v nodejs || true)"

echo "== JavaScript syntax (node --check) =="
if [ -n "$NODE" ]; then
  while IFS= read -r f; do
    if "$NODE" --check "$f" 2>/tmp/nodeerr; then ok "$f"; else bad "$f"; cat /tmp/nodeerr; fi
  done < <(find "$PKG_DIR" "$FULL_DIR" -name '*.js' | sort)
else
  bad "node/nodejs not found"
fi

echo "== Sidebar behaviour =="
if [ -n "$NODE" ] && "$NODE" tests/test-sidebar.js; then
  ok "sidebar accordion and modifier clicks"
else
  bad "sidebar behaviour (see above)"
fi

echo "== Names from UniSense =="
if [ -n "$NODE" ] && "$NODE" tests/test-unisense-names.js; then
  ok "the Network Map shows the names and addresses a UniSense firewall sent"
else
  bad "names from UniSense (see above)"
fi

echo "== Device makers =="
if [ -n "$NODE" ] && "$NODE" tests/test-makers.js; then
  ok "the browser finds what the builder wrote, for all three sizes of prefix"
else
  bad "device makers (see above)"
fi

echo "== A busy router =="
if [ -n "$NODE" ] && "$NODE" tests/test-patience.js; then
  ok "the header waits for its answers, and Upgrade all for a long upgrade"
else
  bad "a busy router (see above)"
fi

echo "== Dev Logs =="
if [ -n "$NODE" ] && "$NODE" tests/test-devlog.js; then
  ok "calls have their names, and a busy router is noted"
else
  bad "Dev Logs (see above)"
fi

echo "== Rarely asked data =="
if [ -n "$NODE" ] && "$NODE" tests/test-slow-data.js; then
  ok "names, Wi-Fi networks and interfaces are asked for only when they can have changed"
else
  bad "rarely asked data (see above)"
fi

echo "== JSON validity =="
while IFS= read -r f; do
  if python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$f" 2>/tmp/jsonerr; then ok "$f"; else bad "$f"; cat /tmp/jsonerr; fi
done < <(find "$PKG_DIR" "$FULL_DIR" -name '*.json' | sort)

echo "== Workflow YAML validity =="
for f in .github/workflows/*.yml; do
  [ -e "$f" ] || continue
  if python3 -c "import yaml,sys; yaml.safe_load(open(sys.argv[1]))" "$f" 2>/tmp/yamlerr; then ok "$f"; else bad "$f"; cat /tmp/yamlerr; fi
done

echo "== ucode template tag balance =="
for f in "$PKG_DIR"/ucode/template/themes/uniwrt/*.ut; do
  a=$(grep -o '{%' "$f" | wc -l); b=$(grep -o '%}' "$f" | wc -l)
  c=$(grep -o '{{' "$f" | wc -l); d=$(grep -o '}}' "$f" | wc -l)
  e=$(grep -o '{#' "$f" | wc -l); g=$(grep -o '#}' "$f" | wc -l)
  if [ "$a" = "$b" ] && [ "$c" = "$d" ] && [ "$e" = "$g" ]; then
    ok "$(basename "$f")  ({%=$a {{=$c {#=$e)"
  else
    bad "$(basename "$f")  unbalanced: {%=$a %}=$b  {{=$c }}=$d  {#=$e #}=$g"
  fi
done

echo "== CSS brace balance =="
for f in "$PKG_DIR"/htdocs/luci-static/uniwrt/css/*.css; do
  o=$(grep -o '{' "$f" | wc -l); c=$(grep -o '}' "$f" | wc -l)
  if [ "$o" = "$c" ]; then ok "$(basename "$f")  ($o pairs)"; else bad "$(basename "$f")  {=$o }=$c"; fi
done

echo "== Version is apk-valid (major.minor.fixup) =="
VER="$(tr -d '[:space:]' < "$PKG_DIR/ucode/template/themes/uniwrt/version")"
if printf '%s' "$VER" | grep -qE '^[0-9]+\.[0-9]+\.[0-9]+$'; then ok "version $VER"; else bad "version '$VER' is not apk-valid"; fi

echo "== No proprietary trademark strings in shipped files =="
if grep -rinE 'unifi|ubiquiti|ubnt' "$PKG_DIR" "$FULL_DIR" >/tmp/tm 2>/dev/null; then bad "trademark strings found:"; cat /tmp/tm; else ok "clean"; fi

echo "== Security: login form must not reflect the request URL (issue #2) =="
if grep -nE 'getenv\(.REQUEST_URI.\)|QUERY_STRING' "$PKG_DIR"/ucode/template/themes/uniwrt/*.ut >/tmp/refl; then
  bad "request data reflected into a template:"; cat /tmp/refl
else ok "no request reflection"; fi
if grep -nE '<form[^>]*\baction=' "$PKG_DIR/ucode/template/themes/uniwrt/sysauth.ut" >/tmp/act; then
  bad "login form has an action attribute (must post back to itself):"; cat /tmp/act
else ok "login form posts back to itself"; fi

echo "== Security: UCI values are validated before reaching <style>/<script> =="
for f in header.ut sysauth.ut; do
  if grep -q 'u_hex' "$PKG_DIR/ucode/template/themes/uniwrt/$f"; then ok "$f validates colours"; else bad "$f writes UCI values unvalidated"; fi
done

echo "== No legacy (pre-v2.0.15) files in the package =="
legacy=0
for p in "$PKG_DIR/luasrc" "$PKG_DIR/htdocs/luci-static/uniwrt/js" \
         "$PKG_DIR/htdocs/luci-static/uniwrt/css/uniwrt.css"; do
  [ -e "$p" ] && { bad "legacy path present: $p"; legacy=1; }
done
for f in "$PKG_DIR"/htdocs/luci-static/uniwrt/*.css "$PKG_DIR"/htdocs/luci-static/uniwrt/*.svg; do
  [ -e "$f" ] && { bad "stray asset outside css/ or img/: $f"; legacy=1; }
done
[ "$legacy" = 0 ] && ok "clean"

echo "== Shell scripts (busybox ash syntax) =="
SH="$(command -v busybox >/dev/null && echo 'busybox sh' || echo sh)"
for f in uniwrt-apply.sh scripts/make-standalone.sh scripts/make-ota-manifest.sh tests/ota-sections.sh "$PKG_DIR"/root/usr/libexec/* "$PKG_DIR"/root/etc/uci-defaults/*; do
  if $SH -n "$f" 2>/tmp/sherr; then ok "$f"; else bad "$f"; cat /tmp/sherr; fi
done

if sh scripts/make-connect.sh /tmp/unisense-connect.sh >/dev/null && $SH -n /tmp/unisense-connect.sh; then ok "unisense-connect.sh (with the package's own helper in it)"; else bad "unisense-connect.sh"; fi
if grep -nE "(getWirelessDevices|'iwinfo'|'luci-rpc'|'session')" luci-theme-uniwrt/root/usr/share/rpcd/ucode/unisense-ap | grep -v '//'; then
  bad "unisense-ap asks rpcd itself (hangs)"
else ok "unisense-ap never asks rpcd's own objects"; fi
# every call that manages checks the permission first; the password leaves in one place only
A=luci-theme-uniwrt/root/usr/share/rpcd/ucode/unisense-ap
if [ "$(grep -A1 -E '^function (wifi|wifi_key|wifi_set|wifi_keep|wifi_undo|block|kick|reboot)\(req\) \{' $A | grep -c 'if (!may_manage(req)) return DENIED;')" = 8 ] &&
   [ "$(grep -c "'key') ?? ''" $A)" = 1 ]; then ok "unisense-ap: managing calls check the permission"; else bad "unisense-ap: a managing call without its check"; fi

if bash -n scripts/build-sdk.sh; then ok "scripts/build-sdk.sh"; else bad "scripts/build-sdk.sh"; fi

echo "== LuCI widget mechanics the theme must provide =="
CSS="$PKG_DIR/htdocs/luci-static/uniwrt/css/cascade.css"
need() { # description, fixed string that must appear in cascade.css
  if grep -qF -- "$2" "$CSS"; then ok "$1"; else bad "$1 — missing: $2"; fi
}
need "closed dropdown shows only its selection"      '.cbi-dropdown > ul > li[display] { display: flex; }'
need "dropdown items hidden by default"              '.cbi-dropdown > ul > li {'
need "open dropdown list floats"                     '.cbi-dropdown[open] > ul.dropdown {'
need "multi-select checkboxes only while open"       '.cbi-dropdown[multiple][open] > ul.dropdown > li > form'
need "dropdown preview copy handled"                 '.cbi-dropdown[open] > ul.preview'
need "list entries have a removable × (::after)"     '.cbi-dynlist > .item::after'
need "shared tooltip popup can become visible"       'body > .cbi-tooltip {'
if grep -qE '\.cbi-dropdown ul\.dropdown li\.selected' "$CSS"; then
  bad "dropdown uses .selected class (LuCI sets a [selected] attribute)"
else ok "dropdown selection uses LuCI's [selected] attribute"; fi
if grep -nE '<script[^>]+luci\.js' "$PKG_DIR"/ucode/template/themes/uniwrt/footer.ut >/tmp/ljs; then
  bad "footer loads luci.js again (luci-base's header already does):"; cat /tmp/ljs
else ok "luci.js loaded once (by luci-base)"; fi

echo "== Views, ACL coverage and router load =="
# every menu entry points at a view that ships, and every ubus call our views
# make is granted by our ACL (a missing grant = a silently empty page on routers)
if python3 - "$PKG_DIR" "$FULL_DIR" <<'PY'
import fnmatch, json, re, sys, pathlib
bad = 0; granted = set(); execs = set(); views = []
for name in sys.argv[1:]:
    pkg = pathlib.Path(name); res = pkg / 'htdocs/luci-static/resources'
    menu = json.load(open(pkg / ('root/usr/share/luci/menu.d/%s.json' % name)))
    for path, e in menu.items():
        a = e.get('action', {})
        if a.get('type') == 'view' and not (res / 'view' / (a['path'] + '.js')).is_file():
            print('  menu %s -> missing view %s.js' % (path, a['path'])); bad = 1
        if a.get('type') == 'template' and not (pkg / 'ucode/template' / (a['path'] + '.ut')).is_file():
            print('  menu %s -> missing template %s.ut' % (path, a['path'])); bad = 1
    acl = json.load(open(pkg / ('root/usr/share/rpcd/acl.d/%s.json' % name)))[name]
    for part in ('read', 'write'):
        p = acl.get(part, {})
        granted |= {(o, m) for o, ms in p.get('ubus', {}).items() for m in ms}
        execs |= {f for f, ms in p.get('file', {}).items() if 'exec' in ms}
    views += sorted((res / 'view/uniwrt').glob('*.js')) + sorted(res.glob('*-uniwrt.js'))
base = {('uci', m) for m in ('get', 'changes')} | {('session', 'access')}
for js in views:
    t = js.read_text()
    for o, m in re.findall(r"rpc\.declare\(\{\s*object:\s*'([^']+)',\s*method:\s*'([^']+)'", t):
        if (o, m) not in granted | base:
            print('  %s calls ubus %s.%s but the ACL does not grant it' % (js.name, o, m)); bad = 1
# every argument list the update button uses is granted, and nothing wider
want = {'/usr/libexec/uniwrt-ota ' + a for a in ('status', 'check', 'check force', 'start')}
if {e for e in execs if 'uniwrt-ota' in e} != want:
    print('  ACL for uniwrt-ota is not exactly: ' + ', '.join(sorted(want))); bad = 1
sys.exit(bad)
PY
then ok "menu views exist and every ubus call is granted by the ACL"; else bad "menu/ACL coverage (see above)"; fi
for f in "$PKG_DIR"/htdocs/luci-static/resources/status-uniwrt.js \
         "$PKG_DIR"/htdocs/luci-static/resources/view/uniwrt/overview.js \
         "$PKG_DIR"/htdocs/luci-static/resources/view/uniwrt/netmap.js; do
  if grep -q 'document\.hidden' "$f"; then ok "$(basename "$f") stops polling in background tabs"
  else bad "$(basename "$f") polls even while the browser tab is hidden"; fi
done
if grep -qE 'setInterval\(' "$PKG_DIR"/htdocs/luci-static/resources/view/uniwrt/netmap.js; then
  bad "netmap.js uses setInterval (must use LuCI's batched poll loop)"
else ok "netmap.js polls through LuCI's batched poll loop"; fi

echo "== Regression guards (v2.0.44 audit) =="
T="$PKG_DIR/ucode/template/themes/uniwrt"
if grep -nE "<link[^>]+cascade\.css\"" "$T/sysauth.ut" "$T/header.ut" >/tmp/cb; then bad "stylesheet without ?v= cache-buster:"; cat /tmp/cb
else ok "every page loads a versioned stylesheet"; fi
if grep -nE "'\{\{ *_\(" "$T"/*.ut >/tmp/tq; then bad "translation inside a quoted JS string (use sprintf('%J', ...)):"; cat /tmp/tq
else ok "translations in scripts are JSON-encoded"; fi
grep -q 'plainClick' "$PKG_DIR/htdocs/luci-static/resources/menu-uniwrt.js" \
  && ok "menu leaves Ctrl/Cmd/middle clicks to the browser" || bad "menu intercepts modifier clicks"
grep -qF '/^cleanx(-|$)/.test(c.name)' "$PKG_DIR/htdocs/luci-static/resources/menu-uniwrt.js" \
  && ok "CleanX's own menu entries are hidden when both themes are installed" || bad "CleanX's Network Map / settings entries would show under UniWRT"
grep -q "'pageshow'" "$T/footer.ut" && ok "Back/Forward restore clears the navigation fade" || bad "no pageshow handler for page-leaving"
OV="$PKG_DIR/htdocs/luci-static/resources/view/uniwrt/overview.js"
grep -q '1024 \* fs.total' "$OV" && ok "Overview scales procd KiB storage figures" || bad "Overview storage treats KiB as bytes"
grep -q 'info.unixtime' "$OV" && ok "Overview clock uses unixtime" || bad "Overview clock uses offset localtime"

[ -x "$PKG_DIR/root/usr/libexec/uniwrt-discover" ] && sh -n "$PKG_DIR/root/usr/libexec/uniwrt-discover" \
  && ok "IP-discovery helper is executable and parses" || bad "uniwrt-discover missing, not executable or broken"
grep -q "request_path) == 'admin/system/package-manager'" "$PKG_DIR/ucode/template/themes/uniwrt/footer.ut" \
  && ok "Upgrade-all script loads only on System -> Software" || bad "pkgall-uniwrt loaded outside the Software page"

echo "== Translations =="
if python3 - "$PKG_DIR" "$FULL_DIR" <<'PY'
import re, sys, pathlib
plural = set()
def cat(p):
    out, key, cur = {}, None, None
    for l in p.read_text().splitlines():
        m = re.match(r'(msgid_plural|msgid|msgstr(?:\[\d\])?) "(.*)"$', l)
        if m: cur = m[1]; val = m[2]
        elif re.match(r'"(.*)"$', l) and cur: val = l[1:-1]
        else: cur = None; continue
        if cur == 'msgid':
            key = val if m else key + val
            if not m: out[key] = out.pop(key[:-len(val)], '')
            else:
                if key and key in out: print('  %s: duplicate msgid "%s"' % (p, key)); out['!dup'] = 1
                out[key] = ''
        elif cur == 'msgid_plural': plural.add(key)
        elif cur.startswith('msgstr'): out[key] += val
    return out
cats = {p: cat(p) for p in pathlib.Path(sys.argv[1]).glob('po/*/uniwrt.po')}
bad = any('!dup' in c for c in cats.values())
for js in [f for d in sys.argv[1:] for f in pathlib.Path(d).rglob('*.js')]:
    if js.name == 'pkgall-uniwrt.js': continue
    for m in re.findall(r"\b_\('((?:[^'\\]|\\.)*)'\)", js.read_text()):
        k = m.replace("\\'", "'").replace('"', '\\"')
        for p, c in cats.items():
            if not c.get(k): print('  %s: "%s" (%s) has no translation' % (p.parent.name, k, js.name)); bad = True
            elif k not in plural and sorted(re.findall(r'%[sd]', c[k])) != sorted(re.findall(r'%[sd]', k)): print('  %s: placeholders differ: "%s"' % (p.parent.name, k)); bad = True
sys.exit(bad)
PY
then ok "every text is translated once, with the same placeholders"; else bad "translations (see above)"; fi

echo "== Theme menu isolation =="
if [ -n "$NODE" ] && "$NODE" tests/test-theme-menu.js; then
  ok "theme menu isolation, ACL state and titles"
else
  bad "theme menu isolation (see above)"
fi

echo "== Required files present =="
for req in \
  "$PKG_DIR/Makefile" \
  "$PKG_DIR/ucode/template/themes/uniwrt/header.ut" \
  "$PKG_DIR/ucode/template/themes/uniwrt/footer.ut" \
  "$PKG_DIR/ucode/template/themes/uniwrt/sysauth.ut" \
  "$PKG_DIR/root/etc/uci-defaults/30_luci-theme-uniwrt" \
  "$PKG_DIR/root/usr/share/rpcd/acl.d/luci-theme-uniwrt.json" \
  "$PKG_DIR/root/usr/share/luci/menu.d/luci-theme-uniwrt.json"; do
  [ -f "$req" ] && ok "$req" || bad "missing $req"
done

echo
if [ "$fail" = 0 ]; then echo "ALL STATIC QA CHECKS PASSED"; else echo "STATIC QA FAILED"; fi
exit "$fail"
