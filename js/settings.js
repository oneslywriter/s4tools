'use strict';
// Settings: theme, MIDI ports, MIDI feedback, the scene channel, how start / stop is sent, follow, the MIDI monitor.
(function (S4) {
  const h = S4.h;
  const M = S4.midi;

  function statusText() {
    if (M.status === 'unsupported') return ['This browser has no Web MIDI. s4tools needs Chrome or Edge on a computer.', 'err'];
    if (M.status === 'denied') return ['This page may not use MIDI. Allow it in the browser\'s site settings, then press Try again. In Firefox, use Chrome or Edge on a computer instead.', 'err'];
    if (M.status === 'init') return [S4.app.midiLater ? 'MIDI starts when you open Live or Build.' : 'Asking for MIDI…', ''];
    if (M.connected() && M.answer === 'none') return ['The S-4 didn\'t reply to the last start / stop, so MIDI isn\'t getting through. Reloading the page reconnects. If that doesn\'t do it, make sure the S-4 isn\'t in USB storage mode, plug it in again, or restart the browser.', 'err'];
    if (S4.net.on && !M.connected()) return [`No connection to the S-4 at ${S4.net.host}. ${S4.net.why}`, 'warn'];
    const outs = M.outputs().filter(p => p.state === 'connected').length, ins = M.inputs().filter(p => p.state === 'connected').length;
    const ports = `${outs} MIDI output${outs === 1 ? '' : 's'} and ${ins} input${ins === 1 ? '' : 's'} here.`;
    return [M.connected() ? `Talking to ${M.out.name}. ${ports}` : `No S-4 yet: connect it over USB, or choose its port below. ${ports}`, M.connected() ? 'ok' : 'warn'];
  }

  // whether the S-4 answers with MIDI feedback (S4.midi.fb), and what that gives
  const FB_MEM = {
    2: 'The S-4 answers with MIDI feedback, and is still finding its knobs. That takes about 20 seconds after the S-4 app starts. A controller on its MIDI jacks and s4tools already follow each other.',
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
    const knobs = FB_MEM[fb.mem] || 'The S-4 answers with MIDI feedback. A knob turned on the S-4 shows up in Live, and so does a scene or project loaded there (checked as far as the S-4\'s MIDI ports, not with Live yet). A controller on its MIDI jacks keeps up too.';
    if (fb.thresh >= 2) return knobs + ` Threshold REC on the S-4 is installed${M.FB_UNTESTED ? ' (untested)' : ''}: in Threshold mode, the recorder's → menu offers it.`;
    return knobs + (fb.thresh === 1 ? ' Threshold REC on the S-4 is installed, but switched off.' : '');
  }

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
      const offs = [S4.on('midi-ports', render), S4.on('s4-feedback', renderFb), S4.on('midi-log', renderLog)];
      render();
      S4.modal('Settings', body, { cls: 'wide', onClose: () => offs.forEach(f => f()) });
    },
  };
})(window.S4);
