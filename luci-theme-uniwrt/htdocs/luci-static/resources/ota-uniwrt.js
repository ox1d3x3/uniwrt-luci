'use strict';
'require baseclass';
'require fs';
'require ui';

/*
 * UniWRT OTA: tells you about a new UniWRT version and installs it from LuCI.
 *
 * All decisions are made on the router by /usr/libexec/uniwrt-ota: what is
 * installed (standalone or package, Standard or Full), whether a newer release
 * exists, and whether installing it is safe here. This file only shows them.
 * The router is asked at most every 30 minutes per browser session, and
 * itself asks GitHub at most once a day.
 */

var HELPER = '/usr/libexec/uniwrt-ota';
var NOTES = 'https://github.com/ox1d3x3/uniwrt-luci/releases/tag/v';
var KEY = 'uniwrt-ota', KEEP_MS = 30 * 60 * 1000;
var ICON = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12"/><polyline points="7 10.5 12 15.5 17 10.5"/><path d="M4 20h16"/></svg>';

function call() {
	return fs.exec(HELPER, Array.prototype.slice.call(arguments)).then(function(r) {
		return JSON.parse((r && r.stdout) || '');
	});
}
function wait(ms) { return new Promise(function(done) { window.setTimeout(done, ms); }); }
function remember(s) { try { sessionStorage.setItem(KEY, JSON.stringify({ t: Date.now(), s: s })); } catch (e) {} }
function recall() {
	try {
		var c = JSON.parse(sessionStorage.getItem(KEY) || 'null');
		if (c && c.s && Date.now() - c.t < KEEP_MS && Date.now() >= c.t) return c.s;
	} catch (e) {}
	return null;
}
function mb(kb) { return (kb / 1024).toFixed(1) + ' MB'; }

/* why the router refuses, and what to do about it */
function reason(b) {
	switch (b.id) {
	case 'hold':     return _('This release must be installed by hand: %s').format(b.a);
	case 'mixed':    return _('UniWRT is installed twice, as a package and standalone. Run the installer over SSH once to clean that up.');
	case 'unknown':  return _('This copy of UniWRT was not installed by the UniWRT installer or as a package (it may be built into the firmware), so it cannot be replaced safely.');
	case 'too-old':  return _('Version %s is too old to update directly; at least %s is needed. Run the installer over SSH.').format(b.a, b.b);
	case 'openwrt':  return _('This release is not tested with OpenWrt %s (tested with: %s).').format(b.a, b.b);
	case 'flash':    return _('Not enough free flash: %s needed, %s free. Remove something you no longer need first.').format(mb(b.a), mb(b.b));
	case 'ram':      return _('Not enough free memory: %s needed, %s free. Restart the router and try again.').format(mb(b.a), mb(b.b));
	case 'volatile': return _('The router is running from temporary storage (still starting up, or in failsafe mode), so the update would be lost at the next restart.');
	case 'readonly': return _('The router\'s storage is read-only. This can mean the flash is failing.');
	case 'busy':     return _('Another installation or firmware upgrade is running. Wait until it has finished.');
	default:         return _('The release information is incomplete.');
	}
}
function installedAs(s) {
	var how = { 'standalone': _('Standalone'), 'package': _('Package (%s)').format(s.pm), 'mixed': _('Package and standalone') }[s.type] || _('Unknown');
	return how + ' · ' + (s.edition === 'full' ? _('Full edition') : _('Standard edition'));
}
function btn(label, cls, fn) { return E('button', { 'type': 'button', 'class': 'btn' + (cls ? ' ' + cls : ''), 'click': fn }, [ label ]); }
function row(btns) {
	var out = [];
	btns.forEach(function(b, i) { if (i) out.push(' '); out.push(b); });
	return E('div', { 'class': 'right' }, out);
}
function list(items) { return E('ul', { 'class': 'u-ota-list' }, items.map(function(t) { return E('li', {}, [ t ]); })); }

