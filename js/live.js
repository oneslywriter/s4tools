'use strict';
// Live: three panes side by side. The tracks: a lane each, a tile per device with a skyline of its values. The
// device: the knobs of the picked tile. The macros. Each pane folds away to a strip, and the grips between open
// panes share the width. The scene sits in the page header, the master in the tracks' head. Everything goes through
// S4.ctl, so Learn and MIDI follow along.
(function (S4) {
  const h = S4.h;
  const st = S4.state;
  let lvEl, topEl, masterEl, lanesEl, inspEl, macEl, sceneNo;
  const paneEls = [], gripEls = [], foldBtns = [];
  const bars = new Map();       // control id -> its skyline bar
  const SHORT = { WAVE: 'WAVE', RANDOM: 'RND', ADSR: 'ADSR', FOLLOW: 'FLW', USER: 'USER' };
  // USER devices and modulators (user.js): the plugin Live takes to be in a slot ('' for one s4tools doesn't know)
  const U = S4.user;
  const plugName = (t, key) => U.name(S4.ctl.plugin(t, key));

  S4.live = {
    // el: the view; top: the header's slot for the scene
    mount(el, top) {
      topEl = top;
      el.append(lvEl = h('div', { class: 'lv' },
        pane(0, h('div', { class: 'pane-head' }, h('span', { class: 'lbl' }, 'Tracks'), h('span', { class: 'sp' }), masterEl = h('div', { class: 'lv-master', title: 'The master: MAIN and COMPRESS' }), fold(0)),
          lanesEl = h('div', { class: 'lv-lanes' })),
        grip(0),
        pane(1, inspEl = h('div', { class: 'lv-insp' })),
        grip(1),
        pane(2, macEl = h('div', { class: 'lv-mac' })),
        h('div', { class: 'lv-bottom' }, S4.rec.bar())));
      panes.apply();
      renderTop();
      renderMacros();
      renderAll();
      S4.on('sel', () => { panes.show(1); renderAll(); });
      S4.on('device', renderAll);
      S4.on('bypass', renderAll);
      S4.on('mutes', () => lanesEl.querySelectorAll('.lane').forEach((l, t) => l.classList.toggle('muted', S4.ctl.effectiveMuted(t))));
      S4.on('scene', showScene);
      S4.on('val', id => { const b = bars.get(id); if (b) b.style.height = barH(id); });
      // the plugin pack's names and knobs, for USER devices
      S4.on('pack', renderAll);
      S4.pack.load().catch(e => console.warn('plugin pack:', e.message));
    },
  };

  const barH = id => 6 + (S4.ctl.get(id) / 127) * 94 + '%';

  // ---------- the panes: tracks, device, macros ----------
  // Each open pane takes a share of the width by its weight (in fr) and never less than its minimum; a folded one
  // is a strip that opens it again. One pane always stays open.
  const NAMES = ['Tracks', 'Device', 'Macros'];
  const MIN = [300, 260, 220], W0 = [8, 3, 3], STRIP = '30px', GAP = '8px'; // W0: the tracks keep a full row of tiles on a laptop
  const saved = S4.store.get('livePanes', null) || {};
  const okW = w => Array.isArray(w) && w.length === 3 && w.every(x => Number.isFinite(x) && x > 0);
  const okOpen = o => Array.isArray(o) && o.length === 3 && o.some(Boolean);
  const panes = {
    w: okW(saved.w) ? saved.w.slice() : W0.slice(),
    open: okOpen(saved.open) ? saved.open.map(Boolean) : [true, true, innerWidth >= 1600], // the macros start folded on a small screen
    apply() {
      lvEl.style.gridTemplateColumns = this.w.map((w, i) => (this.open[i] ? `minmax(${MIN[i]}px, ${w.toFixed(4)}fr)` : STRIP)).join(` ${GAP} `);
      paneEls.forEach((p, i) => p.classList.toggle('folded', !this.open[i]));
      gripEls.forEach((g, k) => g.classList.toggle('off', !(this.open[k] && this.open[k + 1])));
      const last = this.open.filter(Boolean).length === 1;
      foldBtns.forEach((b, i) => { b.disabled = last && this.open[i]; });
    },
    save() { S4.store.set('livePanes', { w: this.w, open: this.open }); },
    fold(i) {
      if (!this.open[i] || this.open.filter(Boolean).length === 1) return;
      this.open[i] = false;
      this.apply();
      this.save();
    },
    show(i) {
      if (this.open[i]) return;
      this.open[i] = true;
      this.apply();
      this.save();
    },
    // the panes' widths now, with a running transition ended first
    widths() {
      lvEl.style.transition = 'none';
      const now = paneEls.map(p => p.getBoundingClientRect().width);
      lvEl.style.transition = '';
      return now;
    },
    // pane k gets width a and pane k + 1 the rest of the pair's width (within both minimums), the third keeps its
    // own. The open panes' weights become their widths (scaled to keep their sum), so a pane held at its minimum
    // doesn't make the others jump.
    split(k, now, a) {
      const ab = now[k] + now[k + 1];
      if (ab < MIN[k] + MIN[k + 1]) return;
      const open = [0, 1, 2].filter(i => this.open[i]);
      const f = open.reduce((s, i) => s + this.w[i], 0) / open.reduce((s, i) => s + now[i], 0);
      open.forEach(i => { this.w[i] = now[i] * f; });
      const na = S4.clamp(a, MIN[k], ab - MIN[k + 1]);
      this.w[k] = na * f;
      this.w[k + 1] = (ab - na) * f;
      this.apply();
    },
    // grip k moves px of width from pane k + 1 to pane k (negative: the other way)
    shift(k, px, from) {
      const now = from || this.widths();
      this.split(k, now, now[k] + px);
    },
    // double-clicking a grip gives its two panes their first shares again
    even(k) {
      const now = this.widths();
      this.split(k, now, ((now[k] + now[k + 1]) * W0[k]) / (W0[k] + W0[k + 1]));
      this.save();
    },
  };

  // a pane: its content, and the strip it folds to
  function pane(i, ...kids) {
    const strip = h('button', { class: 'pane-strip', title: `Show the ${NAMES[i].toLowerCase()}`, onclick: () => panes.show(i) },
      S4.icon('plus'), h('span', { class: 'pane-strip-lbl' }, NAMES[i]));
    return (paneEls[i] = h('section', { class: 'lv-pane', 'data-pane': NAMES[i].toLowerCase() }, strip, ...kids));
  }
  function fold(i) {
    const b = h('button', { class: 'ib pane-fold', title: `Fold the ${NAMES[i].toLowerCase()} away`, onclick: () => panes.fold(i) }, S4.icon('fold'));
    b.disabled = panes.open[i] && panes.open.filter(Boolean).length === 1; // one pane stays open
    foldBtns[i] = b;
    return b;
  }
  function grip(k) {
    const g = h('div', { class: 'lv-grip', tabindex: 0, role: 'separator', 'aria-orientation': 'vertical', title: 'Drag to share the width between these two panes. Double-click to even them out again.' });
    g.addEventListener('pointerdown', e => {
      if (e.button !== 0 || !(panes.open[k] && panes.open[k + 1])) return;
      e.preventDefault();
      g.setPointerCapture(e.pointerId);
      lvEl.classList.add('dragging');
      const x0 = e.clientX, from = panes.widths();
      const move = ev => panes.shift(k, ev.clientX - x0, from);
      const up = () => {
        g.removeEventListener('pointermove', move);
        lvEl.classList.remove('dragging');
        panes.save();
      };
      g.addEventListener('pointermove', move);
      g.addEventListener('pointerup', up, { once: true });
      g.addEventListener('pointercancel', up, { once: true });
    });
    g.addEventListener('dblclick', () => { if (panes.open[k] && panes.open[k + 1]) panes.even(k); });
    g.addEventListener('keydown', e => {
      const d = { ArrowLeft: -24, ArrowRight: 24 }[e.key];
      if (!d || !(panes.open[k] && panes.open[k + 1])) return;
      e.preventDefault();
      panes.shift(k, d);
      panes.save();
    });
    return (gripEls[k] = g);
  }
  const renderAll = () => { renderLanes(); renderInsp(); };

  // ---------- the scene (in the header) and the master (in the tracks' head) ----------
  function renderTop() {
    const nav = (id, icon, title) => {
      const b = h('button', { class: 'ib', 'data-target': id, title }, S4.icon(icon));
      b.addEventListener('click', () => S4.ctl.press(id, true));
      return b;
    };
    const pick = h('button', { class: 'scn-btn', title: 'Pick one of the 128 scenes' }, h('span', { class: 'lbl' }, 'Scene'), sceneNo = h('span', { class: 'scn-no' }), S4.icon('chev'));
    pick.addEventListener('click', () => scenePads(pick));
    topEl.append(h('div', { class: 'scn-box' }, nav('scene.prev', 'prev', 'Previous scene'), pick, nav('scene.next', 'next', 'Next scene')));
    masterEl.append(S4.knob(S4.ctlModel('master.main'), { size: 'inline' }), S4.knob(S4.ctlModel('master.comp'), { size: 'inline' }));
    showScene();
  }
  function showScene() { sceneNo.textContent = S4.pad3(st.scene); }

  function scenePads(anchor) {
    const grid = h('div', { class: 'padgrid' });
    for (let n = 1; n <= 128; n++) {
      const p = h('button', { class: 'pad', 'data-target': 'scene.' + n, title: `Scene ${n}: program change ${n - 1}` }, n);
      p._update = () => p.classList.toggle('cur', st.scene === n);
      p.addEventListener('click', () => S4.ctl.press('scene.' + n, true));
      p._update();
      grid.append(p);
    }
    S4.popover(anchor, h('div', { class: 'scn-pop' }, grid));
    S4.listen.refreshDecor();
  }

  // ---------- lanes ----------
  function renderLanes() {
    lanesEl.innerHTML = '';
    bars.clear();
    st.tracks.forEach((tr, t) => lanesEl.append(lane(t)));
    S4.listen.refreshDecor();
  }

  function lane(t) {
    const n = t + 1;
    const sel = st.sel.track === t;
    return h('div', { class: `lane tc${t}` + (sel ? ' sel' : '') + (S4.ctl.effectiveMuted(t) ? ' muted' : '') },
      h('div', { class: 'lane-head' },
        // the track's key: its shape with the number in it, filled while the track is picked
        h('button', { class: 'lane-name', title: `Track ${n} (key ${n})`, 'aria-label': `Track ${n}`, onclick: () => S4.ctl.select(t) }, h('span', { class: 'lane-no' }, n)),
        h('div', { class: 'lane-btns' },
          S4.tbutton(`btn.mute.${t}`, 'M', { cls: 'sq', title: `Mute track ${n}` }),
          S4.tbutton(`btn.solo.${t}`, 'S', { cls: 'sq', title: `Solo track ${n}` })),
        h('div', { class: 'lane-btns' },
          S4.tbutton(`btn.tplay.${t}`, S4.icon('play'), { cls: 'sq', title: `Start or stop track ${n} by itself` }),
          S4.tbutton(`btn.trec.${t}`, h('i', { class: 'dot' }), { cls: 'sq trec', title: `Record into track ${n}. The S-4 records only while it plays.` }),
          S4.tbutton(`btn.mon.${t}`, S4.icon('mon'), { cls: 'sq', title: `Monitor: track ${n} lets its input through` }))),
      h('div', { class: 'tiles' }, S4.SLOTS.map(s => tile(t, s)), modTile(t)),
      h('div', { class: 'lane-mix' }, ['lvl', 'pan', 'fltr'].map(k => S4.knob(S4.ctlModel(`mix.${k}.${t}`), { size: 'sm' }))));
  }

  function skyline(ids) {
    const sky = h('div', { class: 'sky' });
    ids.forEach(id => { const b = h('i'); b.style.height = barH(id); bars.set(id, b); sky.append(b); });
    return sky;
  }

  function tile(t, slot) {
    const dev = st.tracks[t].devices[slot.id], ids = S4.ctl.paramIds(t, slot.id);
    const off = S4.ctl.isBypassed(t, slot.id);
    const sel = st.sel.mod < 0 && st.sel.track === t && st.sel.slot === slot.id;
    // top down: the slot, its device, and the S-4's icon for it (a material's own, else the slot's)
    const ico = ['DISC', 'TAPE', 'POLY'].includes(dev) ? 's4' + dev : 's4' + slot.id;
    const name = dev === 'USER' ? plugName(t, slot.id) : dev;
    return h('button', { class: 'tile' + (sel ? ' sel' : '') + (off || !dev ? ' off' : ''), title: dev === 'USER' ? `USER: ${name}` : null, onclick: () => S4.ctl.select(t, slot.id) },
      h('span', { class: 'tile-slot' }, slot.label),
      h('span', { class: 'tile-dev' }, name || 'Empty', off ? h('span', { class: 'tag-off' }, 'OFF') : null),
      S4.icon(ico, 'tile-ico'),
      ids.length ? skyline(ids) : h('span', { class: 'sky-note' }, dev === 'BYPASS' ? 'live input' : 'not set'));
  }

  // the modulators' tile: one bar per modulator, its AMOUNT (or its second knob)
  function modTile(t) {
    const tr = st.tracks[t];
    const sel = st.sel.mod >= 0 && st.sel.track === t;
    const ids = [0, 1, 2, 3].map(m => {
      if (tr.modTypes[m] === 'USER') {
        const c = U.liveKnobs(S4.ctl.plugin(t, 'modulator' + (m + 1)), 'mod').find(x => /^amount$/i.test(x.label));
        return `mod.${t}.${S4.modCC(m, c ? c.n - 1 : 0)}`;
      }
      const i = S4.MOD_TYPES[tr.modTypes[m]].indexOf('AMOUNT');
      return `mod.${t}.${S4.modCC(m, i < 0 ? 1 : i)}`;
    });
    return h('button', {
      class: 'tile' + (sel ? ' sel' : ''),
      title: tr.modTypes.map((k, m) => `MOD ${m + 1}: ${k === 'USER' ? 'USER · ' + plugName(t, 'modulator' + (m + 1)) : k}`).join('\n'),
      onclick: () => S4.ctl.select(t, null, st.sel.track === t && st.sel.mod >= 0 ? st.sel.mod : 0),
    }, h('span', { class: 'tile-slot' }, 'MODS'),
      h('span', { class: 'tile-dev tile-mods' }, tr.modTypes.map(k => h('span', null, SHORT[k] || k))), // 2 x 2: MOD 1 top left
      skyline(ids));
  }

  // ---------- inspector ----------
  function renderInsp() {
    inspEl.innerHTML = '';
    const { track: t, slot, mod } = st.sel;
    inspEl.className = 'lv-insp tc' + t;
    if (mod >= 0) modInsp(t, mod);
    else devInsp(t, slot);
    S4.listen.refreshDecor();
  }

  // a pane's head: what it shows, its tools, and the button that folds it away (pane i)
  const head = (i, over, name, ...tools) => h('div', { class: 'insp-head' },
    h('div', { class: 'insp-title' }, h('span', { class: 'lbl' }, over), name),
    h('span', { class: 'sp' }),
    h('div', { class: 'insp-tools' }, tools), fold(i));
  const resetBtn = (ids, what) => h('button', { class: 'ib', title: 'Back to the defaults', onclick: () => { S4.ctl.reset(ids); S4.toast(`${what}: defaults`); } }, S4.icon('reset'));
  const rollBtn = ids => h('button', { class: 'ib', title: 'Roll random values (levels stay where they are)', onclick: () => S4.ctl.randomize(ids) }, S4.icon('random'));
  const knobs = ids => h('div', { class: 'kgrid' }, ids.map(id => S4.knob(S4.ctlModel(id))));
  // what Live says about a plugin: one s4tools doesn't know shows plain CC values; buttons are on the S-4
  function userNotes(id, slot) {
    const p = U.plugin(id), acts = U.actions(id, slot);
    if (!p) return [h('p', { class: 'note insp-note' }, id ? `s4tools doesn't know ${id}: its knobs show plain CC values.` : 'A plugin s4tools doesn\'t know: its knobs show plain CC values.')];
    return [
      p.about ? h('p', { class: 'note insp-note' }, p.about) : null,
      acts.length ? h('p', { class: 'note insp-note' }, acts.map(a => `${a.label}: the ${['triangle', 'square'][a.index] || 'button ' + a.n} on the S-4.`).join(' ')) : null,
    ];
  }

  function devInsp(t, slot) {
    const dev = st.tracks[t].devices[slot], s = S4.SLOTS.find(x => x.id === slot);
    const ids = S4.ctl.paramIds(t, slot), off = S4.ctl.isBypassed(t, slot);
    const uid = dev === 'USER' ? S4.ctl.plugin(t, slot) : null;
    const pick = h('button', { class: 'insp-dev', title: 'Set this to the device your S-4 has in the slot' }, dev === 'USER' ? plugName(t, slot) : dev || 'Empty', S4.icon('chev'));
    pick.addEventListener('click', () => S4.menu(pick, [
      { head: s.label },
      ...s.devices.map(d => ({ label: d, checked: d === dev, value: d })),
      ...U.items(slot, uid),
      { label: 'USER · another plugin', value: 'USER:', checked: dev === 'USER' && !uid, hint: 'its knobs as plain CC values' },
      { label: 'Empty', checked: !dev, value: null },
    ], v => (U.isItem(v) ? S4.ctl.setUser(t, slot, v.slice(5)) : S4.ctl.setDevice(t, slot, v))));
    const offBtn = S4.ctl.wetOf(t, slot).length ? h('button', {
      class: 'ib' + (off ? ' on' : ''),
      title: off ? 'Switch it back on: the wet / level returns' : 'Switch it off: its wet / level goes to zero until you switch it back',
      onclick: () => S4.ctl.toggleBypass(t, slot),
    }, S4.icon('bypass')) : null;
    let body;
    if (dev === 'USER') body = [...userNotes(uid, slot), knobs(ids)];
    else if (ids.length) body = knobs(ids);
    else if (dev === 'BYPASS') body = h('p', { class: 'note insp-note' }, 'BYPASS sends the track\'s input (or its USB audio) straight on to the effects. There is nothing to turn here.');
    else body = h('p', { class: 'note insp-note' }, `Nothing set for ${s.label}. Click the name above and choose the device your S-4 has here.`);
    inspEl.append(
      head(1, `Track ${t + 1} · ${s.label}` + (dev === 'USER' ? ' · USER' : ''), pick, offBtn, ids.length ? resetBtn(ids, dev === 'USER' ? plugName(t, slot) : dev) : null, ids.length ? rollBtn(ids) : null),
      h('div', { class: 'insp-body' + (off ? ' off' : '') },
        off ? h('p', { class: 'note insp-note' }, 'Switched off. Its wet / level is at zero.') : null,
        body));
  }

  function modInsp(t, m) {
    const tr = st.tracks[t], user = tr.modTypes[m] === 'USER', key = 'modulator' + (m + 1), uid = user ? S4.ctl.plugin(t, key) : null;
    // a USER modulator: its plugin's knobs (knob k on the slot's CC k)
    const ids = user ? U.liveKnobs(uid, 'mod').map(c => `mod.${t}.${S4.modCC(m, c.n - 1)}`) : S4.ctl.modIds(t, m);
    const type = h('button', { class: 'insp-dev', title: 'Set this to the type your S-4 uses here' }, user ? plugName(t, key) : tr.modTypes[m], S4.icon('chev'));
    type.addEventListener('click', () => S4.menu(type, [
      ...Object.keys(S4.MOD_TYPES).map(k => ({ label: k, checked: k === tr.modTypes[m], value: k })),
      ...U.items('mod', uid),
      { label: 'USER · another plugin', value: 'USER:', checked: user && !uid, hint: 'its knobs as plain CC values' },
    ], v => {
      if (U.isItem(v)) return S4.ctl.setModUser(t, m, v.slice(5));
      tr.modTypes[m] = v;
      S4.saveState();
      renderAll();
    }));
    inspEl.append(
      head(1, `Track ${t + 1} · Modulator` + (user ? ' · USER' : ''), type, resetBtn(ids, 'MOD ' + (m + 1)), rollBtn(ids)),
      h('div', { class: 'insp-tabs' }, S4.seg([0, 1, 2, 3].map(i => ({ label: 'MOD ' + (i + 1), value: i })), m, v => S4.ctl.select(t, null, v), 'mini wide')),
      h('div', { class: 'insp-body' }, user ? userNotes(uid, 'mod') : null, knobs(ids)));
  }

  // the macros' pane: drawn once, its knobs follow their values like any other
  function renderMacros() {
    macEl.append(
      head(2, 'Perform', h('span', { class: 'insp-dev' }, 'Macros')),
      h('div', { class: 'insp-body' },
        knobs([1, 2, 3, 4, 5, 6, 7, 8].map(n => 'macro.' + n)),
        h('div', { class: 'insp-sub' }, 'Held while pressed'),
        h('div', { class: 'macro-btns' }, [9, 10, 11, 12].map(n => S4.tbutton('btn.macro.' + n, 'M' + n, { cls: 'sm' })))));
    S4.listen.refreshDecor();
  }
})(window.S4);
