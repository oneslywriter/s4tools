'use strict';
// Settings: theme, MIDI ports, MIDI feedback, the scene channel, how start / stop is sent, follow, the MIDI monitor,
// and Experimental: audio routing on the S-4 (js/routing.js, untested on the S-4).
(function (S4) {
  const h = S4.h;
  const M = S4.midi;
  const RT = S4.route;

  function statusText() {
    if (M.status === 'unsupported') return ['This browser has no Web MIDI. s4tools needs Chrome or Edge on a computer.', 'err'];
    if (M.status === 'denied') return ['This page may not use MIDI. Allow it in the browser\'s site settings, then press Try again. In Firefox, use Chrome or Edge on a computer instead.', 'err'];
    if (M.status === 'init') return [S4.app.midiLater ? 'MIDI starts when you open Live or Build.' : 'Asking for MIDI…', ''];
    if (M.connected() && M.answer === 'none') return ['The S-4 didn\'t reply to the last start / stop, so MIDI isn\'t getting through. Reloading the page reconnects. If that doesn\'t do it, make sure the S-4 isn\'t in USB storage mode, plug it in again, or restart the browser.', 'err'];
    const outs = M.outputs().filter(p => p.state === 'connected').length, ins = M.inputs().filter(p => p.state === 'connected').length;
    const ports = `${outs} MIDI output${outs === 1 ? '' : 's'} and ${ins} input${ins === 1 ? '' : 's'} here.`;
    return [M.connected() ? `Talking to ${M.out.name}. ${ports}` : `No S-4 yet: connect it over USB, or choose its port below. ${ports}`, M.connected() ? 'ok' : 'warn'];
  }

  // whether the S-4 answers with MIDI feedback (S4.midi.fb), and what that gives
  const FB_MEM = {
    2: 'The S-4 answers with MIDI feedback, and is still finding its knobs: about 20 seconds after the S-4 app starts, and after a project load (not yet checked on the S-4). A controller on its MIDI jacks and s4tools already follow each other.',
    1: 'The S-4 answers with MIDI feedback, but the S-4 app isn\'t running.',
    4: 'The S-4 answers with MIDI feedback, but it can\'t read the knobs on this S-4 OS. A controller on its MIDI jacks and s4tools still follow each other.',
    0: 'The S-4 answers with MIDI feedback, with reading its knobs switched off. A controller on its MIDI jacks and s4tools still follow each other.',
  };
  function fbText() {
    const fb = M.fb;
    if (!M.connected()) return 'Connect the S-4 to check whether it answers.';
    if (!M.s4in) return 'The S-4\'s input isn\'t found, so s4tools can\'t hear an answer. Choose it under S-4 input.';
    if (fb.status === 'asking') return 'Asking the S-4…';
    if (fb.status === 'none') return 'No answer. That is normal for a stock S-4: it sends nothing when its knobs turn, so Live shows what s4tools last sent.';
    if (fb.status === 'old') return 'The S-4 answers with an older MIDI feedback: knobs turned on the S-4 show up in Live. Update it on the S-4 to see its state here and to use threshold REC on the S-4.';
    if (fb.status !== 'on') return 'Not asked yet. Check asks the S-4.';
    const knobs = FB_MEM[fb.mem] || 'The S-4 answers with MIDI feedback. A knob turned on the S-4 shows up in Live, and so does a scene or project loaded there (not yet checked on the S-4). A controller on its MIDI jacks keeps up too.';
    const route = fb.version >= 2 && fb.route != null && (fb.route !== 0 || RT.stalled()) ? ` Audio routing is there too${M.ROUTE_UNTESTED ? ' (untested)' : ''}: see Experimental.` : '';
    if (fb.thresh >= 2) return knobs + ` Threshold REC on the S-4 is installed${M.FB_UNTESTED ? ' (untested)' : ''}: in Threshold mode, the recorder's → menu offers it.` + route;
    return knobs + (fb.thresh === 1 ? ' Threshold REC on the S-4 is installed, but switched off.' : '') + route;
  }

  // Experimental › Audio routing (S4.route): what the S-4 reports about it
  const ROUTE_NEEDS = 'Audio routing needs MIDI feedback 1.2.0 on the S-4 (the guide says how). Until then s4tools sends it nothing.';
  function routeText() {
    const fb = M.fb;
    if (!M.connected()) return 'Connect the S-4 to check whether it can route its audio.';
    if (!M.s4in) return 'The S-4\'s input isn\'t found, so s4tools can\'t hear an answer. Choose it under MIDI ports › S-4 input.';
    if (fb.status === 'asking') return 'Asking the S-4…';
    if (fb.status === 'unknown') return 'Not asked yet. Check asks the S-4.';
    if (fb.status === 'none') return 'No answer: the S-4 doesn\'t run MIDI feedback. ' + ROUTE_NEEDS;
    if (fb.status === 'old' || !(fb.version >= 2)) return 'The S-4 runs an older MIDI feedback. ' + ROUTE_NEEDS;
    if (RT.applying) return 'Applying…';
    const v = fb.route, n = fb.routeMissing || 0;
    const full = 'The S-4 didn\'t report its routing in full. Check asks again.';
    if (v == null) return full;
    // 0-2 need no table: 0 is also all a MIDI feedback whose routing didn't load reports. With a table that has a
    // rule, 0 means its helper stopped: the connections it made may still be there (RT.stalled)
    if (v === 0 && RT.stalled()) return 'Audio routing on the S-4 has stopped, but its last routing may still be in place. To put back the S-4 app\'s own connections, apply Factory, or create /persistent/s4-routing.off on the S-4. Its log there says why it stopped: /tmp/s4-midi-bridge.log';
    if (v === 0) return 'Audio routing isn\'t running on the S-4. Its log there says why: /tmp/s4-midi-bridge.log';
    if (v === 1) return 'Audio routing is switched off on the S-4 (/persistent/s4-routing.off). Delete that file to switch it on again.';
    if (v === 2) return 'Not applied: the Launcher\'s own Audio Routing service is running (below).';
    if (!Array.isArray(fb.routeTable) && v >= 3 && v <= 6) return full;
    if (v === 3) return 'Factory: every channel is as the S-4 app connects it, and nothing runs for it on the S-4.';
    if (v === 4) {
      return n > 0 ? `Applied. ${n} channel${n === 1 ? ' is' : 's are'} waiting to connect on the S-4: the S-4 app isn't running, its USB audio isn't up yet, or a connect failed and is tried again. The S-4 connects ${n === 1 ? 'it' : 'them'} as soon as it can.`
        : 'Applied: the S-4 keeps this routing, also after a restart.';
    }
    if (v === 5) return 'Starting on the S-4: the routing is put in place as soon as its audio system (JACK) answers.';
    if (v === 6) return 'Paused for 5 seconds: another program on the S-4 keeps changing the same connections. It tries again after that.';
    return `The S-4 reports a routing state this page doesn't know (${v}). Reload the page.`;
  }
  // shown while the S-4 reports the Launcher's own Audio Routing service running (state 2)
  const ROUTE_WARN = 'The Launcher\'s own Audio Routing service is running on the S-4, so s4tools\' routing changes nothing there. Its routing can also change what s4tools records and where Play on the S-4 lands. To use s4tools\' routing, turn that service off: remove the Audio Routing app in the Launcher\'s menu (MOD + HEXAGON on it), or stop it over SSH with /etc/init.d/S29zaudio-routing stop (until the S-4 restarts). s4tools notices within a few seconds. Either way, the connections that service made stay until the S-4 restarts, so after removing the app, save and restart the S-4 (the guide says more).';
  const LAUNCHER = 'https://github.com/desolationjones/s4launcher';

  function portSelect(list, current, auto, onChange) {
    return h('select', { onchange: e => onChange(e.target.value || null) },
      h('option', { value: '' }, auto ? `Found by name: ${auto.name}` : 'Find it by name (S-4, Torso or "MIDI function")'),
      list.map(p => h('option', { value: p.id, selected: p.id === current || null }, p.name + (p.state !== 'connected' ? ' (unplugged)' : ''))));
  }

  // the categories down the side of the dialog, one pane each
  const TABS = [
    { id: 'ports', label: 'MIDI ports' },
    { id: 'play', label: 'Scenes and transport' },
    { id: 'look', label: 'Theme' },
    { id: 'monitor', label: 'MIDI monitor' },
    { id: 'experimental', label: 'Experimental' },
    { id: 'about', label: 'About' },
  ];
  const REPO = 'https://github.com/oneslywriter/s4tools';
  const link = (label, href) => h('a', { class: 'btn sm', href, target: '_blank', rel: 'noopener' }, label);

  S4.settings = {
    // want: the category to open on; the one last open when left out
    open(want) {
      const body = h('div', { class: 'settings' });
      let tab = want || S4.store.get('settingsTab', 'ports');
      if (!TABS.some(t => t.id === tab)) tab = 'ports';
      const logEl = h('div', { class: 'mon-list' });
      const renderLog = () => {
        logEl.innerHTML = '';
        M.log.slice(-80).reverse().forEach(e => logEl.append(h('div', { class: 'mon-row ' + e.dir },
          h('span', { class: 'mon-dir' }, e.dir === 'out' ? 'OUT →' : '← IN'), h('span', { class: 'mon-txt' }, e.text), h('span', { class: 'mon-port' }, e.port))));
        if (!M.log.length) logEl.append(h('div', { class: 'note padded' }, 'Quiet so far. Turn a knob here or on your controller.'));
      };
      const render = () => {
        body.innerHTML = '';
        rt = routeParts();
        const [txt, kind] = statusText();
        const autoOut = M.settings.outId ? null : M.out;
        const autoIn = M.settings.inId ? null : M.s4in;
        const proj = S4.follow.project();
        const pane = (id, ...rows) => h('div', { class: 'set-pane', 'data-pane': id, hidden: id !== tab || null }, rows);
        const nav = h('nav', { class: 'set-nav' }, TABS.map(t => h('button', {
          class: 'set-tab' + (t.id === tab ? ' on' : ''), 'data-tab': t.id,
          onclick: () => {
            tab = t.id;
            S4.store.set('settingsTab', tab);
            nav.querySelectorAll('.set-tab').forEach(b => b.classList.toggle('on', b.dataset.tab === tab));
            body.querySelectorAll('.set-pane').forEach(el => { el.hidden = el.dataset.pane !== tab; });
          },
        }, t.label)));
        body.append(
          h('div', { class: 'set-status ' + kind }, h('i', { class: 'dot' }), h('span', null, txt), M.status === 'denied' ? S4.btn('Try again', () => M.init(), 'sm')
            : M.connected() && M.answer === 'none' ? S4.btn('Reload', () => location.reload(), 'sm') : null),
          h('div', { class: 'set-split' }, nav, h('div', { class: 'set-panes' },
            pane('ports',
              row('S-4 output', 'Knobs, notes and scene changes go out here.',
                portSelect(M.outputs(), M.settings.outId, autoOut, v => { M.settings.outId = v; M.saveSettings(); })),
              row('S-4 input', 'The S-4\'s clock and start / stop come in here (SYNC OUT on in the S-4\'s MIDI settings).',
                portSelect(M.inputs(), M.settings.inId, autoIn, v => { M.settings.inId = v; M.saveSettings(); })),
              row('Controllers', 'The MIDI inputs Learn and your control maps listen to.', ctrlList()),
              row('MIDI feedback', [
                'With MIDI feedback, an unofficial add-on that runs on the S-4 itself, the S-4 sends out what changes on it, so Live, and a controller with motorised faders or LED rings on the S-4\'s MIDI jacks, keep up instead of showing old values.',
                h('br'), fbEl = h('span', { class: 'fb-status' })],
              h('div', { class: 'set-links' },
                checkEl = h('button', { class: 'btn sm', title: 'Ask the S-4 again', onclick: () => M.requestState(true) }, 'Check'),
                link('Guide', 'docs/guide.html#midi-feedback')))),
            pane('play',
              row('Scene channel', 'The channel of the program change that picks a scene.',
                h('select', { onchange: e => { M.settings.pcCh = +e.target.value; M.saveSettings(); } },
                  Array.from({ length: 16 }, (_, i) => h('option', { value: i + 1, selected: M.settings.pcCh === i + 1 || null }, 'Channel ' + (i + 1))))),
              row('Start / stop', 'Note C0 on channel 16 toggles the transport. MIDI start / stop needs START STOP on in the S-4\'s MIDI settings. Once the S-4 has replied to one, s4tools tells you when a start or stop gets no reply.',
                S4.seg([{ label: 'Note C0, channel 16', value: 'note' }, { label: 'MIDI start / stop', value: 'realtime' }], M.settings.transport, v => { M.settings.transport = v; M.saveSettings(); })),
              row('Follow the project', `When you pick a scene in Live, its knobs jump to that scene's values in the Build project${proj ? ` (${proj.name || 'untitled'})` : ''}. Nothing is sent, the S-4 loads the scene by itself. Values whose curve isn't measured yet (mixer levels, pans and filters, MAIN, COMPRESS, the macros, SPEED, START and LENGTH) stay where they were. With MIDI feedback on the S-4, the S-4's own values then replace the project's wherever it reads them.`,
                S4.onoff(S4.follow.settings.on, v => { S4.follow.settings.on = v; S4.follow.save(); })),
              row('Resend', 'Without MIDI feedback, the S-4 can\'t tell s4tools where its knobs are, so Live shows what was last sent. This sends all of it again so the two match.',
                S4.btn('Send every value to the S-4', () => { const n = S4.ctl.dumpAll(); S4.toast(`${n} values sent`); }, 'sm'))),
            pane('look',
              row('Theme', 'The colours of s4tools and its guide. Black and White are the S-4\'s screen. System follows your computer: White by day, Black after dark.', themePicker())),
            pane('monitor',
              h('div', { class: 'set-mon' },
                h('div', { class: 'map-opts-head' }, h('span', { class: 'lbl' }, 'Every MIDI message s4tools sends and receives, newest first.'), h('span', { class: 'sp' }), S4.btn('Clear', () => { M.log.length = 0; renderLog(); }, 'sm')),
                logEl)),
            pane('experimental',
              row('Audio routing', [
                (M.ROUTE_UNTESTED ? 'Untested: it hasn\'t run on an S-4 yet. ' : '') + 'Choose what each of the S-4\'s ten USB audio channels sends to this computer, and where each channel from the computer goes in the S-4. MIDI feedback on the S-4 keeps it in place when the S-4 app reconnects its audio, and after a restart.',
                h('br'), rt.status],
              h('div', { class: 'set-links' }, rt.check, link('Guide', 'docs/guide.html#audio-routing'))),
              rt.warn,
              rt.credit),
            pane('about',
              row('s4tools', 'Play the Torso S-4 from your computer, record it, build projects for it from your own samples, and put plugins on it.', null),
              row('Unofficial', 's4tools is free and unofficial. It is not affiliated with or endorsed by Torso Electronics, and it comes with no warranty (MIT licence). The plugins use the S-4\'s experimental mode, which Torso doesn\'t document.',
                link('Licence', 'LICENSE')),
              row('Privacy', 's4tools sets no cookies, adds no tracking and needs no account: your work stays in this browser. The notice says what the web server sees.',
                link('Privacy', 'docs/privacy.html')),
              row('Help', 'The guide covers setting up and what to do when something goes wrong. If that doesn\'t help, report the problem on GitHub with the version below.',
                h('div', { class: 'set-links' }, link('Guide', 'docs/guide.html'), link('Report a problem', REPO + '/issues/new'))),
              row('Version', ver === 'dev' ? 'This copy runs from the source, without a version.' : 'The version of s4tools this page runs.',
                h('span', { class: 'set-ver', title: 'Give this when you report a problem' }, ver)),
              row('Source', 'The app, the plugins and the tools, on GitHub.', link('Source', REPO)),
              row('Ko-fi', 'If it helps you.', link('Ko-fi', 'https://ko-fi.com/slywriter'))))));
        renderFb();
        renderRoute();
        renderLog();
      };
      // what MIDI feedback reports changes only its status and Check: the rest of the dialog stays, with its focus
      // and an open select
      let fbEl = null, checkEl = null;
      const renderFb = () => {
        if (!fbEl) return;
        fbEl.textContent = fbText();
        checkEl.disabled = !M.connected() || !M.s4in;
      };

      // Experimental › Audio routing. render() builds its rows; what the S-4 reports then changes them in place
      // (renderRoute), so the focus and an open select stay. The table's controls are there only while the S-4 can
      // route (S4.route.supported). draft: the table as chosen here; reported: the S-4's; dirty: draft is a choice
      // not yet applied, so a report doesn't replace it.
      const zeros = () => Array(20).fill(0);
      let rt = null, holdTimer = 0, draft = Array.isArray(M.fb.routeTable) ? M.fb.routeTable.slice() : zeros(), reported = draft.slice(), dirty = false;
      const routeParts = () => ({
        status: h('span', { class: 'route-status' }),
        check: h('button', { class: 'btn sm route-check', title: 'Ask the S-4 again', onclick: () => M.requestState(true) }, 'Check'),
        warn: h('div', { class: 'set-status warn route-warn', hidden: true }, h('i', { class: 'dot' }), h('span', null, ROUTE_WARN)),
        credit: row('Credit', 'Ported from Audio Routing in s4launcher by desolationjones (MIT License).', link('s4launcher', LAUNCHER)),
        sup: null, // whether the table's controls are built
        extra: [], presets: [], chs: [], sels: [], revert: null, apply: null,
      });
      const edited = () => { dirty = true; renderRoute(); };
      const routeControls = () => {
        const presets = rt.presets = RT.PRESETS.map(p => h('button', {
          class: 'btn sm', 'data-preset': p.id, onclick: () => { draft = RT.preset(p.id, draft); edited(); },
        }, p.label));
        rt.chs = [];
        rt.sels = [];
        const col = out => h('div', { class: 'route-col' },
          h('div', { class: 'route-head' }, out ? 'To the computer (USB out)' : 'From the computer (USB in)'),
          Array.from({ length: 10 }, (_, k) => {
            const i = out ? k : k + 10, l = out ? RT.SOURCES : RT.DESTS;
            const sel = h('select', { class: 'route-sel', 'data-ch': i, 'aria-label': RT.channelLabel(i), onchange: e => { draft[i] = +e.target.value; edited(); } },
              h('option', { value: 0 }, RT.optionName(i, 0)),
              h('option', { value: 1 }, l[1].name),
              (out ? RT.GROUPS_OUT : RT.GROUPS_IN).map(g => h('optgroup', { label: g }, l.filter(x => x.group === g).map(x => h('option', { value: x.v }, x.name)))));
            const ch = h('div', { class: 'route-ch' }, h('span', { class: 'lbl' }, RT.channelLabel(i)), sel);
            rt.chs[i] = ch;
            rt.sels[i] = sel;
            return ch;
          }));
        rt.revert = h('button', { class: 'btn sm route-revert', title: 'Back to what the S-4 has now', onclick: () => { draft = reported.slice(); dirty = false; renderRoute(); } }, 'Revert');
        rt.apply = h('button', { class: 'btn sm primary route-apply', onclick: () => RT.apply(draft.slice()) }, 'Apply');
        return [
          row('Presets', 'Tracks first: T1-T4 on USB out 1-8, the main out on 9-10. Main first: the S-4\'s own layout, kept in place. These two set the USB outs and leave the USB ins. Factory: every channel back to how the S-4 app connects it. A preset fills in the table; Apply sends it.',
            h('div', { class: 'set-links route-presets' }, presets)),
          h('div', { class: 'route-grid' }, col(true), col(false)),
          row('Apply', 'Sends this table to the S-4, which saves it and keeps it from then on, also after a restart. With Factory everywhere it puts back the S-4 app\'s own connections and stops.',
            h('div', { class: 'set-links' }, rt.revert, rt.apply)),
          row('In s4tools', 'The recorder hears what USB out 1/2 carry, the main out unless a routing moves it. Play on the S-4 and the pre-click\'s click on the S-4 send to USB in 1-10 as the S-4 connects them by default. While a routing changes either, they say so.', null),
        ];
      };
      const setDisabled = (el, off) => { if (el.disabled !== off) el.disabled = off; };
      const renderRoute = () => {
        if (!rt) return;
        setDisabled(rt.check, !M.connected() || !M.s4in);
        // between a hello's 106 and its routing block's 111 (RT.settling) the rest stays as it was, so a focused
        // picker isn't disabled for those ms; the 111 shows the block, or this timer what is known once RT.HOLD is up
        clearTimeout(holdTimer);
        if (rt.sup && RT.settling()) {
          holdTimer = setTimeout(renderRoute, Math.max(0, RT.HOLD - (performance.now() - M.fb.helloAt)) + 10);
          return;
        }
        const t = M.fb.routeTable;
        reported = Array.isArray(t) ? t.slice() : zeros();
        // only a table the S-4 reported ends a choice: zeros only stand in for none, so Factory everywhere stays chosen
        if (dirty && Array.isArray(t) && RT.same(draft, t)) dirty = false;
        if (!dirty) draft = reported.slice();
        rt.status.textContent = routeText();
        const sup = RT.supported();
        rt.warn.hidden = !(sup && M.fb.route === 2);
        if (sup !== rt.sup) {
          rt.sup = sup;
          rt.extra.forEach(el => el.remove());
          rt.extra = sup ? routeControls() : [];
          rt.credit.before(...rt.extra);
        }
        if (!sup) return;
        const usable = RT.usable();
        rt.presets.forEach(b => setDisabled(b, !usable));
        rt.sels.forEach((sel, i) => {
          if (sel.value !== String(draft[i])) sel.value = String(draft[i]);
          setDisabled(sel, !usable);
          rt.chs[i].classList.toggle('changed', draft[i] !== reported[i]);
        });
        setDisabled(rt.revert, !usable);
        setDisabled(rt.apply, !usable || RT.same(draft, reported));
      };
      // the version the deploy wrote into the page (js/update.js); "dev" in a copy run from the repo
      const ver = (S4.update && S4.update.mine) || 'dev';
      // the inside of each swatch wears its own theme (data-theme), so it shows that theme's real colours
      const themePicker = () => {
        const cur = S4.theme.get();
        return h('div', { class: 'themes' }, S4.theme.LIST.map(t => h('button', {
          class: 'swatch' + (t.id === cur ? ' on' : ''), 'data-pick': t.id, title: t.hint || t.label,
          onclick: e => {
            S4.theme.set(t.id);
            e.currentTarget.parentElement.querySelectorAll('.swatch').forEach(b => b.classList.toggle('on', b === e.currentTarget));
          },
        }, h('span', { class: 'sw-in', 'data-theme': S4.theme.resolve(t.id) },
          h('span', { class: 'sw-mini' }, h('i', { class: 'sw-bar' }), h('i', { class: 'sw-acc' })), // a cell, its bar and the accent
          h('span', { class: 'sw-name' }, t.label)))));
      };
      const row = (title, desc, ctl) => h('div', { class: 'set-row' },
        h('div', null, h('div', { class: 'mo-title' }, title), h('div', { class: 'mo-desc' }, desc)), h('div', { class: 'set-ctl' }, ctl));
      const ctrlList = () => {
        const ins = M.inputs();
        if (!ins.length) return h('span', { class: 'dim' }, 'No MIDI inputs here');
        return h('div', { class: 'ctrl-list' }, ins.map(p => h('label', { class: 'chk' },
          h('input', {
            type: 'checkbox', checked: M.isController(p) || null,
            onchange: e => {
              const ids = Array.isArray(M.settings.ctrlIds) ? M.settings.ctrlIds.slice() : ins.filter(x => M.isController(x)).map(x => x.id);
              const k = ids.indexOf(p.id);
              if (e.target.checked && k < 0) ids.push(p.id);
              if (!e.target.checked && k >= 0) ids.splice(k, 1);
              M.settings.ctrlIds = ids;
              M.saveSettings();
            },
          }), p.name)));
      };
      const offs = [S4.on('midi-ports', render), S4.on('s4-feedback', renderFb), S4.on('s4-route', renderFb), S4.on('midi-log', renderLog),
        S4.on('s4-feedback', renderRoute), S4.on('s4-route', renderRoute), S4.on('midi-ports', renderRoute), () => clearTimeout(holdTimer)];
      render();
      S4.modal('Settings', body, { cls: 'wide', onClose: () => offs.forEach(f => f()) });
    },
  };
})(window.S4);