return baseclass.extend({
	/* called on every page (footer.ut), unless switched off in the settings */
	watch: function() {
		var self = this, s = recall();
		if (s) return this.show(s);
		/* let the page load its own data first */
		return wait(1500).then(function() { return self.check(false); }).then(function(s) {
			self.show(s);
			if (s.run && s.run.state === 'running') self.progress(s);
		}, function() { /* no permission, or signed out: stay quiet */ });
	},

	/* asks the router; waits while it is still asking GitHub */
	check: function(force) {
		var tries = 0;
		function settle(s) {
			if (!s.checking || ++tries > 25) { remember(s); return s; }
			return wait(force ? 1000 : 3000).then(function() { return call('status'); }).then(settle);
		}
		return (force ? call('check', 'force') : call('check')).then(settle);
	},

	show: function(s) {
		var self = this, old = document.getElementById('u-ota-btn'), bar = document.getElementById('u-ota-bar');
		if (old) old.remove();
		if (bar) bar.remove();
		if (!s.update) return;
		var title = _('UniWRT %s is available').format(s.latest), open = function() { self.open(false); };

		var b = E('button', { 'type': 'button', 'class': 'u-ota-btn', 'id': 'u-ota-btn', 'title': title, 'aria-label': title, 'click': open });
		b.innerHTML = ICON;   /* static markup from this file only */
		b.appendChild(E('span', {}, [ _('Update') ]));
		var ind = document.getElementById('indicators');
		if (ind) ind.parentNode.insertBefore(b, ind);

		var later = null, main = document.getElementById('maincontent');
		try { later = localStorage.getItem('uniwrt-ota-later'); } catch (e) {}
		if (!main || later === s.latest || !/uniwrt-overview$/.test(document.body.getAttribute('data-page') || '')) return;
		main.insertBefore(E('div', { 'class': 'u-card u-ota-bar', 'id': 'u-ota-bar', 'role': 'status' }, [
			E('div', {}, [ E('b', {}, [ title ]), E('span', {}, [ _('You have %s. Your settings and edition are kept.').format(s.version) ]) ]),
			btn(_('Later'), '', function() {
				try { localStorage.setItem('uniwrt-ota-later', s.latest); } catch (e) {}
				document.getElementById('u-ota-bar').remove();
			}),
			btn(_('View update'), 'cbi-button-action', open)
		]), main.firstChild);
	},

	/* force: ask GitHub now; otherwise only look at this router again, since
	   free space and running jobs change */
	open: function(force) {
		var self = this;
		ui.showModal(_('UniWRT update'), [ E('p', { 'class': 'spinning' }, [ _('Checking…') ]) ]);
		return (force ? this.check(true) : call('status')).then(function(s) {
			remember(s);
			self.show(s);
			if (s.run && s.run.state === 'running') return self.progress(s);
			self.dialog(s, force);
		}, function(e) {
			ui.showModal(_('UniWRT update'), [
				E('p', {}, [ _('This session is not allowed to update UniWRT. Sign out and in again; if that does not help, sign in as root.') ]),
				row([ btn(_('Close'), '', ui.hideModal) ])
			]);
		});
	},

	dialog: function(s, force) {
		var self = this, close = btn(_('Close'), '', ui.hideModal),
		    again = btn(_('Check again'), '', function() { self.open(true); });
		var facts = [ E('dt', {}, [ _('Installed version') ]), E('dd', {}, [ s.version || '?' ]) ];
		if (s.update) facts.push(E('dt', {}, [ _('New version') ]), E('dd', {}, [ s.latest ]));
		facts.push(E('dt', {}, [ _('Installed as') ]), E('dd', {}, [ installedAs(s) ]));
		var body = [ E('dl', { 'class': 'u-ota-facts' }, facts) ];

		if (!s.update) {
			if (s.error) body.push(E('div', { 'class': 'alert-message warning' }, [ E('p', {}, [ _('Could not ask GitHub for the newest version: %s').format(s.error) ]) ]));
			else body.push(E('p', {}, [ s.latest ? _('You have the newest version.') : _('No update information yet.') ]));
			ui.showModal(_('UniWRT update'), body.concat(row([ again, close ])));
			return;
		}

		if (s.notes && s.notes.length) body.push(E('b', {}, [ _('What is new') ]), list(s.notes));
		body.push(E('p', {}, [ E('a', { 'href': NOTES + s.latest, 'target': '_blank', 'rel': 'noopener' }, [ _('Full release notes') ]) ]));

		if (s.block && s.block.length) {
			body.push(E('div', { 'class': 'alert-message error' }, [
				E('h4', {}, [ _('Update rejected: it is too risky on this router right now') ]),
				list(s.block.map(reason)),
				E('p', {}, [ _('Nothing has been changed, and UniWRT %s keeps working.').format(s.version) ])
			]));
			ui.showModal(_('UniWRT update'), body.concat(row([ again, close ])));
			return;
		}

		body.push(E('p', {}, [ s.type === 'package'
			? _('The safety checks passed. The update installs the same package and edition again in the new version; your settings are kept. The internet connection is not interrupted. Do not switch the router off while it runs.')
			: _('The safety checks passed. The update keeps your edition and settings, and puts the old version back if copying fails. The internet connection is not interrupted. Do not switch the router off while it runs.') ]));
		ui.showModal(_('UniWRT update'), body.concat(row([ close,
			btn(_('Update now'), 'cbi-button-positive important', function(ev) {
				ev.currentTarget.disabled = true;
				call('start').then(function(n) {
					if (n.run && n.run.state === 'running') return self.progress(n);
					remember(n);
					self.dialog(n);      /* something changed since: shows why it was refused */
				}, function() {
					ui.showModal(_('UniWRT update'), [
						E('p', {}, [ _('This session is not allowed to update UniWRT. Sign out and in again; if that does not help, sign in as root.') ]),
						row([ btn(_('Close'), '', ui.hideModal) ])
					]);
				});
			}) ])));
	},

	progress: function(s) {
		var self = this, failures = 0;
		var steps = [ [ 'check', _('Safety checks') ], [ 'download', _('Download') ], [ 'install', _('Install') ], [ 'verify', _('Verify') ] ];
		var ol = E('ol', { 'class': 'u-ota-steps' }, steps.map(function(x) { return E('li', {}, [ x[1] ]); }));
		var line = E('p', { 'class': 'u-card-sub', 'aria-live': 'polite' }, [ '' ]);
		ui.showModal(_('Updating UniWRT to %s').format(s.run.to || s.latest), [ ol, line,
			E('p', {}, [ _('Do not switch the router off. You can close this page; the update carries on.') ]) ]);

		function paint(run) {
			var at = steps.map(function(x) { return x[0]; }).indexOf(run.step);
			Array.prototype.forEach.call(ol.children, function(li, i) {
				li.className = run.state === 'done' || i < at ? 'done' : i > at ? '' : run.state === 'running' ? 'now' : 'bad';
			});
			line.textContent = run.line || '';
		}
		function ended(n) {
			remember(n);
			if (n.run.state === 'done') {
				/* what the old version cached for its pages */
				try { Object.keys(sessionStorage).forEach(function(k) { if (/^uniwrt-/.test(k) && k !== KEY) sessionStorage.removeItem(k); }); } catch (e) {}
				ui.showModal(_('UniWRT is up to date'), [
					E('p', {}, [ _('UniWRT %s is installed. The page reloads by itself.').format(n.version) ]),
					row([ btn(_('Reload'), 'cbi-button-action', function() { window.location.reload(); }) ])
				]);
				window.setTimeout(function() { window.location.reload(); }, 2500);
				return;
			}
			self.show(n);
			ui.showModal(_('The update did not finish'), [ ol,
				E('div', { 'class': 'alert-message error' }, [ E('p', {}, [ n.run.line || _('The update was interrupted.') ]) ]),
				E('p', {}, [ _('UniWRT is on version %s now.').format(n.version || '?') ]),
				row([ btn(_('Check again'), '', function() { self.open(true); }), btn(_('Close'), '', ui.hideModal) ])
			]);
		}
		function next() {
			return wait(1500).then(function() { return call('status'); }).then(function(n) {
				failures = 0;
				if (!n.run) return;
				paint(n.run);
				return n.run.state === 'running' ? next() : ended(n);
			}, function() {
				/* rpcd reloads during the update; give it a minute */
				if (++failures < 40) return next();
				ui.showModal(_('UniWRT update'), [ E('p', {}, [ _('The router stopped answering. Reload the page to see how the update ended.') ]),
					row([ btn(_('Reload'), 'cbi-button-action', function() { window.location.reload(); }) ]) ]);
			});
		}
		paint(s.run);
		return next();
	}
});
