'use strict';
// USER devices: a plugin (a Pd patch in /data/PLUGINS) in any device slot or modulator slot, once the S-4's
// experimental mode is on (device/user-plugins/README.md). In a project the slot's `selected` is its USER entry and
// its `user` block holds the plugin's folder and each knob's value in the knob's own units (a stepped choice: its
// position). The S-4 starts a knob with no stored value at its minimum, so s4tools stores every knob. The pack's
// manifest (S4.pack) names a plugin's knobs, their ranges and units, and so does S4.ownir for the reverbs of your own
// that s4tools knows; a plugin neither knows keeps its block as it is.
(function (S4) {
  const U = S4.user = {};
  // a slot's `selected` for USER (mod: a modulator slot)
  U.SEL = { material: 3, granular: 1, filter: 2, color: 1, space: 1, mod: 5 };
  // Knob n of a USER device is CC (the slot's first CC + n - 1) on the track's channel, as for the slot's own device
  // (measured for MATERIAL, COLOR and SPACE). A USER modulator's knob k in modulator slot m (0-3) is S4.modCC(m, k - 1).
  U.CC0 = { material: 46, granular: 62, filter: 78, color: 94, space: 110 };
  U.SLOTS = Object.keys(U.CC0);
  const isMod = slot => slot === 'mod' || /^modulator/.test(slot);
  U.nKnobs = slot => (isMod(slot) ? 8 : 16);
  U.nActions = slot => (isMod(slot) ? 3 : 8);
  // the knobs s4tools sends: CC 120-127 are MIDI's channel-mode messages (All Sound Off, Reset All Controllers,
  // Local Control, All Notes Off...), so SPACE keeps knobs 1-10 (CC 110-119). What the S-4 does with CC 120-125 is
  // not measured.
  U.nLive = slot => (isMod(slot) ? 8 : Math.min(16, 120 - U.CC0[slot]));
  const r6 = x => Math.round(x * 1e6) / 1e6;

  // the plugin a block names: its pack id, or the folder name of one the pack doesn't have ('' for none)
  U.idOf = block => {
    const path = block && block.plugin_path;
    if (!path) return '';
    return S4.pack.idFromPath(path) || (String(path).match(/([^/]+?)(?:\.torsoplugin)?\/?$/i) || [])[1] || '';
  };
  U.plugin = id => (id && (S4.pack.get(id) || (S4.ownir && S4.ownir.plugin(id)))) || null;
  // the effect slots a reverb of your own can go in
  const OWN_SLOTS = ['granular', 'filter', 'color', 'space'];
  U.name = id => (U.plugin(id) ? U.plugin(id).name : id || 'USER');
  // the pack's plugins for a slot as menu items (value 'USER:<id>'), then the reverbs of your own s4tools knows in an
  // effect slot; cur: the plugin there now, listed even when s4tools doesn't know it
  U.items = (slot, cur) => {
    const list = S4.pack.forSlot(isMod(slot) ? 'mod' : slot).map(p => ({ label: 'USER · ' + p.name, value: 'USER:' + p.id, checked: cur === p.id }));
    if (S4.ownir && OWN_SLOTS.includes(slot)) {
      for (const p of S4.ownir.list()) list.push({ label: 'USER · ' + p.name, value: 'USER:' + p.id, checked: cur === p.id, hint: 'your own reverb' });
    }
    if (cur && !U.plugin(cur)) list.push({ label: 'USER · ' + cur, value: 'USER:' + cur, checked: true, hint: 'not in the pack' });
    return list;
  };
  U.isItem = v => typeof v === 'string' && v.startsWith('USER:');

  // A plugin's knobs, knob 1 first: { n, label, min, max, default, unit, step, states } (the pack's control with n,
  // its knob number). [] for a plugin the pack doesn't know. U.allKnobs: every one, for Build's editor (the project
  // stores them all). U.knobs: the ones on a CC s4tools sends (U.nLive of them), for the preview, Live and the rest.
  U.allKnobs = (id, slot) => {
    const p = U.plugin(id);
    if (!p) return [];
    return p.params.filter(c => c.index < U.nKnobs(slot)).map(c => Object.assign({ n: c.index + 1 }, c)).sort((a, b) => a.n - b.n);
  };
  U.knobs = (id, slot) => U.allKnobs(id, slot).filter(c => c.n <= U.nLive(slot));
  U.actions = (id, slot) => {
    const p = U.plugin(id);
    if (!p) return [];
    return (p.actions || []).filter(a => a.index < U.nActions(slot)).map(a => Object.assign({ n: a.index + 1 }, a)).sort((a, b) => a.n - b.n);
  };
  // Live's knobs for a slot: the plugin's, or for one s4tools doesn't know, U.nLive of them as plain CC values
  U.liveKnobs = (id, slot) => (U.allKnobs(id, slot).length ? U.knobs(id, slot)
    : Array.from({ length: U.nLive(slot) }, (_, i) => ({ n: i + 1, label: 'KNOB ' + (i + 1), generic: true })));

  // ---- a knob's values ----
  U.range = c => S4.pack.range(c);
  U.def = c => S4.pack.defaultOf(c);
  // the step the keys move it by: its own, else about a hundredth of its range
  U.step = c => {
    if (c.states) return 1;
    if (c.step) return c.step;
    const [a, b] = U.range(c), x = (b - a) / 100 || 0.01, p = Math.pow(10, Math.floor(Math.log10(x))), m = x / p;
    return (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * p;
  };
  const decimals = x => { const s = String(+x.toPrecision(6)); return s.includes('.') ? s.split('.')[1].length : 0; };
  // a value as it is stored: in range, on its steps (a stepped choice: a whole position)
  U.snap = (c, v) => {
    const [a, b] = U.range(c);
    v = S4.clamp(Number(v), Math.min(a, b), Math.max(a, b));
    if (c.states) return Math.floor(v + 0.001); // as the S-4's screen shows a value between states: rounded down
    if (c.step) return r6(a + Math.round((v - a) / c.step) * c.step);
    return r6(v);
  };
  U.fmt = (c, v) => {
    if (v == null || !Number.isFinite(v)) return '—';
    if (c.states) return c.states[Math.round(S4.clamp(v, 0, c.states.length - 1))];
    const s = v.toFixed(Math.min(4, Math.max(decimals(U.step(c)), Number.isInteger(v) ? 0 : 1))).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
    const signed = U.range(c)[0] < 0 && v > 0 && Number(s) !== 0 ? '+' + s : s.replace(/^-(0(\.0*)?)$/, '$1');
    const u = c.unit || '';
    return !u ? signed : /^[a-z]/i.test(u) && u !== 'x' ? `${signed} ${u}` : signed + u;
  };
  // typed: a state's name, or a number (a unit after it is ignored); null if it isn't one
  U.parse = (c, text) => {
    const t = String(text).trim();
    if (c.states) {
      const i = c.states.findIndex(s => s.toLowerCase() === t.toLowerCase());
      if (i >= 0) return i;
    }
    const m = t.match(/^[+-]?\d*\.?\d+/);
    return m ? U.snap(c, parseFloat(m[0])) : null;
  };

  // MIDI. How the S-4 maps CC 0-127 onto a plugin knob (measured with S4T PROBE, 2026-12-07): linear over min..max,
  // x = CC / 127, with no rounding to the knob's step; a stepped choice too, so CC 64 on a choice of three gives
  // 1.008 and the plugin rounds it (the pack's all do: make_plugins.py, FX._snap), down, as the S-4's screen shows a
  // choice between states (2026-12-20); a knob declared with `curve` k
  // takes (e^(k·x) - 1) / (e^k - 1) of its range instead.
  const shape = (c, x) => (c.curve ? Math.expm1(c.curve * x) / Math.expm1(c.curve) : x);
  const unshape = (c, y) => (c.curve ? Math.log1p(y * Math.expm1(c.curve)) / c.curve : y);
  const toX = (c, v) => {
    const [a, b] = U.range(c);
    return b === a ? 0 : unshape(c, S4.clamp((v - a) / (b - a), 0, 1));
  };
  // A choice (`states`) goes up to the next CC, so every state lands on or just over its value and the screen (which
  // rounds a value between states down, 2026-12-20) and the pack's plugins (FX._snap) both read it as that state:
  // state 2 of 12 as CC 24 (2.08), not CC 23 (1.99, shown as 1).
  U.toCC = (c, v) => { const x = toX(c, v) * 127; return c.states ? Math.min(127, Math.ceil(x - 1e-9)) : Math.round(x); };
  U.fromCC = (c, cc) => {
    const [a, b] = U.range(c);
    return U.snap(c, a + (b - a) * shape(c, S4.clamp(cc, 0, 127) / 127));
  };
  // the knob as an S4.params spec (Live's units, state.js): its curve turns a CC into the value
  U.spec = c => ({
    key: 'param' + c.n, label: c.label, unit: '', def: U.def(c), int: !!(c.states || c.step),
    curve: { to: cc => U.fromCC(c, cc), from: v => (c.states ? U.toCC(c, v) : toX(c, v) * 127) },
    fmt: v => U.fmt(c, v), parse: t => U.parse(c, t),
  });
  // the knob as a model for S4.knob (Build): get / set the value in its own units
  U.model = (c, get, set, o = {}) => {
    const [a, b] = U.range(c);
    return Object.assign({
      label: c.label, min: a, max: b, step: U.step(c), def: U.def(c), get, set, ticks: !!c.states,
      quant: v => U.snap(c, v), fmt: v => U.fmt(c, v), parse: t => U.parse(c, t),
      ccLabel: c.states ? `${c.label}: ${c.states.join(', ')}` : `${c.label}: ${U.fmt(c, a)} to ${U.fmt(c, b)}`, // its tooltip
    }, o);
  };

  // ---- the `user` block ----
  // a fresh block for a plugin: every knob and button at the plugin's default
  U.block = id => (U.plugin(id) ? S4.pack.userBlock(id, null, U.plugin(id)) : { plugin_path: S4.pack.path(id), array_data: [] });
  U.value = (block, c) => {
    const x = block && block['param' + c.n];
    return x && typeof x.value === 'number' ? x.value : U.def(c);
  };
  U.setValue = (block, c, v) => {
    const k = 'param' + c.n, old = block[k];
    block[k] = { value: U.snap(c, v), mode: (old && old.mode) || '' };
  };
  U.actionValue = (block, a) => {
    const x = block && block['action' + a.n];
    return x && typeof x.value === 'number' ? x.value : U.def(a);
  };
  U.setAction = (block, a, v) => { block['action' + a.n] = { value: v }; };
  // knobs a block stores, for a plugin the pack doesn't know: [{ n, value }]
  U.stored = (block, slot) => {
    const out = [];
    for (let n = 1; n <= U.nKnobs(slot); n++) {
      const x = block && block['param' + n];
      if (x && x.value != null) out.push({ n, value: x.value });
    }
    return out;
  };

  // ---- Build's editor for a USER device or modulator ----
  // o: { slot, peek() -> the block (read fresh: editing may copy it), edit() -> the block to change, changed() }.
  // The plugin's knobs as S4.knob models ([] for a plugin the pack doesn't know):
  U.models = o => U.allKnobs(U.idOf(o.peek()), o.slot).map(c => U.model(c, () => U.value(o.peek(), c), v => { U.setValue(o.edit(), c, v); o.changed(); }));
  // The plugin's knobs and buttons (actions), editable; for a plugin the pack doesn't know, the values its block
  // stores, which go back unchanged. o.models: the knobs' models, if made already. Returns the elements to show.
  U.editor = function (o) {
    const h = S4.h, block = o.peek() || {}, id = U.idOf(block), acts = U.actions(id, o.slot);
    if (!id) return [h('p', { class: 'note' }, 'No plugin here yet: pick one above.')];
    if (!U.plugin(id)) {
      const st = U.stored(block, o.slot);
      return [
        h('p', { class: 'note' }, `s4tools doesn't know ${id}, so its settings go back to the S-4 as they are.`),
        st.length ? h('div', { class: 'kgrid' }, st.map(x => S4.knob({ label: 'PARAM ' + x.n, min: Math.min(0, x.value), max: Math.max(1, x.value), def: x.value, get: () => x.value, set: () => {}, disabled: true, fmt: v => String(+v.toFixed(4)) })))
          : h('p', { class: 'note' }, 'Its block stores no knob values.'),
      ];
    }
    const out = [h('div', { class: 'kgrid' }, (o.models || U.models(o)).map(md => S4.knob(md)))];
    if (acts.length) {
      out.push(h('div', { class: 'user-acts' }, acts.map(a => h('div', { class: 'user-act', title: `${a.label}: the ${['triangle', 'square'][a.index] || 'button ' + a.n} on the S-4's device page` },
        h('span', { class: 'lbl' }, a.label),
        a.states ? S4.seg(a.states.map((s, i) => ({ label: s, value: i })), U.actionValue(block, a), v => { U.setAction(o.edit(), a, v); o.changed(); }, 'mini')
          : h('span', { class: 'lbl dimmer' }, String(U.actionValue(block, a)))))));
    }
    return out;
  };

  // The plugins a project uses, in its tracks' devices and modulators and in its Perform and mix modulators:
  // { pack: [ids the pack has], other: [folder names it doesn't] }.
  U.used = proj => {
    const ids = new Set(), add = b => { const id = U.idOf(b); if (id) ids.add(id); };
    const mod = b => { if (b && b.selected === U.SEL.mod) add(b.user); };
    for (const sc of proj.scenes) {
      if (!sc) continue;
      for (const tr of sc.tracks) {
        S4.s4p.users(tr).forEach(([, b]) => add(b));
        for (let n = 1; n <= 4; n++) mod(S4.s4p.peek(tr, 'modulator' + n));
      }
    }
    const g = S4.s4p.peekGlobal(proj);
    for (let n = 1; n <= 4; n++) { mod(g['modulator' + n]); mod((g.mixer || {})['modulator' + n]); }
    // pack: the pack's (an export can install them); own: reverbs of your own s4tools knows (they must be on the S-4
    // already); other: plugins it doesn't know
    const all = [...ids];
    return { pack: all.filter(id => S4.pack.get(id)), own: all.filter(id => !S4.pack.get(id) && U.plugin(id)), other: all.filter(id => !U.plugin(id)) };
  };
})(window.S4);
