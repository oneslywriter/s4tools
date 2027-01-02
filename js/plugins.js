'use strict';
// Plugins: the s4tools plugin pack (js/pack.js) for the S-4. How to get it on there, Install (it writes the plugins to
// the S-4's drive in USB storage mode, Chrome and Edge) or the pack as a zip, what the drive already has, and a card
// per plugin: its knobs, its own screen picture (the plugin's .glsl drawn live as the S-4 draws it) and a few seconds
// of it to listen to. The pack's list and the pictures load the first time the view opens.
(function (S4) {
  const h = S4.h;
  const P = S4.pack;
  const GROUPS = [
    { kind: 'material', label: 'Instruments', slots: ['material'], note: 'They play MIDI notes on the track\'s channel.' },
    { kind: 'effect', label: 'Effects', slots: ['granular', 'filter', 'color', 'space'], note: 'Any of the four effect slots.' },
    { kind: 'modulator', label: 'Modulators', slots: [], note: 'Hold MOD and press a shape button to pick modulator 1-4. Its triangle opens MODULATION SOURCE, where USER opens the PATCH BROWSER.' },
  ];
  const STATES = { current: 'Installed', changed: 'Update available', missing: 'Not installed' };
  const BUTTONS = ['Triangle', 'Square'];

  const els = {};
  const cards = new Map(); // id -> card: { p, el, tick, state, values, params (Float32Array: param1-16 for the picture), screen... }
  const ticked = new Set();
  let shown = false, loaded = false, loading = null;
  let busy = '';        // what is under way: '' | 'check' | 'ask' (the notice before installing) | 'install' | 'zip'
  let progress = '';    // "3 / 16" while installing
  let drive = null;     // the drive as S4.pack.status saw it last: { experimental, plugins, others }
  let checkedAt = 0;
  let done = null;      // the last install: { n, experimental }
  let reveal = null;    // a plugin to bring into view once the cards are there

  S4.plugins = {
    mount(el) {
      el.append(els.scroll = h('div', { class: 'pg' }, els.inner = h('div', { class: 'pg-in' })));
      els.inner.append(top(), els.groups = h('div', { class: 'pg-groups' }));
      document.addEventListener('visibilitychange', () => screens.wake());
      renderBar();
    },
    show(on) {
      shown = on;
      if (!on) { demo.stop(); if (S4.ownir && S4.ownir.stop) S4.ownir.stop(); }
      if (on) {
        load();
        renderBar();
        quietCheck();
      }
      screens.wake();
    },
    // stops a card's demo (Your own reverb's Listen, js/ownir.js, plays one sound at a time with them)
    stopDemo() { demo.stop(); },
    // bring a plugin's card into view, after S4.app.setView('plugins')
    reveal(id) {
      reveal = id;
      if (loaded) showCard();
    },
  };

  // ---------- the top: what it is, the steps, Install ----------
  function top() {
    // a step: its number and name in an outlined box, joined to the next by a line (Torso's device chain), what to do under it
    const step = (n, title, text) => h('li', { class: 'pg-step' },
      h('span', { class: 'pg-step-k' }, h('span', { class: 'pg-step-no' }, n), h('span', { class: 'pg-step-t' }, title)),
      h('i', { class: 'pg-step-line' }), h('span', { class: 'pg-step-d' }, text));
    els.install = h('button', { class: 'btn primary', onclick: install }, S4.icon('export'), els.installLbl = h('span'));
    els.check = h('button', { class: 'btn', onclick: check, title: 'Read what the S-4\'s drive has: which plugins, and whether experimental mode is on' }, 'Check the S-4');
    els.zip = h('button', { class: 'btn', onclick: zip, title: 'The plugins and the experimental-mode file in a zip, to copy onto the S-4\'s drive by hand' }, S4.icon('export'), els.zipLbl = h('span'));
    els.untick = h('button', { class: 'btn sm', onclick: () => { ticked.clear(); cards.forEach(c => { c.tick.checked = false; c.el.classList.remove('ticked'); }); renderBar(); } }, 'Untick');
    els.status = h('div', { class: 'pg-status' });
    els.done = h('div', { class: 'pg-done', hidden: true });
    return h('section', { class: 'pg-top' },
      h('div', { class: 'pg-lead' },
        h('h1', { class: 'pg-title' }, 'Plugins for the S-4'),
        els.lead = h('p', { class: 'pg-text' }, 'Instruments, effects and a modulator for the S-4, free (MIT licence). They run in its experimental mode; the pack turns it on.')),
      h('ol', { class: 'pg-steps' },
        S4.net.on ? step('1', 'Connected', `The S-4 is reached over the network, at ${S4.net.host}. No USB storage mode.`)
          : step('1', 'USB storage mode', 'Put the S-4 in USB storage mode and connect it to this computer.'),
        els.step2 = step('2', 'Install', ''),
        step('3', 'Restart the S-4', (S4.net.on ? 'Save your project on the S-4, then switch it off and on again.' : 'Eject its drive here, then switch the S-4 off and on again.')),
        step('4', 'Pick a plugin', 'Hold CTRL and press the slot\'s button: the type menu opens. Press again until USER is highlighted, let go of CTRL. Turn the select knob to the plugin and press the triangle.')),
      h('div', { class: 'pg-bar' }, els.install, els.check, els.zip, els.untick, els.status),
      els.done,
      h('p', { class: 'pg-tips' },
        'On the S-4, CLEAR + triangle unloads a plugin, and CLEAR + turning a knob resets that knob. Torso doesn\'t document experimental mode.'),
      h('p', { class: 'pg-tips' },
        'To turn it all off, delete ', h('code', null, P.EXPERIMENTAL), ' from the top of the drive and the ', h('code', null, 'S4T_*'),
        ' folders from ', h('code', null, 'PLUGINS'), ', then restart the S-4.'));
  }

  // the plugins Install and the zip take: the ticked ones, or all
  const chosen = () => P.list.filter(p => !ticked.size || ticked.has(p.id)).map(p => p.id);

  function renderBar() {
    const fs = S4.drive.supported, n = ticked.size, all = P.list.length;
    els.install.hidden = els.check.hidden = !fs;
    els.install.disabled = els.check.disabled = els.zip.disabled = !loaded || !!busy;
    els.installLbl.textContent = busy === 'install' ? `Installing ${progress}` : n ? `Install ${n} on the S-4` : `Install ${all ? 'all ' + all : 'all'} on the S-4`;
    els.zipLbl.textContent = busy === 'zip' ? 'Making the zip' : n ? `Download ${n} (zip)` : 'Download the pack (zip)';
    els.zip.classList.toggle('primary', !fs);
    els.untick.hidden = !n;
    els.step2.querySelector('.pg-step-t').textContent = fs ? 'Install' : 'Download';
    els.step2.querySelector('.pg-step-d').textContent = fs ? 'Install below copies the plugins to the S-4\'s drive and turns on experimental mode.'
      : 'Download the pack below and copy it onto the S-4\'s drive.';
    renderStatus();
    renderDone();
  }

  function renderStatus() {
    const s = els.status;
    s.replaceChildren();
    s.className = 'pg-status';
    if (!S4.drive.supported) {
      s.append(h('span', { class: 'pg-st-txt' }, 'This browser can\'t write to the S-4\'s drive (Chrome and Edge can). Unzip the pack, then copy the experimental-mode file to the top of the S-4\'s drive and the plugin folders into its PLUGINS folder.'));
      return;
    }
    if (busy === 'check') { s.append(h('i', { class: 'dot' }), h('span', { class: 'pg-st-txt' }, 'Reading the S-4\'s drive…')); return; }
    if (!drive) { s.append(h('i', { class: 'dot' }), h('span', { class: 'pg-st-txt' }, 'The S-4\'s drive isn\'t checked yet.')); return; }
    const n = { current: 0, changed: 0, missing: 0 };
    Object.values(drive.plugins).forEach(v => { n[v]++; });
    const parts = [];
    if (n.current) parts.push(`${n.current} installed`);
    if (n.changed) parts.push(`${n.changed} with an update`);
    if (n.missing) parts.push(`${n.missing} not installed`);
    const good = drive.experimental && !n.changed && !n.missing && !(drive.own || []).some(o => !o.current);
    s.classList.add(good ? 'ok' : 'warn');
    s.append(h('i', { class: 'dot' }),
      h('span', { class: 'pg-st-txt' },
        h('b', null, drive.experimental ? 'Experimental mode on' : 'Experimental mode off'),
        drive.experimental ? '' : ' (Install turns it on)', '. ', `On the drive: ${parts.join(', ')}.`,
        drive.own && drive.own.length ? h('span', { class: 'pg-others', title: drive.own.map(o => o.id).join(', ') },
          ` ${drive.own.length} reverb${drive.own.length === 1 ? '' : 's'} of your own` + ownNote(drive.own)) : null,
        drive.others.length ? h('span', { class: 'pg-others', title: drive.others.join(', ') }, ` And ${drive.others.length} other plugin${drive.others.length === 1 ? '' : 's'}.`) : null));
  }

  // the reverbs of your own whose compiled part isn't the pack's: what Install does for them
  function ownNote(own) {
    const old = own.filter(o => !o.current), n = old.length;
    if (!n) return '.';
    const none = old.every(o => o.missing);
    return ` (${n} ${none ? 'without' : 'without the pack\'s latest'} compiled part: Install ${n === 1 ? 'gives it' : 'gives them'} the pack's).`;
  }

  function renderDone() {
    els.done.hidden = !done;
    if (!done) return;
    els.done.replaceChildren(
      h('span', { class: 'pg-done-t' },
        h('b', null, `${done.n} plugin${done.n === 1 ? ' is' : 's are'} on the S-4${done.experimental ? ', and experimental mode is on' : ''}.`),
        done.refreshed && done.refreshed.length ? ` Your own reverb${done.refreshed.length === 1 ? '' : 's'} ${done.refreshed.join(', ')} got the pack's new compiled part.` : '',
        done.failed && done.failed.length ? ` ${done.failed.join(', ')} couldn't be given it: make ${done.failed.length === 1 ? 'it' : 'them'} again.` : '',
        S4.net.on ? ' Now save your project on the S-4, then switch it off and on again.' : ' Now eject the S-4\'s drive, then switch the S-4 off and on again.'),
      h('span', { class: 'sp' }),
      h('button', { class: 'btn', title: 'Close', onclick: () => { done = null; renderDone(); } }, S4.icon('x')));
  }

  function renderStates() {
    cards.forEach((c, id) => {
      const st = drive && drive.plugins[id];
      c.state.hidden = !st;
      c.state.className = 'pg-state ' + (st || '');
      c.state.replaceChildren(h('i', { class: 'dot' }), st ? STATES[st] : '');
    });
  }

  // plain-language errors for the toasts
  function why(e, what) {
    const n = e && e.name, m = String((e && e.message) || e || '');
    if (S4.net.on && e instanceof DOMException) return `${what} stopped: ${m}`; // the S-4 or s4net.py says why
    if (n === 'NotAllowedError' || n === 'SecurityError') return 'Chrome may not edit files on the S-4\'s drive. Try again and allow it.';
    if (n === 'NotFoundError' || n === 'NotReadableError' || n === 'InvalidStateError') return 'The S-4\'s drive can\'t be reached. Is the S-4 still in USB storage mode? Then try again.';
    if (n === 'QuotaExceededError') return 'The S-4\'s drive is full. Make some room on it, then try again.';
    if (n === 'NoModificationAllowedError') return 'The S-4\'s drive can\'t be written to right now. Eject it, connect it again and try again.';
    if ((n === 'TypeError' && /fetch|network/i.test(m)) || /: \d{3}$/.test(m)) return 'The plugin files didn\'t load from this site. Check the connection, then try again.';
    return `${what} stopped: ${m}`;
  }
  const cancelled = e => e && e.name === 'AbortError';

  // ---------- the drive ----------
  async function readDrive(dir) {
    drive = await P.status(dir);
    checkedAt = Date.now();
    // the reverbs of your own on it: remembered, so Live and Build know them (js/ownir.js)
    if (S4.ownir) {
      for (const o of drive.own || []) { const st = S4.ownir.parseSettings(o.settings); S4.ownir.remember(o.id, st.values, st.file); }
      // a name s4tools remembers that holds another plugin now
      for (const id of drive.others || []) if (S4.ownir.plugin(id)) S4.ownir.forget(id);
    }
  }

  // When the view opens: the remembered drive, if this page may already read it (no prompt without a click).
  async function quietCheck() {
    if (!S4.drive.supported || busy || Date.now() - checkedAt < 5000) return;
    const dir = await S4.drive.known();
    if (!dir || busy) return;
    busy = 'check';
    renderBar();
    try { await P.load(); await readDrive(dir); } catch (e) { drive = null; } finally { busy = ''; renderBar(); renderStates(); }
  }

  async function check() {
    if (busy) return;
    let dir;
    try { dir = await S4.drive.root(); } catch (e) { if (!cancelled(e)) S4.toast(why(e, 'Checking'), 'err'); return; }
    if (!dir) return;
    busy = 'check';
    renderBar();
    try { await readDrive(dir); } catch (e) { drive = null; S4.toast(why(e, 'Checking'), 'err'); } finally { busy = ''; renderBar(); renderStates(); }
  }

  async function install() {
    if (busy || !loaded) return;
    const ids = chosen();
    let dir;
    // first: Chrome only asks for the folder (or permission) right after a click
    try { dir = await S4.drive.root(); } catch (e) { if (!cancelled(e)) S4.toast(why(e, 'Installing'), 'err'); return; }
    if (!dir) return;
    // the first time, what installing means (S4.pack.notice): Cancel writes nothing
    busy = 'ask';
    renderBar();
    const go = await P.notice(dir, 'Install').catch(e => { console.error(e); return false; });
    busy = '';
    if (!go) { renderBar(); return; }
    busy = 'install';
    progress = `0 / ${ids.length}`;
    done = null;
    renderBar();
    try {
      const r = await P.install(dir, ids, (id, i, n) => { progress = `${i + 1} / ${n}`; renderBar(); });
      done = { n: r.written.length, experimental: r.experimental || null, refreshed: r.refreshed || [], failed: r.failed || [] };
      try { await readDrive(dir); } catch (e) { drive = null; }
      S4.toast(S4.net.on ? 'Installed. Restart the S-4' : 'Installed. Eject the S-4\'s drive, then restart the S-4');
    } catch (e) {
      S4.toast(why(e, 'Installing'), 'err');
      try { await readDrive(dir); } catch (e2) { /* the drive went away */ }
    } finally {
      busy = '';
      renderBar();
      renderStates();
    }
  }

  async function zip() {
    if (busy || !loaded) return;
    const ids = chosen();
    busy = 'zip';
    renderBar();
    try {
      const blob = await P.zip(ids);
      S4.download(blob, ids.length === P.list.length ? 's4tools-plugins.zip' : `s4tools-plugins-${ids.length}.zip`);
      S4.toast('Unzip it, then copy PLUGINS and the experimental-mode file to the top of the S-4\'s drive');
    } catch (e) {
      S4.toast(why(e, 'The zip'), 'err');
    } finally {
      busy = '';
      renderBar();
    }
  }

  // ---------- the cards ----------
  function load() {
    if (loaded || loading) return loading;
    els.groups.replaceChildren(h('p', { class: 'pg-wait' }, 'Loading the plugins…'));
    loading = P.load().then(() => {
      loaded = true;
      renderGroups();
      renderBar();
      renderStates();
      if (reveal) showCard();
    }).catch(e => {
      console.warn('Plugins:', e);
      els.groups.replaceChildren(h('p', { class: 'pg-wait' }, 'The plugin list didn\'t load. Check the connection, then ',
        h('button', { class: 'btn sm', onclick: () => load() }, 'Try again')));
    }).finally(() => { loading = null; });
    return loading;
  }

  function renderGroups() {
    els.groups.replaceChildren();
    const by = k => P.list.filter(p => p.kind === k);
    const counts = GROUPS.map(g => by(g.kind).length);
    els.lead.textContent = `${counts.reduce((a, b) => a + b, 0)} plugins for the S-4, free (MIT licence): ${counts[0]} instrument${counts[0] === 1 ? '' : 's'}, `
      + `${counts[1]} effect${counts[1] === 1 ? '' : 's'} and ${counts[2] === 1 ? 'a modulator' : counts[2] + ' modulators'}. They run in its experimental mode; the pack turns it on.`;
    for (const g of GROUPS) {
      const list = by(g.kind);
      if (!list.length) continue;
      els.groups.append(h('section', { class: 'pg-group', 'data-kind': g.kind },
        h('div', { class: 'pg-ghead' },
          h('h2', { class: 'pg-gname' }, g.label),
          g.slots.map(s => h('span', { class: 'pg-slot' }, S4.icon('s4' + s), s)),
          h('span', { class: 'pg-gnote' }, g.note)),
        h('div', { class: 'pg-grid' }, list.map(p => card(p).el))));
    }
    // a reverb from the user's own impulse response (js/ownir.js), after the groups, not one of them
    if (S4.ownir && !els.own) els.groups.after(els.own = S4.ownir.section());
  }

  function card(p) {
    const old = cards.get(p.id);
    if (old) return old;
    const c = { p, values: {}, params: new Float32Array(16) };
    for (const k of p.params) setValue(c, k, P.defaultOf(k));
    const glsl = p.files.find(f => /\.glsl$/i.test(f));
    c.tick = h('input', {
      type: 'checkbox', class: 'pg-tick',
      onchange: () => { if (c.tick.checked) ticked.add(p.id); else ticked.delete(p.id); c.el.classList.toggle('ticked', c.tick.checked); renderBar(); },
    });
    c.state = h('span', { class: 'pg-state', hidden: true });
    const [maker, ...rest] = p.name.split(' ');
    const knobs = p.params.slice().sort((a, b) => a.index - b.index);
    if (p.demo) {
      c.listen = h('button', {
        class: 'pg-listen', type: 'button', 'aria-pressed': 'false', onclick: e => { e.stopPropagation(); demo.toggle(c); },
        title: p.kind === 'effect' ? `Listen: a loop played dry for 4 seconds, then through ${p.name}. Rendered on the S-4 by the plugin itself.`
          : `Listen: ${p.name} playing a short phrase. Rendered on the S-4 by the plugin itself.`,
      }, c.listenIcon = S4.icon('play'), c.listenLbl = h('span', null, 'Listen'), h('i', { class: 'pg-listen-p' }));
    }
    c.el = h('article', { class: 'pg-card', 'data-id': p.id },
      glsl ? h('div', {
        class: 'pg-screen' + (c.listen ? ' has-demo' : ''), onclick: c.listen ? () => demo.toggle(c) : null,
        title: 'The plugin\'s own picture, as the S-4 shows it. Move its knobs below.' + (c.listen ? ' Click to listen.' : ''),
      }, c.canvas = h('canvas')) : null,
      h('div', { class: 'pg-chead' },
        h('label', { class: 'pg-name', title: `Tick to install or download only the ticked plugins. On the drive: PLUGINS/${p.id}.torsoplugin` },
          c.tick, rest.length ? [h('span', { class: 'pg-maker' }, maker), ' ', rest.join(' ')] : maker),
        h('span', { class: 'sp' }), c.state, c.listen),
      h('p', { class: 'pg-about' }, p.about),
      knobs.length ? h('div', { class: 'pg-knobs' }, knobs.map(k => knob(c, k))) : null,
      p.actions.length ? h('div', { class: 'pg-acts' }, p.actions.map(a => h('span', { class: 'pg-act' },
        h('span', { class: 'pg-act-b' }, BUTTONS[a.index] || `Button ${a.index + 1}`), a.label, a.states ? h('span', { class: 'pg-act-s' }, a.states.join(' / ')) : null))) : null);
    if (glsl) { c.glsl = glsl; screens.add(c); }
    cards.set(p.id, c);
    return c;
  }

  function showCard() {
    const c = cards.get(reveal);
    reveal = null;
    if (!c) return;
    c.el.scrollIntoView({ block: 'center' });
    c.el.classList.remove('flash');
    void c.el.offsetWidth; // restart the animation
    c.el.classList.add('flash');
  }

  // ---------- a knob: its number, name and value over a bar, as the S-4's pages draw one ----------
  const decimals = s => (String(s).split('.')[1] || '').length;
  const num = (k, v) => {
    const [lo, hi] = P.range(k), span = hi - lo;
    const d = k.step ? decimals(k.step) : span >= 100 ? 0 : span >= 10 ? 1 : 2;
    const s = (+v).toFixed(d);
    return lo < 0 && +s > 0 ? '+' + s : s;
  };
  // a value as the screen shows it: a stepped choice's name, or the number with its unit
  function fmt(k, v) {
    if (k.states) return k.states[Math.round(v)] != null ? k.states[Math.round(v)] : '';
    const s = num(k, v);
    if (!k.unit) return s;
    if (k.unit === 'x') return 'x' + s;
    return /^[a-z]/i.test(k.unit) ? `${s} ${k.unit}` : s + k.unit;
  }
  // a knob's position (0-1, as the S-4 draws it) and its value: a knob with a curve (pack.json, as js/user.js reads
  // it) gives the value e^(curve x) - 1 of the way, over e^curve - 1
  const shape = (k, x) => (k.curve ? Math.expm1(k.curve * x) / Math.expm1(k.curve) : x);
  const unshape = (k, y) => (k.curve ? Math.log1p(y * Math.expm1(k.curve)) / k.curve : y);
  const norm = (k, v) => { const [lo, hi] = P.range(k); return hi > lo ? unshape(k, S4.clamp((v - lo) / (hi - lo), 0, 1)) : 0; };
  const atPos = (k, x) => { const [lo, hi] = P.range(k); return lo + shape(k, S4.clamp(x, 0, 1)) * (hi - lo); };
  function snap(k, v) {
    const [lo, hi] = P.range(k);
    v = S4.clamp(+v || 0, lo, hi);
    const st = k.states ? 1 : k.step;
    if (st) v = S4.clamp(lo + Math.round((v - lo) / st) * st, lo, hi);
    return Math.round(v * 1e6) / 1e6;
  }
  function setValue(c, k, v) {
    c.values[k.label] = v;
    // the S-4 gives a shader each knob in its own units (a stepped choice: its position); one it doesn't declare is 0
    if (k.index >= 0 && k.index < 16) c.params[k.index] = v;
  }
  function hint(k) {
    const [lo, hi] = P.range(k);
    const range = k.states ? k.states.join(', ') : `${fmt(k, lo)} to ${fmt(k, hi)}`;
    let t = `Knob ${k.index + 1}: ${k.label}, ${range}. It starts at ${fmt(k, P.defaultOf(k))}.`;
    if (/^bpm$/i.test(k.label)) t += ' No clock reaches a plugin, so set the tempo here.';
    return t + '\nDrag, or use the arrow keys (Shift: bigger steps). Double-click: back to the start.';
  }

  function knob(c, k) {
    const [lo, hi] = P.range(k);
    const fill = h('i', { class: 'pk-fill' });
    const bar = h('span', { class: 'pk-bar' }, fill);
    const steps = k.states ? k.states.length - 1 : k.step ? Math.round((hi - lo) / k.step) : 0;
    if (steps > 1 && steps <= 24) for (let i = 1; i < steps; i++) bar.append(h('i', { class: 'pk-step', style: { left: (i / steps * 100).toFixed(2) + '%' } }));
    const val = h('span', { class: 'pk-val' });
    const el = h('div', {
      class: 'pk', tabindex: 0, role: 'slider', title: hint(k),
      'aria-label': `Knob ${k.index + 1}, ${k.label}`, 'aria-valuemin': lo, 'aria-valuemax': hi,
    }, h('span', { class: 'pk-no' }, k.index + 1), h('span', { class: 'pk-label' }, k.label), val, bar);
    const upd = () => {
      const v = c.values[k.label];
      fill.style.width = (norm(k, v) * 100).toFixed(2) + '%';
      val.textContent = fmt(k, v);
      el.setAttribute('aria-valuenow', v);
      el.setAttribute('aria-valuetext', val.textContent);
    };
    const set = v => { setValue(c, k, snap(k, v)); upd(); screens.touch(); };
    // on the bar the value follows the pointer; elsewhere (or with Shift) a drag moves it, Shift 10x finer
    el.addEventListener('pointerdown', e => {
      if (e.button !== 0) return;
      e.preventDefault();
      el.focus({ preventScroll: true });
      const r = bar.getBoundingClientRect();
      const onBar = e.clientY >= r.top - 6 && e.clientY <= r.bottom + 6;
      const at = x => atPos(k, (x - r.left) / r.width);
      const f0 = norm(k, c.values[k.label]), x0 = e.clientX;
      if (onBar && !e.shiftKey) set(at(e.clientX));
      S4.capture(el, e.pointerId);
      el.classList.add('drag');
      const move = ev => {
        if (onBar && !ev.shiftKey) set(at(ev.clientX));
        else set(atPos(k, f0 + ((ev.clientX - x0) / r.width) * (ev.shiftKey ? 0.1 : 1)));
      };
      const up = () => {
        el.classList.remove('drag');
        el.removeEventListener('pointermove', move);
        el.removeEventListener('pointerup', up);
        el.removeEventListener('pointercancel', up);
      };
      el.addEventListener('pointermove', move);
      el.addEventListener('pointerup', up);
      el.addEventListener('pointercancel', up);
    });
    el.addEventListener('dblclick', () => set(P.defaultOf(k)));
    el.addEventListener('keydown', e => {
      // a stepped knob by its steps, any other by a hundredth of its travel (along its curve)
      const st = k.states ? 1 : k.step, big = e.shiftKey ? (k.states ? 1 : 10) : 1;
      const v = c.values[k.label];
      const by = d => set(st ? v + d * st * big : atPos(k, norm(k, v) + d * 0.01 * big));
      if (e.key === 'ArrowRight' || e.key === 'ArrowUp') by(1);
      else if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') by(-1);
      else if (e.key === 'Home') set(lo);
      else if (e.key === 'End') set(hi);
      else return;
      e.preventDefault();
      e.stopPropagation();
    });
    upd();
    return el;
  }

  // ---------- the demos ----------
  // A few seconds of each plugin (pack.json's demo: plugins/demos/<id>.ogg), rendered on the S-4 through its own Pure
  // Data by device/user-plugins/make_demos.sh. One plays at a time, and its card's picture moves with it.
  const demo = (() => {
    const DRY = 4; // an effect's demo is dry for 4 s, then wet
    let ac = null, gain = null, an = null, data = null, cur = null, seq = 0, en = 0;
    const bufs = new Map();
    function mark(c, on, wet) {
      c.listen.classList.toggle('on', on);
      c.listen.setAttribute('aria-pressed', String(on));
      const icon = S4.icon(on ? 'stop' : 'play');
      c.listenIcon.replaceWith(icon);
      c.listenIcon = icon;
      c.listenLbl.textContent = !on ? 'Listen' : c.p.kind !== 'effect' ? 'Stop' : wet ? 'Wet' : 'Dry';
      c.el.classList.toggle('playing', on);
    }
    function stop() {
      seq++;
      if (!cur) return;
      const { c, src, timer } = cur;
      cur = null;
      clearTimeout(timer);
      try { src.stop(); } catch (e) { /* never started */ }
      src.disconnect();
      mark(c, false);
    }
    async function toggle(c) {
      const again = cur && cur.c === c;
      stop();
      if (S4.ownir && S4.ownir.stop) S4.ownir.stop();
      if (again) return;
      const my = seq;
      c.listen.classList.add('wait');
      try {
        if (!ac) {
          ac = new AudioContext();
          gain = ac.createGain();
          gain.gain.value = 0.8;
          an = ac.createAnalyser();
          an.fftSize = 1024;
          data = new Float32Array(an.fftSize);
          gain.connect(an);
          an.connect(ac.destination);
        }
        if (ac.state === 'suspended') await ac.resume();
        let b = bufs.get(c.p.id);
        if (!b) {
          const r = await fetch(P.BASE + c.p.demo);
          if (!r.ok) throw new Error(`${c.p.demo}: ${r.status}`);
          b = await ac.decodeAudioData(await r.arrayBuffer());
          bufs.set(c.p.id, b);
        }
        if (my !== seq) return; // stopped, or another one started, while it loaded
        const src = ac.createBufferSource();
        src.buffer = b;
        src.connect(gain);
        src.onended = () => { if (cur && cur.src === src) stop(); };
        src.start();
        const timer = c.p.kind === 'effect' ? setTimeout(() => { if (cur && cur.c === c) mark(c, true, true); }, DRY * 1000) : 0;
        cur = { c, src, timer };
        c.listen.style.setProperty('--dur', b.duration.toFixed(2) + 's');
        mark(c, true, false);
        screens.wake();
      } catch (e) {
        if (my === seq) S4.toast(e && e.name === 'EncodingError' ? 'This browser can\'t play the demo (Ogg Opus). Chrome, Edge and Firefox can.' : `The demo didn't play: ${(e && e.message) || e}`, 'err');
      } finally {
        c.listen.classList.remove('wait');
      }
    }
    // the playing card's amplitude and energy, as the S-4 would give them to its shader for this sound
    function levels(dt) {
      an.getFloatTimeDomainData(data);
      let s = 0;
      for (let i = 0; i < data.length; i++) s += data[i] * data[i];
      const a = S4.clamp(Math.sqrt(s / data.length) * 1.5, 0, 1);
      en += (a - en) * Math.min(1, dt * 2.5);
      return [a, en];
    }
    return { toggle, stop, levels, get card() { return cur && cur.c; } };
  })();
  S4.plugins.demo = demo;

  // ---------- the pictures ----------
  // Every plugin's .glsl, drawn with one WebGL2 context (a page gets about 16) into each card's own 2D canvas, only for
  // the cards on screen, at about 30 frames a second, and not while the view or the tab is hidden. The S-4 gives its
  // shaders resolution, amplitude, energy, time and param1-16 (each knob in its own units, as on its screen), with uv
  // (0-1, y up) in and color out. amplitude follows the recorder's meter while it listens to the S-4; otherwise a
  // slow made-up beat. No WebGL2, or a shader that doesn't compile: that card shows no picture.
  const screens = (() => {
    const VS = '#version 300 es\nout vec2 uv;\nvoid main() {\n  vec2 p = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));\n'
      + '  uv = p;\n  gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);\n}\n';
    const HEAD = '#version 300 es\nprecision highp float;\n';
    // what the S-4 provides, declared here when a shader leaves it out
    const DECL = [['uniform', 'vec2', 'resolution'], ['uniform', 'float', 'amplitude'], ['uniform', 'float', 'energy'], ['uniform', 'float', 'time'],
      ...Array.from({ length: 16 }, (_, i) => ['uniform', 'float', 'param' + (i + 1)]), ['in', 'vec2', 'uv'], ['out', 'vec4', 'color']];
    const MAXW = 720;
    const still = matchMedia('(prefers-reduced-motion: reduce)');
    let gl = null, glc = null, vs = null, broken = false, lost = false;
    let raf = 0, last = 0, dirty = true, energy = 0;
    const t0 = performance.now();
    const all = new Set(), on = new Set(); // cards with a picture; those on screen
    const byCanvas = new Map();
    let io = null, ro = null;

    function context() {
      if (gl || broken) return gl;
      glc = document.createElement('canvas');
      glc.width = glc.height = 4;
      try { gl = glc.getContext('webgl2', { alpha: false, antialias: false, depth: false, stencil: false, preserveDrawingBuffer: false, powerPreference: 'low-power' }); } catch (e) { gl = null; }
      if (!gl) { broken = true; console.warn('Plugins: no WebGL2 in this browser, so the plugins\' pictures aren\'t drawn'); return null; }
      glc.addEventListener('webglcontextlost', e => { e.preventDefault(); lost = true; });
      glc.addEventListener('webglcontextrestored', () => {
        lost = false;
        vs = null;
        all.forEach(c => { if (c.prog) { c.prog = undefined; build(c); } });
        wake();
      });
      return gl;
    }

    function shader(type, src) {
      const s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) {
        const log = gl.getShaderInfoLog(s);
        gl.deleteShader(s);
        throw new Error(log || 'compile failed');
      }
      return s;
    }

    function build(c) {
      if (!context() || lost) return;
      try {
        if (!vs) vs = shader(gl.VERTEX_SHADER, VS);
        const body = c.src.replace(/^\s*#version[^\n]*\n/, '');
        // as written first; if that fails, again with what the S-4 provides and the shader doesn't declare
        let fs;
        try { fs = shader(gl.FRAGMENT_SHADER, HEAD + body); } catch (e) {
          const missing = DECL.filter(([q, , n]) => !new RegExp(`\\b${q}\\s+\\w+\\s+${n}\\s*;`).test(body)).map(d => d.join(' ') + ';\n').join('');
          if (!missing) throw e;
          try { fs = shader(gl.FRAGMENT_SHADER, HEAD + missing + body); } catch (e2) { throw e; }
        }
        const prog = gl.createProgram();
        gl.attachShader(prog, vs);
        gl.attachShader(prog, fs);
        gl.linkProgram(prog);
        gl.deleteShader(fs);
        if (!gl.getProgramParameter(prog, gl.LINK_STATUS) && !gl.isContextLost()) throw new Error(gl.getProgramInfoLog(prog) || 'link failed');
        const u = n => gl.getUniformLocation(prog, n);
        c.loc = { resolution: u('resolution'), amplitude: u('amplitude'), energy: u('energy'), time: u('time'), p: Array.from({ length: 16 }, (_, i) => u('param' + (i + 1))) };
        c.prog = prog;
        dirty = true;
      } catch (e) {
        console.warn(`Plugins: ${c.p.id}'s picture (${c.glsl}) didn't compile, so its card has none.`, e.message);
        drop(c);
      }
    }

    // a card without a picture: no shader, no WebGL2, or it didn't compile
    function drop(c) {
      c.prog = null;
      on.delete(c);
      all.delete(c);
      if (io) io.unobserve(c.canvas);
      if (ro) ro.unobserve(c.canvas);
      c.el.classList.add('no-pic');
    }

    function fetchShader(c) {
      if (c.src != null || c.fetching) return;
      if (!context()) { drop(c); return; }
      c.fetching = true;
      fetch(`${P.BASE}${c.p.id}.torsoplugin/${c.glsl}`, { cache: 'no-cache' })
        .then(r => { if (!r.ok) throw new Error(`${c.glsl}: ${r.status}`); return r.text(); })
        .then(t => { c.src = t; build(c); wake(); })
        .catch(e => { console.warn(`Plugins: ${c.p.id}'s picture didn't load.`, e.message); drop(c); })
        .finally(() => { c.fetching = false; });
    }

    function observers() {
      if (io) return;
      io = new IntersectionObserver(es => {
        for (const e of es) {
          const c = byCanvas.get(e.target);
          if (!c || c.prog === null) continue;
          if (e.isIntersecting) { on.add(c); fetchShader(c); } else on.delete(c);
        }
        dirty = true;
        wake();
      }, { root: els.scroll, rootMargin: '160px 0px' });
      ro = new ResizeObserver(es => {
        const dpr = Math.min(2, devicePixelRatio || 1);
        for (const e of es) {
          const c = byCanvas.get(e.target), r = e.contentRect;
          if (!c || !r.width || !r.height) continue;
          const w = Math.min(MAXW, Math.round(r.width * dpr)), ht = Math.max(1, Math.round(w * r.height / r.width));
          if (c.canvas.width !== w || c.canvas.height !== ht) { c.canvas.width = w; c.canvas.height = ht; c.ctx = null; }
        }
        dirty = true;
        wake();
      });
    }

    function add(c) {
      observers();
      c.prog = undefined; // not built yet
      all.add(c);
      byCanvas.set(c.canvas, c);
      io.observe(c.canvas);
      ro.observe(c.canvas);
    }

    const running = () => shown && !document.hidden && on.size > 0 && !!gl && !lost;
    function wake() {
      if (running()) { if (!raf) raf = requestAnimationFrame(frame); } else if (raf) { cancelAnimationFrame(raf); raf = 0; }
    }

    // amplitude and energy: the recorder's level while it listens to the S-4, else a gentle beat at 120 bpm
    function levels(t, dt) {
      const R = S4.rec;
      let a;
      if (R && R.on && typeof R.level === 'number') a = S4.clamp(R.level, 0, 1);
      else if (still.matches) a = 0.12;
      else {
        const b = t * 2, ph = b - Math.floor(b), accent = Math.floor(b) % 4 === 0 ? 1 : 0.55;
        a = 0.05 + 0.22 * accent * Math.exp(-ph * 3.2) + 0.02 * Math.sin(t * 0.83);
      }
      energy += (a - energy) * Math.min(1, dt * 2.5);
      return [a, energy];
    }

    function frame(now) {
      raf = 0;
      if (!running()) return;
      raf = requestAnimationFrame(frame);
      if (now - last < 29) return; // about 30 a second
      const dt = Math.min(0.1, (now - (last || now)) / 1000);
      last = now;
      if (still.matches && !dirty) return; // reduced motion: a still picture, drawn again when a knob moves
      dirty = false;
      const t = still.matches ? 2 : ((now - t0) / 1000) % 3600;
      const [amp, en] = levels(t, dt);
      const dc = demo.card, [damp, den] = dc ? demo.levels(dt) : [0, 0];
      for (const c of on) draw(c, t, c === dc ? damp : amp, c === dc ? den : en);
    }

    function draw(c, t, amp, en) {
      if (!c.prog || !c.canvas.width) return;
      const w = c.canvas.width, ht = c.canvas.height;
      if (glc.width < w || glc.height < ht) { glc.width = Math.max(glc.width, w); glc.height = Math.max(glc.height, ht); }
      gl.viewport(0, 0, w, ht);
      gl.useProgram(c.prog);
      const L = c.loc;
      gl.uniform2f(L.resolution, w, ht);
      gl.uniform1f(L.amplitude, amp);
      gl.uniform1f(L.energy, en);
      gl.uniform1f(L.time, t);
      for (let i = 0; i < 16; i++) if (L.p[i]) gl.uniform1f(L.p[i], c.params[i]);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      if (!c.ctx) c.ctx = c.canvas.getContext('2d', { alpha: false });
      // the viewport is the drawing buffer's bottom-left corner: in the image, its bottom rows
      c.ctx.drawImage(glc, 0, glc.height - ht, w, ht, 0, 0, w, ht);
      c.drawn = (c.drawn || 0) + 1;
    }

    return { add, wake, touch: () => { dirty = true; }, get ok() { return !broken; }, get live() { return on.size; } };
  })();
  S4.plugins.screens = screens;
  S4.plugins.cards = cards;
})(window.S4);
