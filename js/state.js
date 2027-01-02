'use strict';
// Live state and the control API (S4.ctl).
// Every controllable thing has a string id; knobs, buttons, learned controls
// and MIDI all go through S4.ctl.get / set / press.
//
//   p.<t>.<slot>.<cc>    device parameter on track t (0-3), channel t+1 (a USER device's knob n: the slot's first CC + n - 1)
//   mod.<t>.<cc>         modulator parameter (CC 14-45), channel t+1
//   mix.<lvl|pan|fltr>.<t>, master.<main|comp>   channel 16
//   macro.<1-8>          PERFORM macro, channel 15
//   btn.<play|rec>, btn.<mute|solo|tplay|trec|mon>.<t>, btn.macro.<9-12>
//   scene.<1-128>, scene.<next|prev>
(function (S4) {
  const TRACKS = [0, 1, 2, 3];

  function fresh() {
    return {
      v: 1,
      tracks: TRACKS.map(() => ({
        devices: { material: 'DISC', granular: 'MOSAIC', filter: 'RING', color: 'DEFORM', space: 'VAST' },
        // the S-4's default modulator per slot (manual)
        vals: {}, mods: {}, modTypes: ['RANDOM', 'RANDOM', 'WAVE', 'WAVE'], bypass: {},
        plugins: {}, // a USER device's or modulator's plugin, by slot (see ctl.setUser)
        lvl: 96, pan: 64, fltr: 64, // LVL 96 = 0 dB
        mute: false, solo: false, s4muted: false, tplay: true, trec: false, mon: false,
      })),
      master: { main: 100, comp: 0 },
      macros: [64, 64, 64, 64, 64, 64, 64, 64], // 64 = 0, a fresh project's macros
      scene: 1,
      playing: false,
      rec: false,
      sel: { track: 0, slot: 'material', mod: -1 },
    };
  }

  const saved = S4.store.get('ctl', null);
  const st = S4.state = saved && saved.v === 1 ? saved : fresh();
  st.playing = false;
  st.rec = false;
  const save = S4.debounce(() => S4.store.set('ctl', st), 300);
  S4.saveState = save;

  const nameOf = { lvl: 'LVL', pan: 'PAN', fltr: 'FLTR' };
  const BTN_TOGGLES = { mute: 'mute', solo: 'solo', tplay: 'tplay', trec: 'trec', mon: 'mon' };
  const BTN_LABEL = { mute: 'MUTE', solo: 'SOLO', tplay: 'PLAY / STOP', trec: 'RECORD', mon: 'MONITOR' };

  const ctl = S4.ctl = {};

  // USER devices (user.js): the plugin Live takes to be in a slot, tr.plugins[slot or 'modulator1'-'modulator4'] = its
  // id ('' for one s4tools doesn't know: plain CC knobs). Its knobs sit on the slot's own CCs.
  const plugOf = (tr, key) => (tr.plugins && tr.plugins[key]) || '';
  ctl.plugin = (t, key) => plugOf(st.tracks[t], key);
  function userKnob(tr, slot, cc) {
    const n = cc - S4.user.CC0[slot] + 1;
    return n >= 1 && n <= 16 ? S4.user.liveKnobs(plugOf(tr, slot), slot).find(c => c.n === n) || null : null;
  }
  const userModKnob = (tr, m, cc) => S4.user.liveKnobs(plugOf(tr, 'modulator' + (m + 1)), 'mod').find(c => c.n === (cc - 14) % 8 + 1) || null;
  // a knob as S4.DEVICES lists them; a generic one starts at 0, as the S-4 starts a knob it has no value for
  const userParam = (c, cc) => ({ name: c.label, cc, bi: false, def: c.generic ? 0 : S4.user.toCC(c, S4.user.def(c)), level: /^level$/i.test(c.label), user: c });
  // the parameter on a CC of a track's slot, whatever device it has (null: none there)
  ctl.slotParam = function (t, slot, cc) {
    const tr = st.tracks[t], dev = tr.devices[slot];
    if (dev !== 'USER') return S4.param(dev, cc);
    const c = userKnob(tr, slot, cc);
    return c ? userParam(c, cc) : null;
  };

  ctl.info = function (id) {
    const a = id.split('.');
    switch (a[0]) {
      case 'p': {
        const t = +a[1], slot = a[2], cc = +a[3];
        const p = ctl.slotParam(t, slot, cc) || { name: 'CC ' + cc, cc, bi: false, def: 0 };
        return { kind: 'cont', ch: t + 1, cc, bi: p.bi, def: p.def, fmt: p.fmt, short: p.name, label: `T${t + 1} · ${S4.SLOT_LABEL[slot]} CC ${cc}`, p };
      }
      case 'mod': {
        const t = +a[1], cc = +a[2], m = Math.floor((cc - 14) / 8), i = (cc - 14) % 8;
        const type = st.tracks[t].modTypes[m];
        if (type === 'USER') {
          const c = userModKnob(st.tracks[t], m, cc), p = c ? userParam(c, cc) : { name: 'KNOB ' + (i + 1), def: 0 };
          return { kind: 'cont', ch: t + 1, cc, bi: false, def: p.def, short: p.name, label: `T${t + 1} · MOD ${m + 1} ${p.name}`, p };
        }
        const name = S4.MOD_TYPES[type][i];
        const bi = S4.MOD_BI.has(name), sp = S4.params.MOD[type] && S4.params.MOD[type].params.find(x => x.cc === i);
        // the S-4's default for this modulator type (s4params.js), as the nearest CC
        return { kind: 'cont', ch: t + 1, cc, bi, def: sp ? S4.params.cc(sp, sp.def) : bi ? 64 : 0, short: name, label: `T${t + 1} · MOD ${m + 1} ${name}` };
      }
      case 'mix': {
        const k = a[1], t = +a[2];
        return { kind: 'cont', ch: S4.CH_MIX, cc: S4.MIX_CC[k] + t, bi: k !== 'lvl', def: k === 'lvl' ? 96 : 64, short: nameOf[k], label: `T${t + 1} · MIX ${nameOf[k]}` };
      }
      case 'master': {
        const main = a[1] === 'main';
        return { kind: 'cont', ch: S4.CH_MIX, cc: main ? S4.MIX_CC.main : S4.MIX_CC.comp, bi: false, def: main ? 100 : 0, short: main ? 'MAIN' : 'COMPRESS', label: main ? 'MASTER MAIN' : 'MASTER COMPRESS' };
      }
      case 'macro': {
        const n = +a[1];
        return { kind: 'cont', ch: S4.CH_PERFORM, cc: S4.MACRO_CC + n - 1, bi: false, def: 64, short: 'M' + n, label: 'MACRO ' + n };
      }
      case 'btn': {
        const k = a[1];
        if (k === 'play') return { kind: 'btn', toggle: true, label: 'PLAY / STOP', ch: 16, note: S4.NOTE.START_STOP };
        if (k === 'rec') return { kind: 'btn', toggle: true, label: 'MAIN RECORD', ch: 16, note: S4.NOTE.MAIN_REC };
        if (k === 'macro') return { kind: 'btn', toggle: false, label: 'MACRO ' + a[2], ch: 15, note: S4.NOTE.MACRO9 + (+a[2] - 9) };
        const t = +a[2];
        return { kind: 'btn', toggle: true, label: `T${t + 1} · ${BTN_LABEL[k]}`, ch: 16 };
      }
      case 'scene': {
        if (a[1] === 'next' || a[1] === 'prev') return { kind: 'btn', toggle: false, label: a[1] === 'next' ? 'NEXT SCENE' : 'PREVIOUS SCENE' };
        return { kind: 'btn', toggle: false, label: 'SCENE ' + S4.pad3(+a[1]) };
      }
    }
    return { kind: 'cont', ch: 1, cc: 0, def: 0, short: '?', label: id };
  };

  ctl.get = function (id) {
    const a = id.split('.');
    switch (a[0]) {
      case 'p': {
        const tr = st.tracks[+a[1]], dev = tr.devices[a[2]], v = tr.vals[dev + '.' + a[3]];
        if (v != null) return v;
        const p = ctl.slotParam(+a[1], a[2], +a[3]);
        return p ? p.def : 0;
      }
      case 'mod': {
        const v = st.tracks[+a[1]].mods[a[2]];
        return v != null ? v : ctl.info(id).def;
      }
      case 'mix': return st.tracks[+a[2]][a[1]];
      case 'master': return st.master[a[1]];
      case 'macro': return st.macros[+a[1] - 1];
      case 'btn': {
        if (a[1] === 'play') return st.playing;
        if (a[1] === 'rec') return st.rec;
        if (a[1] === 'macro') return !!ctl._held[id];
        return !!st.tracks[+a[2]][BTN_TOGGLES[a[1]]];
      }
      case 'scene': return st.scene === +a[1];
    }
    return 0;
  };

  // ---------- the S-4's own units ----------
  // DISC START / LENGTH and TAPE LENGTH on a grid, in beats, as on the S-4's screen (from its program, OS 2.2.0):
  // bars:beats from 0:0, with sixteenths as a third number when there are any ('1:0', '0:2:3'). The S-4 rounds those, so
  // that steps of 1/32 and 1/64 look alike there; here they have their own ('0:0:1.5', '0:0:1.25'). Typed in: the
  // same, a number of bars, '3 beats', or a note length ('1/8').
  const GRIDS = ['free', '8/1', '4/1', '2/1', '1/1', '1/2', '1/4', '1/8', '1/16', '1/32', '1/64'];
  const gridBeats = i => 2 ** (6 - i);
  const fmtPos = v => {
    const n = Math.round(v * 400) / 100, six = +(n % 4).toFixed(2);
    return `${Math.floor(n / 16)}:${Math.floor((n % 16) / 4)}${six ? ':' + six : ''}`;
  };
  const parsePos = text => {
    const s = text.trim().toLowerCase().replace(',', '.');
    let m = /^(\d+):(\d+)(?::(\d+(?:\.\d+)?))?$/.exec(s);
    if (m) return m[1] * 4 + +m[2] + (m[3] || 0) / 4;
    m = /^(\d+)\/(\d*[1-9]\d*)$/.exec(s);
    if (m) return (m[1] / m[2]) * 4;
    m = /^(\d+(?:\.\d+)?)\s*(beats?|bars?)?$/.exec(s);
    return m ? m[1] * ((m[2] || '').startsWith('beat') ? 1 : 4) : null;
  };
  const gridSpec = (curve, def) => ({ curve, unit: 'beats', def, fmt: fmtPos, parse: parsePos });
  // The same from the S-4 itself (MIDI feedback, tr.region): its grid, and how far each goes there now
  function regionSpec(r, first) {
    const { lin } = S4.params.curves;
    if (!r.grid) return { curve: lin(0, r.hi || 1), unit: 's', def: first ? r.hi : 0 };
    const g = gridBeats(r.grid), lo = first ? g : 0, n = Math.max(0, Math.round((r.hi - lo) / g));
    const curve = {
      to: c => lo + Math.round((S4.clamp(c, 0, 127) / 127) * n) * g,
      from: v => (n ? (Math.round(S4.clamp((v - lo) / g, 0, n)) / n) * 127 : first ? 127 : 0),
    };
    return gridSpec(curve, lo + (first ? n * g : 0));
  }
  // A control's parameter as the S-4 stores it (s4params.js, measured), in the mode Live knows: the one the
  // followed Build project set (tr.modes, tr.mat from follow.js), else the S-4's default. Its curve turns a CC
  // into the value. null: no measured curve.
  const round = c => ({ to: x => Math.round(c.to(x)), from: c.from });
  function matSpec(tr, dev, cc) {
    const P = S4.params, { lin } = P.curves, x = tr.mat && tr.mat.dev === dev ? tr.mat : {};
    if (dev === 'DISC' && cc === P.DISC_OFFSET.cc) { // x.offset: a project's seconds (follow.js), shown until a CC goes out
      return x.offset ? { ...P.DISC_OFFSET, fmt: v => (v ? P.fmt(P.DISC_OFFSET, v) : P.fmt({ unit: 'ms' }, x.offset)) } : P.DISC_OFFSET;
    }
    const sp = (P.MAT[dev] || []).find(s => s.cc === cc);
    if (sp) return sp;
    if (cc === 53) return { curve: lin(0, 1), unit: '%', def: 0 }; // XFADE
    if (cc === (dev === 'DISC' ? 56 : 50)) return { curve: P.LEVEL, unit: 'dB', def: 0 };
    if (dev === 'POLY') {
      if (cc === 46) return { curve: x.speedMode === 'free' ? P.POLY_PITCH : round(P.POLY_PITCH), unit: 'st', def: 0 };
      return cc === 48 || cc === 49 ? { curve: lin(0, 1), unit: '%', def: cc === 49 ? 1 : 0 } : null;
    }
    if (cc === 46) { // SPEED (with DISC STRETCH: PITCH), in OCTAVES, a scale or FREE
      const m = x.speedMode || (dev === 'DISC' && x.tempoMode === 'stretch' ? 'chromatic' : dev === 'DISC' && x.tempoMode === 'free' ? 'free' : 'octaves');
      return m === 'free' ? { curve: P.SPEED, unit: 'st', def: 0 } : { curve: P.scaleCurve(m) || P.scaleCurve('octaves'), unit: 'st', int: true, def: 0 };
    }
    if (dev === 'DISC' && cc === 47) return { curve: !x.tempoMode || x.tempoMode === 'sync' ? round(P.TEMPO) : P.TEMPO, unit: 'BPM', def: 120 };
    if (dev === 'DISC' && (cc === 48 || cc === 49)) { // START / LENGTH: grid steps in the sample, or its seconds
      const first = cc === 49 ? 1 : 0, own = tr.region && tr.region['DISC.' + cc];
      if (own) return regionSpec(own, first);
      if (x.grid && x.steps >= 1) return gridSpec(P.curves.steps(Array.from({ length: x.steps }, (_, i) => (i + first) * x.grid)), first ? x.steps * x.grid : 0);
      if (x.secs) return { curve: lin(0, x.secs), unit: 's', def: first ? x.secs : 0 };
      return { curve: lin(0, 1), unit: '%', def: first }; // the sample's length isn't known here: a share of it
    }
    if (dev === 'TAPE' && cc === 49) { // LENGTH: whole grid steps from one, at most the 30 s a TAPE holds (rounds 4-6)
      const own = tr.region && tr.region['TAPE.49']; // the S-4's own (MIDI feedback), else the project's
      if (own ? !own.grid : x.lengthMode === 'free') return { curve: P.TAPE_FREE_LENGTH, unit: 's' }; // no default
      const g = own ? gridBeats(own.grid) : x.grid || 4, proj = S4.cr && S4.cr.proj, B = own ? own.hi / g : x.steps || (30 * ((proj && proj.bpm) || 120)) / 60 / g;
      // steps of g beats, the last cut to the 30 s when it passes them; from() gives the CC whose step is nearest
      // (the steps aren't even, and on a fine grid there are more of them than CCs). Under one step in 30 s
      // (8/1 below 64 BPM: not measured) it is the 30 s.
      const top = g * B, to = c => (B <= 1 ? top : Math.min(g * Math.max(1, Math.round(1 + (S4.clamp(c, 0, 127) / 127) * (B - 1))), top));
      const from = v => { // the middle of the nearest step's CCs, clear of its edges
        const d = c => Math.abs(to(c) - v);
        let lo = 0;
        for (let c = 1; c < 128; c++) if (d(c) < d(lo) - 1e-9) lo = c;
        let hi = lo;
        while (hi < 127 && Math.abs(d(hi + 1) - d(lo)) < 1e-9 && to(hi + 1) === to(lo)) hi++;
        return Math.round((lo + hi) / 2);
      };
      return gridSpec({ to, from });
    }
    return null;
  }
  ctl.spec = function (id) {
    const P = S4.params, { lin } = P.curves, a = id.split('.');
    switch (a[0]) {
      case 'p': {
        const tr = st.tracks[+a[1]], dev = tr.devices[a[2]], cc = +a[3];
        if (dev === 'USER') { const c = userKnob(tr, a[2], cc); return c && !c.generic ? S4.user.spec(c) : null; }
        if (a[2] === 'material') return dev === 'BYPASS' ? null : matSpec(tr, dev, cc);
        const sp = P.DEV[dev] && P.DEV[dev].params.find(s => s.cc === cc);
        return sp ? P.inMode(sp, (tr.modes || {})[dev + '.' + cc] || '') : null;
      }
      case 'mod': {
        const tr = st.tracks[+a[1]], cc = +a[2], m = Math.floor((cc - 14) / 8), type = tr.modTypes[m];
        if (type === 'USER') { const c = userModKnob(tr, m, cc); return c && !c.generic ? S4.user.spec(c) : null; }
        const sp = P.MOD[type] && P.MOD[type].params.find(s => s.cc === (cc - 14) % 8);
        return sp ? P.inMode(sp, (tr.modes || {})[`mod.${type}.${cc}`] || '') : null;
      }
      case 'mix': return a[1] === 'lvl' ? { curve: P.MIX_LEVEL, unit: 'dB', def: 0 } : { curve: lin(-1, 1), unit: '±', def: 0 };
      case 'master': return a[1] === 'comp' ? { curve: lin(0, 1), unit: '%', def: 0 } : { curve: P.MAIN, unit: 'dB' }; // MAIN: not in a project, no default
      case 'macro': return { curve: lin(-1, 1), unit: '±', def: 0 };
    }
    return null;
  };

  // ---------- exact values ----------
  // What the S-4 has isn't always a CC's value: a project's values are exact (a pan at 0 sits between CC 63 and
  // 64), and so are a fresh device's defaults. A knob shows that exact value until Live sends it a CC; from then
  // on, that CC's value, which is what the S-4 then has.
  //   tr.exact (a track's devices and modulators), st.exact (the mixer, COMPRESS, the macros): key -> the value,
  //   or null once a CC went out. A key that isn't there: the S-4's default, unless exactOnly (set when Live
  //   follows a project or sends everything), where nothing beyond the keys there is known.
  function exactRef(id) {
    const a = id.split('.');
    switch (a[0]) {
      case 'p': { const tr = st.tracks[+a[1]]; return { h: tr, key: tr.devices[a[2]] + '.' + a[3] }; }
      case 'mod': { const tr = st.tracks[+a[1]]; return { h: tr, key: `mod.${tr.modTypes[Math.floor((+a[2] - 14) / 8)]}.${a[2]}` }; }
      case 'mix': case 'macro': return { h: st, key: id };
      case 'master': return a[1] === 'comp' ? { h: st, key: id } : null; // MAIN isn't in a project: never exact
    }
    return null;
  }
  ctl.exact = function (id, v = ctl.get(id)) {
    const r = exactRef(id), sp = r && ctl.spec(id);
    if (!sp) return null;
    const own = r.h.region && r.h.region[r.key];
    if (own) return own.cc === v ? own.v : null;
    const e = r.h.exact ? r.h.exact[r.key] : undefined;
    const x = e !== undefined ? e : r.h.exactOnly ? null : sp.def;
    return typeof x === 'number' && S4.params.cc(sp, x) === v ? x : null;
  };
  const sent = id => {
    const r = exactRef(id), own = r && r.h.region && r.h.region[r.key];
    if (r) (r.h.exact = r.h.exact || {})[r.key] = null;
    if (own) own.cc = null;
  };
  // follow.js: the values a project set ('DEV.cc', 'mod.TYPE.cc' on a track; 'mix.k.t', 'master.comp', 'macro.n')
  ctl.setExact = (h, exact) => { h.exact = exact; h.exactOnly = true; };

  ctl.format = function (id, v) {
    const sp = ctl.spec(id);
    if (sp) { const x = ctl.exact(id, v), y = x != null ? x : sp.curve.to(v); return sp.fmt ? sp.fmt(y) : S4.params.fmt(sp, y); }
    const i = ctl.info(id);
    return S4.fmtCC(v, i.bi, i.fmt);
  };
  // a typed value ("-6 dB", "1/16", "250 ms", "3 bars"; a plain number in the parameter's unit) -> CC, or null
  ctl.parse = function (id, text) {
    const sp = ctl.spec(id);
    if (!sp) { const n = parseFloat(text); return Number.isFinite(n) ? S4.clamp(Math.round(n), 0, 127) : null; }
    const v = sp.parse ? sp.parse(text) : S4.params.parse(sp, text);
    return v == null ? null : S4.clamp(Math.round(sp.curve.from(v)), 0, 127);
  };

  // opts: { src: 'ui' | 'map:<id>' | 'reset' ..., send: false }
  ctl.set = function (id, v, opts = {}) {
    v = S4.clamp(Math.round(v), 0, 127);
    if (v === ctl.get(id) && !opts.force) return;
    const a = id.split('.');
    switch (a[0]) {
      case 'p': { const tr = st.tracks[+a[1]]; tr.vals[tr.devices[a[2]] + '.' + a[3]] = v; break; }
      case 'mod': st.tracks[+a[1]].mods[a[2]] = v; break;
      case 'mix': st.tracks[+a[2]][a[1]] = v; break;
      case 'master': st.master[a[1]] = v; break;
      case 'macro': st.macros[+a[1] - 1] = v; break;
      default: return;
    }
    if (opts.send !== false) {
      const i = ctl.info(id);
      S4.midi.cc(i.ch, i.cc, v);
    }
    sent(id); // the S-4 has this CC's value now, not an exact one
    save();
    S4.emit('val', id, opts.src || 'ui');
  };

  // The control a CC on a channel sets, or null. Device CCs belong to one slot each (material 46-61,
  // granular 62-77, filter 78-91, color 94-101, space 110-117), so the track's device in that slot decides.
  ctl.idFor = function (ch, cc) {
    if (ch >= 1 && ch <= 4) {
      const t = ch - 1, tr = st.tracks[t];
      if (cc >= 14 && cc <= 45) return `mod.${t}.${cc}`;
      const slot = S4.SLOTS.find(s => ctl.slotParam(t, s.id, cc));
      return slot ? `p.${t}.${slot.id}.${cc}` : null;
    }
    if (ch === S4.CH_MIX) {
      if (cc === S4.MIX_CC.main) return 'master.main';
      if (cc === S4.MIX_CC.comp) return 'master.comp';
      const k = ['lvl', 'fltr', 'pan'].find(k => cc >= S4.MIX_CC[k] && cc < S4.MIX_CC[k] + 4);
      return k ? `mix.${k}.${cc - S4.MIX_CC[k]}` : null;
    }
    if (ch === S4.CH_PERFORM && cc >= S4.MACRO_CC && cc < S4.MACRO_CC + 8) return 'macro.' + (cc - S4.MACRO_CC + 1);
    return null;
  };
  // A CC that came back from the S-4 through MIDI feedback (device/midi-bridge): a knob turned on the S-4, or a
  // controller on its TRS jacks. The S-4 has the value already, so Live only shows it.
  // MIDI feedback also says which material each track has loaded (channel 14, CC 102-105 for tracks 1-4: 0 DISC,
  // 1 TAPE, 2 POLY, 4 BYPASS), ahead of that material's values. 3 is USER (a plugin): Live keeps the plugin it last
  // had there.
  const BRIDGE_MATERIAL = { 0: 'DISC', 1: 'TAPE', 2: 'POLY', 3: 'USER', 4: 'BYPASS' };
  // Where a DISC's START and LENGTH are (CC 116-119, MIDI feedback 1.5.0), and a TAPE's LENGTH (1.5.1): the grid, the
  // highest value and the value, each
  // as CC 116 (which) and 21 bits in 117-119. They come right after the CC, which is too coarse for a long sample.
  // tr.region: 'DISC.48' START, 'DISC.49' LENGTH, 'TAPE.49', each { grid (GRIDS), hi, v, cc };
  // v counts while the knob is at cc.
  const came = { which: -1, bits: 0, n: 0, got: [] };
  function regionCC(cc, v) {
    if (cc === 116) { Object.assign(came, { which: v, bits: 0, n: 0 }); return; }
    if (came.which < 0 || cc !== 117 + came.n) { came.which = -1; return; }
    came.bits = came.bits * 128 + v;
    if (++came.n < 3) return;
    const t = (came.which >> 3) & 3, dev = ['DISC', 'TAPE'][came.which >> 5], n = came.which & 4 ? 49 : 48, k = dev + '.' + n;
    const field = came.which & 3, got = came.got;
    came.which = -1;
    if (field === 0) got.length = 0;
    got[field] = came.bits;
    if (field !== 2 || got[0] === undefined || got[1] === undefined || !GRIDS[got[0]] || !dev) return;
    const unit = got[0] ? 128 : 1000, tr = st.tracks[t], r = { grid: got[0], hi: got[1] / unit, v: got[2] / unit, cc: null };
    (tr.region = tr.region || {})[k] = r;
    const sp = matSpec(tr, dev, n), now = tr.vals[k];
    // the knob stays where it is when its CC means this value already
    r.cc = now != null && Math.abs(sp.curve.to(now) - r.v) < 1e-6 ? now : S4.params.cc(sp, r.v);
    tr.vals[k] = r.cc;
    save();
    if (tr.devices.material === dev) S4.emit('val', `p.${t}.material.${n}`, 's4');
  }
  S4.on('s4-cc', (ch, cc, v) => {
    if (ch === 14 && cc >= 116 && cc <= 119) return regionCC(cc, v);
    if (ch === 14 && cc >= 102 && cc <= 105) {
      if (BRIDGE_MATERIAL[v]) ctl.setDevice(cc - 102, 'material', BRIDGE_MATERIAL[v]);
      return;
    }
    const id = ctl.idFor(ch, cc);
    if (id) ctl.set(id, v, { send: false, src: 's4' });
  });

  ctl._held = {};
  // Buttons. down=true on press, false on release. Toggles act on press;
  // opts.gate makes a toggle follow the held state instead.
  ctl.press = function (id, down, opts = {}) {
    const a = id.split('.');
    if (a[0] === 'scene') {
      if (!down) return;
      if (a[1] === 'next') ctl.launch(st.scene + 1);
      else if (a[1] === 'prev') ctl.launch(st.scene - 1);
      else ctl.launch(+a[1]);
      return;
    }
    if (a[0] !== 'btn') return;
    const k = a[1];
    if (k === 'macro') {
      const n = +a[2], note = S4.NOTE.MACRO9 + n - 9;
      if (!!ctl._held[id] === down) return;
      ctl._held[id] = down;
      if (down) S4.midi.noteOn(S4.CH_PERFORM, note); else S4.midi.noteOff(S4.CH_PERFORM, note);
      S4.emit('val', id);
      return;
    }
    const cur = ctl.get(id);
    let next;
    if (opts.gate) next = down; else if (down) next = !cur; else return;
    if (next === cur) return;
    if (k === 'play') return ctl.setPlaying(next, true);
    if (k === 'rec') {
      st.rec = next;
      S4.midi.noteTap(16, S4.NOTE.MAIN_REC, opts.at);
      S4.emit('val', id);
      return;
    }
    const t = +a[2], tr = st.tracks[t];
    tr[BTN_TOGGLES[k]] = next;
    if (k === 'mute' || k === 'solo') applyMutes();
    else if (k === 'tplay') S4.midi.noteTap(16, S4.NOTE.TRACK_PLAY + t);
    else if (k === 'trec') S4.midi.noteTap(16, S4.NOTE.TRACK_REC + t, opts.at);
    else if (k === 'mon') S4.midi.noteTap(16, S4.NOTE.MONITOR + t);
    save();
    S4.emit('val', id);
    if (k === 'solo') TRACKS.forEach(i => S4.emit('val', 'btn.mute.' + i));
  };

  // the S-4 pressed REC itself (threshold REC on the S-4): Live shows it, and sends nothing.
  // id: 'btn.rec' (MAIN RECORD) or 'btn.trec.<t>'
  ctl.markRec = function (id, on) {
    const a = id.split('.');
    if (a[0] !== 'btn' || (a[1] !== 'rec' && a[1] !== 'trec')) return;
    if (a[1] === 'rec') st.rec = !!on;
    else st.tracks[+a[2]].trec = !!on;
    save();
    S4.emit('val', id);
  };

  // The S-4 mute note toggles, so track what we believe the S-4 has and only
  // send when the effective (mute || other-track-solo) state changes.
  function applyMutes() {
    const anySolo = st.tracks.some(t => t.solo);
    st.tracks.forEach((tr, i) => {
      const want = tr.mute || (anySolo && !tr.solo);
      if (want !== !!tr.s4muted) {
        S4.midi.noteTap(16, S4.NOTE.MUTE + i);
        tr.s4muted = want;
      }
    });
    S4.emit('mutes');
  }
  ctl.effectiveMuted = t => !!st.tracks[t].s4muted;

  // at: a performance.now() time to send at (the recorder's count-in); now when left out
  ctl.setPlaying = function (on, send, at) {
    if (st.playing === on) return;
    st.playing = on;
    if (send) {
      if (S4.midi.settings.transport === 'realtime') S4.midi.realtime(on ? 0xFA : 0xFC, at);
      else S4.midi.noteTap(16, S4.NOTE.START_STOP, at);
      S4.midi.expectAnswer(tries => {
        ctl.setPlaying(!on, false); // nothing came back, so the S-4 most likely didn't change
        S4.toast(tries ? 'Still no reply from the S-4. Reload the page; if that doesn\'t help, make sure it isn\'t in USB storage mode, plug it in again, or restart the browser.'
          : `No reply from the S-4 to ${on ? 'START' : 'STOP'}, so MIDI isn't getting through. MIDI has been reopened: try again.`, 'err');
      }, at);
    }
    S4.emit('val', 'btn.play');
  };
  S4.on('s4-transport', on => ctl.setPlaying(on, false));

  ctl.launch = function (n) {
    n = S4.clamp(n, 1, 128);
    const old = st.scene;
    st.scene = n;
    S4.midi.pc(S4.midi.settings.pcCh, n - 1);
    save();
    S4.emit('val', 'scene.' + old);
    S4.emit('val', 'scene.' + n);
    S4.emit('scene', n);
  };

  // ---------- device helpers ----------
  ctl.paramIds = function (t, slot) {
    const tr = st.tracks[t], dev = tr.devices[slot];
    if (dev === 'USER') return S4.user.liveKnobs(plugOf(tr, slot), slot).map(c => `p.${t}.${slot}.${S4.user.CC0[slot] + c.n - 1}`);
    return S4.DEVICES[dev] ? S4.DEVICES[dev].params.map(p => `p.${t}.${slot}.${p.cc}`) : [];
  };
  ctl.modIds = (t, m) => [0, 1, 2, 3, 4, 5, 6, 7].map(i => `mod.${t}.${S4.modCC(m, i)}`);

  ctl.setDevice = function (t, slot, dev) {
    const tr = st.tracks[t];
    if (tr.devices[slot] === dev) return;
    delete tr.bypass[slot];
    tr.devices[slot] = dev;
    save();
    S4.emit('device', t, slot);
  };
  // A plugin in a slot (Live's menu, the hardware preview): its knobs start at the plugin's own defaults, which is
  // what an S4T plugin plays with when it is picked fresh. id: the pack's id, or '' for one s4tools doesn't know.
  ctl.setUser = function (t, slot, id) {
    const tr = st.tracks[t];
    if (tr.devices[slot] === 'USER' && plugOf(tr, slot) === (id || '')) return;
    delete tr.bypass[slot];
    tr.devices[slot] = 'USER';
    (tr.plugins = tr.plugins || {})[slot] = id || '';
    for (let n = 1; n <= 16; n++) { const key = 'USER.' + (S4.user.CC0[slot] + n - 1); delete tr.vals[key]; forget(tr, key); }
    save();
    S4.emit('device', t, slot);
  };
  // a USER modulator in modulator slot m (0-3)
  ctl.setModUser = function (t, m, id) {
    const tr = st.tracks[t];
    if (tr.modTypes[m] === 'USER' && plugOf(tr, 'modulator' + (m + 1)) === (id || '')) return;
    tr.modTypes[m] = 'USER';
    (tr.plugins = tr.plugins || {})['modulator' + (m + 1)] = id || '';
    for (let k = 0; k < 8; k++) { const cc = S4.modCC(m, k); delete tr.mods[cc]; forget(tr, `mod.USER.${cc}`); }
    save();
    S4.emit('device', t);
  };
  // the exact value a knob had is gone: it shows its default (the plugin's own) exactly again
  function forget(tr, key) {
    if (!tr.exact) return;
    if (tr.exactOnly) tr.exact[key] = exactDefault(tr, key);
    else delete tr.exact[key];
  }
  // the default a key's knob shows exactly (a plugin's own), or undefined
  function exactDefault(tr, key) {
    const m = /^(?:mod\.)?USER\.(\d+)$/.exec(key);
    if (!m) return undefined;
    const cc = +m[1];
    if (key.startsWith('mod.')) { const c = userModKnob(tr, Math.floor((cc - 14) / 8), cc); return c && !c.generic ? S4.user.def(c) : undefined; }
    const slot = S4.user.SLOTS.find(s => cc >= S4.user.CC0[s] && cc < S4.user.CC0[s] + 16), c = slot && userKnob(tr, slot, cc);
    return c && !c.generic ? S4.user.def(c) : undefined;
  }

  ctl.reset = function (ids) {
    ids.forEach(id => ctl.set(id, ctl.info(id).def, { src: 'reset', force: true }));
  };

  ctl.randomize = function (ids) {
    ids.forEach(id => {
      const i = ctl.info(id);
      if (i.p && i.p.level) return; // keep levels where they are
      const max = (i.p && i.p.safeMax) || 127;
      ctl.set(id, Math.floor(Math.random() * (max + 1)), { src: 'random' });
    });
  };

  // BYPASS: the S-4 has no bypass CC, so zero the device's WET/LEVEL
  // parameter(s) and restore the previous values when switched back.
  ctl.isBypassed = (t, slot) => !!st.tracks[t].bypass[slot];
  // the CCs switching a slot off zeroes: its device's WET / LEVEL, a plugin's Mix or Level knob
  ctl.wetOf = function (t, slot) {
    const tr = st.tracks[t], dev = tr.devices[slot];
    if (dev !== 'USER') return S4.DEVICES[dev] ? S4.DEVICES[dev].wet : [];
    return S4.user.knobs(plugOf(tr, slot), slot).filter(c => /^(mix|level)$/i.test(c.label)).map(c => S4.user.CC0[slot] + c.n - 1);
  };
  ctl.toggleBypass = function (t, slot) {
    const tr = st.tracks[t], wet = ctl.wetOf(t, slot);
    if (!wet.length) return;
    if (tr.bypass[slot]) {
      const saved = tr.bypass[slot];
      delete tr.bypass[slot];
      wet.forEach(cc => ctl.set(`p.${t}.${slot}.${cc}`, saved[cc], { src: 'bypass', force: true }));
    } else {
      const saved = {};
      wet.forEach(cc => { saved[cc] = ctl.get(`p.${t}.${slot}.${cc}`); });
      tr.bypass[slot] = saved;
      wet.forEach(cc => ctl.set(`p.${t}.${slot}.${cc}`, 0, { src: 'bypass', force: true }));
    }
    save();
    S4.emit('bypass', t, slot);
  };

  // Push the whole on-screen state to the S-4 (a stock S-4 can't report its knobs back).
  ctl.dumpAll = function () {
    const ids = [];
    st.tracks.forEach((tr, t) => {
      S4.SLOTS.forEach(s => ids.push(...ctl.paramIds(t, s.id)));
      [0, 1, 2, 3].forEach(m => ids.push(...ctl.modIds(t, m)));
      ['lvl', 'pan', 'fltr'].forEach(k => ids.push(`mix.${k}.${t}`));
    });
    ids.push('master.main', 'master.comp', ...st.macros.map((_, i) => 'macro.' + (i + 1)));
    const out = ids.map(id => { const i = ctl.info(id); sent(id); return [0xB0 | (i.ch - 1), i.cc, ctl.get(id)]; });
    S4.midi.sendBatch(out);
    save();
    S4.emit('device'); // the knobs now show what those CCs set
    return out.length;
  };

  ctl.select = function (t, slot, mod) {
    st.sel.track = t;
    if (slot) st.sel.slot = slot;
    st.sel.mod = mod == null ? -1 : mod;
    save();
    S4.emit('sel');
  };
})(window.S4);
