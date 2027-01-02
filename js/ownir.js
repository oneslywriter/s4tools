// Your own reverb: an impulse response of the user's own (a WAV, or any sound file the browser can open)
// becomes a convolution reverb plugin for the S-4, run by the pack's reverb engine. It writes
// PLUGINS/<NAME>.torsoplugin/ as the pack's reverbs have it (device/user-plugins/reverbs.py): the patch (<NAME>.pd),
// its settings.txt with `ir = <NAME>.wav`, the IR as a 48 kHz 24-bit WAV, the picture (<NAME>.glsl, the pack's IR
// picture shaped by this IR) and the compiled part, the pack's S4T_IRHALL external (s4t_irhall~.pd_linux), which
// reads the settings and the WAV from the plugin's own folder. A file IR keeps six knobs: Mix, Pre, LoCut, HiCut,
// Width and Level (the other seven make an IR, so they would do nothing). S4.ownir.section() is its part of the
// Plugins view; the rest is plain functions, tested in tools/selftest.js ("own reverb"). The reverbs made here, and
// those a check of the drive finds, are remembered in this browser (O.remember), so that Live names their knobs and
// Build can pick them (O.plugin, through js/user.js).
(function (S4) {
  'use strict';
  const h = S4.h;
  const O = S4.ownir = {};
  const SR = 48000, MAX_S = 12;
  O.BASE = 'S4T_IRHALL';           // the pack plugin whose compiled part and picture it uses
  O.EXT = 's4t_irhall~.pd_linux';
  O.MAX_S = MAX_S;
  // label, the external's knob index (KN in device/user-plugins/clap/s4t_conv_pd.c), range and curve as the pack's
  // reverbs declare them, where it starts, and its settings.txt key
  O.KNOBS = [
    { label: 'Mix', ext: 0, min: 0, max: 1, def: 0.35, key: 'mix' },
    { label: 'Pre', ext: 2, min: 0, max: 250, unit: 'ms', curve: 2, def: 0, key: 'predelay' },
    { label: 'LoCut', ext: 6, min: 20, max: 1000, unit: 'Hz', curve: 3.9, def: 80, key: 'lowcut' },
    { label: 'HiCut', ext: 7, min: 1000, max: 20000, unit: 'Hz', curve: 2.99, def: 16000, key: 'highcut' },
    { label: 'Width', ext: 8, min: 0, max: 2, def: 1, key: 'width' },
    { label: 'Level', ext: 9, min: -24, max: 12, unit: 'dB', def: 0, key: 'level' },
  ];

  // ---------- the reverbs s4tools knows: made here, or found on the drive ----------
  const KNOWN = 'ownir.made'; // { [name]: { values: { Mix, ... }, file } }
  O.known = () => S4.store.get(KNOWN, {}) || {};
  const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  // any folder name Check can find (not only the ones this section makes), but not one of the pack's
  O.remember = function (name, values, file) {
    if (!name || S4.pack.get(name)) return;
    const k = O.known();
    k[name] = { values: O.values(values), file: file || (own(k, name) && k[name].file) || '' };
    S4.store.set(KNOWN, k);
  };
  O.forget = name => { const k = O.known(); delete k[name]; S4.store.set(KNOWN, k); };
  // The plugin, as the pack describes its own (S4.pack.get), for a reverb s4tools knows: an effect with its six
  // knobs, starting where it was made. null for any other name.
  // made again when the stored entry changes (here, or in another tab of s4tools)
  const specs = new Map();
  O.plugin = function (id) {
    const all = O.known(), k = id && own(all, id) ? all[id] : null;
    if (!k || !k.values) return null;
    const key = JSON.stringify(k), s = specs.get(id);
    if (s && s.key === key) return s.spec;
    const spec = { id, own: true, name: id.replace(/_/g, ' '), kind: 'effect', about: `Your own reverb${k.file ? ', from ' + k.file : ''}.`,
      params: O.KNOBS.map((c, i) => Object.assign({ label: c.label, index: i, min: c.min, max: c.max, default: O.values(k.values)[c.label] },
        c.unit ? { unit: c.unit } : {}, c.curve ? { curve: c.curve } : {})), actions: [] };
    specs.set(id, { key, spec });
    return spec;
  };
  O.list = () => Object.keys(O.known()).sort().map(O.plugin);
  // what a made reverb's settings.txt says, read as the engine reads it (conv_engine.h, conf_parse: "key = value", #
  // starts a comment, keys in any case, a later line wins): its knobs' starts and the file it was made from
  O.parseSettings = function (text) {
    const values = {}, t = String(text || '');
    for (const line of t.split(/\r?\n/)) {
      const s = line.replace(/#.*/, ''), eq = s.indexOf('=');
      if (eq < 0) continue;
      const key = s.slice(0, eq).trim().toLowerCase(), v = parseFloat(s.slice(eq + 1).trim()), k = O.KNOBS.find(x => x.key === key);
      if (k && Number.isFinite(v)) values[k.label] = v;
    }
    const f = /^# Your own convolution reverb, made by s4tools from (.*) \(\d{4}-\d\d-\d\d\)\.\r?$/m.exec(t);
    return { values, file: f ? f[1] : '' };
  };

  // ---------- the name ----------
  // the folder's name, from what the user typed or the file's name: capitals, digits and _, up to 16
  O.cleanName = s => String(s || '').replace(/\.[A-Za-z0-9]{1,5}$/, '').toUpperCase().replace(/[^A-Z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '').slice(0, 16).replace(/_+$/, '') || 'MY_REVERB';
  O.nameProblem = n => (!/^[A-Z0-9_]{1,16}$/.test(n) ? 'Use capitals, digits and _, up to 16.'
    : /^S4T_/.test(n) ? 'Names starting S4T_ are the pack\'s: choose another.' : '');

  // ---------- the sound ----------
  // decoded and resampled to 48 kHz by the browser; the first two channels, a sample that isn't a number (Inf or NaN
  // in a float file) made 0, as the plugin's own WAV reader does
  O.decode = async function (bytes) {
    const ac = new OfflineAudioContext(2, 1, SR);
    const b = await ac.decodeAudioData(bytes.slice(0));
    const chans = [];
    for (let c = 0; c < Math.min(2, b.numberOfChannels); c++) {
      const x = b.getChannelData(c).slice();
      for (let i = 0; i < x.length; i++) if (!Number.isFinite(x[i])) x[i] = 0;
      chans.push(x);
    }
    return { chans, seconds: b.length / SR };
  };

  const db = x => 20 * Math.log10(Math.max(x, 1e-12));
  // The IR's shape: its peak, where it starts (its first sample within 50 dB of the peak), where its energy peaks
  // (10 ms frames) and how long it takes to fall 60 dB (Schroeder's backward integral, the line from -5 to -25 dB).
  O.measure = function (chans) {
    const n = chans[0].length, F = SR / 100, nf = Math.max(1, Math.ceil(n / F));
    const e = new Float64Array(nf);
    let peak = 0;
    for (const c of chans) {
      for (let i = 0; i < n; i++) {
        const v = c[i];
        e[(i / F) | 0] += v * v;
        if (Math.abs(v) > peak) peak = Math.abs(v);
      }
    }
    let start = 0;
    const floor = peak * Math.pow(10, -50 / 20);
    find: for (let i = 0; i < n; i++) for (const c of chans) if (Math.abs(c[i]) >= floor) { start = i; break find; }
    let pf = 0;
    for (let f = 1; f < nf; f++) if (e[f] > e[pf]) pf = f;
    const edc = new Float64Array(nf);
    for (let f = nf - 1, acc = 0; f >= 0; f--) edc[f] = acc += e[f];
    const at = level => { for (let f = pf; f < nf; f++) if (10 * Math.log10(edc[f] / edc[pf] + 1e-30) <= level) return f; return -1; };
    const f5 = at(-5), f25 = at(-25);
    const decay = f5 >= 0 && f25 > f5 ? (f25 - f5) / 100 * 3 : Math.max(0.05, n / SR - pf / 100);
    return {
      seconds: n / SR, channels: chans.length, peakDb: db(peak),
      startS: start / SR, peakS: Math.max(0, pf / 100 - start / SR), decayS: Math.min(MAX_S, Math.max(0.05, decay)),
    };
  };

  // The IR as the plugin gets it: from its start if trim (a little before, 1 ms), at most `length` seconds (0.1 to
  // MAX_S), its last tenth faded out when the length cuts it (so a cut tail doesn't click), reversed if asked, its
  // peak at -1 dBFS (the plugin sets the wet level itself: normalize = on).
  O.prepare = function (chans, o = {}) {
    const m = O.measure(chans);
    const from = o.trim ? Math.max(0, Math.round((m.startS - 0.001) * SR)) : 0;
    const full = chans[0].length - from;
    const len = Math.max(1, Math.min(full, Math.round(Math.min(Math.max(+o.length || MAX_S, 0.1), MAX_S) * SR)));
    const fade = len < full ? Math.max(1, Math.round(len / 10)) : 0;
    let peak = 0;
    const out = chans.map(c => {
      const x = c.slice(from, from + len);
      for (let i = 0; i < fade; i++) x[len - 1 - i] *= 0.5 - 0.5 * Math.cos(Math.PI * i / fade);
      if (o.reverse) x.reverse();
      for (const v of x) if (Math.abs(v) > peak) peak = Math.abs(v);
      return x;
    });
    const g = peak > 0 ? Math.pow(10, -1 / 20) / peak : 1;
    for (const x of out) for (let i = 0; i < x.length; i++) x[i] *= g;
    return out;
  };

  // a 48 kHz, 24-bit WAV of one or two channels
  O.wav = function (chans) {
    const nch = chans.length, n = chans[0].length, bytes = n * nch * 3;
    const out = new Uint8Array(44 + bytes), dv = new DataView(out.buffer);
    const tag = (o, s) => { for (let i = 0; i < 4; i++) out[o + i] = s.charCodeAt(i); };
    tag(0, 'RIFF'); dv.setUint32(4, 36 + bytes, true); tag(8, 'WAVE');
    tag(12, 'fmt '); dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, nch, true);
    dv.setUint32(24, SR, true); dv.setUint32(28, SR * nch * 3, true); dv.setUint16(32, nch * 3, true); dv.setUint16(34, 24, true);
    tag(36, 'data'); dv.setUint32(40, bytes, true);
    let o = 44;
    for (let i = 0; i < n; i++) {
      for (let c = 0; c < nch; c++) {
        const v = Math.max(-8388608, Math.min(8388607, Math.round(chans[c][i] * 8388608)));
        out[o++] = v & 255; out[o++] = (v >> 8) & 255; out[o++] = (v >> 16) & 255;
      }
    }
    return out;
  };

  // ---------- the plugin's files ----------
  const pdNum = v => String(+(+v).toFixed(6));
  const pdText = s => String(s).replace(/[,;$\\{}]/g, ' ').replace(/\s+/g, ' ').trim();
  // knob values as the user set them, each within its range; one left empty or not a number starts at its default
  O.values = v => Object.fromEntries(O.KNOBS.map(k => {
    const x = v && v[k.label] != null && String(v[k.label]).trim() !== '' ? +v[k.label] : NaN;
    return [k.label, Math.min(k.max, Math.max(k.min, Number.isFinite(x) ? x : k.def))];
  }));

  // The patch, as reverbs.py's conv_patch makes the pack's: the knobs declared to the S-4 (_torso_param), each sent to
  // the external as "knob INDEX VALUE", and the external between adc~ and dac~.
  O.patch = function (name, about, values) {
    const lines = ['#N canvas 0 50 1000 700 12;'];
    let n = 0;
    const at = () => { const i = n++; return `${20 + (i % 5) * 170} ${20 + Math.floor(i / 5) * 36}`; };
    const obj = t => { lines.push(`#X obj ${at()} ${t};`); return n - 1; };
    const msg = t => { lines.push(`#X msg ${at()} ${t};`); return n - 1; };
    lines.push(`#X text ${at()} ${pdText(`${name}: ${about} Your own reverb, made by s4tools. The reverb runs in s4t_irhall~.`)};`);
    const decl = O.KNOBS.map((k, i) => [`index ${i}`, `min ${pdNum(k.min)}`, `max ${pdNum(k.max)}`, k.unit ? `unit ${k.unit}` : '',
      k.curve ? `curve ${pdNum(k.curve)}` : '', `default ${pdNum(values[k.label])}`].filter(Boolean).map(f => `list ${k.label} ${f}`))
      .flat().join(' \\, ');
    const lb = obj('loadbang'), dm = msg(decl), sp = obj('s _torso_param');
    const adc = obj('adc~ 1 2'), fx = obj('s4t_irhall~'), dac = obj('dac~ 1 2');
    const con = [[lb, 0, dm, 0], [dm, 0, sp, 0], [adc, 0, fx, 0], [fx, 0, dac, 0], [adc, 1, fx, 1], [fx, 1, dac, 1]];
    for (const k of O.KNOBS) {
      const r = obj(`r ${k.label}`), m = msg(`knob ${k.ext} \\$1`);
      con.push([r, 0, m, 0], [m, 0, fx, 0]);
    }
    for (const c of con) lines.push(`#X connect ${c.join(' ')};`);
    return lines.join('\n') + '\n';
  };

  const glNum = v => { const s = (+v).toFixed(4); return s.includes('.') ? s : s + '.0'; };
  // The picture: the pack's IR picture (S4T_IRHALL.glsl, pictures.py), its knobs those of this plugin and the shape of
  // the IR in place of the knobs that make one: its decay, where it peaks, reversed or not.
  O.glsl = function (base, m, reversed) {
    const a = base.indexOf('\n// the knobs, 0 to 1'), b = base.indexOf('\n}\n', a), p = base.indexOf('\nfloat X0, L, LS, HW');
    if (a < 0 || b < 0 || p < 0) throw new Error('the pack\'s IR picture has changed: make the picture again (js/ownir.js)');
    const knobs = ['\n// the knobs, 0 to 1 over each one\'s range (the S-4 gives each in its own units)',
      'float ' + Array.from({ length: 16 }, (_, i) => `k${i + 1}`).join(', ') + ';', 'void knobs() {',
      ...Array.from({ length: 16 }, (_, i) => {
        const k = O.KNOBS[i];
        return k ? `  k${i + 1} = clamp((param${i + 1} - (${glNum(k.min)})) / ${glNum(k.max - k.min)}, 0.0, 1.0);  // ${k.label}` : `  k${i + 1} = 0.0;`;
      }), '}'].join('\n');
    const decay = Math.min(6, Math.max(0.1, m.decayS)), attack = Math.min(2, Math.max(0, m.peakS));
    const kOf = (v, lo, hi) => glNum(Math.min(1, Math.max(0, (v - lo) / (hi - lo))));
    // S4T_IRHALL's knobs (pictures.py's IR picture reads these) as this plugin has them
    const MAP = {
      param1: 'param1', param2: glNum(decay), param3: 'param2', param4: '0.0', param5: '8000.0', param6: '3000.0',
      param7: 'param3', param8: 'param4', param9: 'param5', param10: 'param6', param11: glNum(attack), param12: '0.0',
      param13: reversed ? '1.0' : '0.0',
      k1: 'k1', k2: kOf(decay, 0.1, 6), k3: 'k2', k4: '0.0', k5: kOf(8000, 200, 20000), k6: kOf(3000, 100, 20000),
      k7: 'k3', k8: 'k4', k9: 'k5', k10: 'k6', k11: kOf(attack, 0, 2), k12: '0.0', k13: reversed ? '1.0' : '0.0',
    };
    const pic = base.slice(p).replace(/\b(param|k)(\d+)\b/g, (s) => (s in MAP ? MAP[s] : /^param/.test(s) ? '0.0' : s));
    return base.slice(0, a) + knobs + base.slice(b + 2, p) + pic;
  };

  O.settings = function (name, about, values, m, o) {
    const long = m.seconds > 6;
    return [
      `# ${name}: ${about}`,
      '#',
      `# Your own convolution reverb, made by s4tools from ${pdText(o.file || 'a sound file')} (${new Date().toISOString().slice(0, 10)}).`,
      `# Its impulse response is ${name}.wav in this folder (48 kHz, 24-bit${o.trim ? ', its silence at the start cut' : ''}${o.reverse ? ', reversed' : ''}).`,
      '# The knobs: 1 Mix, 2 Pre, 3 LoCut, 4 HiCut, 5 Width, 6 Level. The lines below are where they start; edit them,',
      ...(o.chans && o.chans.length === 1 ? ['# (Width widens a stereo IR: with this one, mono, it does nothing.)'] : []),
      '# then load the project again (or pick the plugin in a new slot). The settings the knobs don\'t reach are',
      '# described in the pack\'s reverbs\' settings.txt (S4T_IRHALL).',
      '#',
      `# The compiled part, ${O.EXT}, is the pack's S4T IRHALL's, and the S-4 loads it once for both: Install in`,
      '# s4tools\' Plugins view gives this folder the pack\'s new one after an update, so an older one can\'t serve both.',
      '',
      `ir = ${name}.wav`,
      'normalize = on',
      'gain = 0',
      ...O.KNOBS.map(k => `${k.key} = ${pdNum(values[k.label])}`),
      `partitions = ${long ? '128 1024 8192' : '64 512 4096'}`,
      'input = mono',
      'half = on',
      'log = off',
      'timing = off',
      '',
    ].join('\n');
  };

  // CPU and memory, roughly, from the pack's reverbs in the app (device/user-plugins/README.md): about 8% of a core
  // and 0.75 more a second of IR; 0.65 MB a second
  O.cost = s => ({ cpu: Math.round(8 + 0.75 * s), mb: Math.round((0.1 + 0.65 * s) * 10) / 10 });

  // All of the plugin's files: [{ name, data }]. o: { name, chans (as O.decode gives them), file, trim, reverse,
  // length, values: { Mix, Pre, LoCut, HiCut, Width, Level } }
  O.build = async function (o) {
    const name = o.name, bad = O.nameProblem(name);
    if (bad) throw new Error(bad);
    const values = O.values(o.values);
    // the IR, and its shape as made (before it was reversed: the picture draws a reversed one from that, as IRSWELL's)
    const ir = O.prepare(o.chans, o), m = O.measure(ir), shape = o.reverse ? O.measure(ir.map(x => x.slice().reverse())) : m;
    const base = await S4.pack.files(O.BASE);
    const ext = base.find(f => f.name === O.EXT), pic = base.find(f => /\.glsl$/i.test(f.name));
    if (!ext || !pic) throw new Error(`the pack's ${O.BASE} has no ${ext ? 'picture' : 'compiled part'}`);
    const about = `From ${pdText(o.file || 'a sound file')}: ${m.seconds.toFixed(2)} s.`;
    const enc = s => new TextEncoder().encode(s);
    const meta = { name: name.replace(/_/g, ' '), creator: S4.pack.OWN.creator,
      description: `Convolution reverb. ${about} 1 Mix, 2 Pre, 3 LoCut, 4 HiCut, 5 Width, 6 Level.`, main_plugin_file: `${name}.pd` };
    return [
      { name: 'metadata.json', data: enc(JSON.stringify(meta, null, 2) + '\n') },
      { name: `${name}.pd`, data: enc(O.patch(name, about, values)) },
      { name: `${name}.glsl`, data: enc(O.glsl(new TextDecoder().decode(pic.data), shape, !!o.reverse)) },
      { name: O.EXT, data: ext.data },
      { name: 'settings.txt', data: enc(O.settings(name, about, values, m, o)) },
      { name: `${name}.wav`, data: O.wav(ir) },
    ];
  };

  // What PLUGINS/<name>.torsoplugin on the drive (root) holds now: null (nothing), { mine: true, file } (a reverb
  // made here, from that file), or { mine: false } (anything else: a plugin of another kind, or a reverb made by
  // hand, which Install must not replace).
  O.existing = async function (root, name) {
    const dir = await root.getDirectoryHandle('PLUGINS').then(p => p.getDirectoryHandle(`${name}.torsoplugin`)).catch(e => { S4.net.onlyMissing(e); return null; });
    if (!dir) return null;
    const text = n => dir.getFileHandle(n).then(f => f.getFile()).then(f => f.text()).catch(e => { S4.net.onlyMissing(e); return ''; });
    let meta = {};
    const json = await text('metadata.json');
    try { meta = JSON.parse(json); } catch (e) { /* none, or not ours */ }
    const clap = await dir.getFileHandle(`${name}.clap`).then(() => true).catch(e => { S4.net.onlyMissing(e); return false; });
    const made = /^# Your own convolution reverb, made by s4tools from (.*) \(\d{4}-\d\d-\d\d\)\.\r?$/m.exec(await text('settings.txt'));
    return meta.creator === S4.pack.OWN.creator && made && !clap ? { mine: true, file: made[1] } : { mine: false };
  };

  O.zip = (name, files) => S4.zip.write([
    { name: 'README.txt', data: `${name}: your own convolution reverb for the Torso S-4, made by s4tools.\r\n\r\n`
      + 'Copy PLUGINS to the top of the S-4\'s drive (USB storage mode), with the empty experimental-mode file beside it, '
      + 'then restart the S-4. Pick it in an effect slot as USER.\r\n' },
    { name: S4.pack.EXPERIMENTAL, data: new Uint8Array(0) },
    ...files.map(f => ({ name: `PLUGINS/${name}.torsoplugin/${f.name}`, data: f.data })),
  ]);

  // ---------- Listen: the IR on the pack's drum demo, in the browser (WebAudio's convolver, not the S-4's engine) ----------
  let ac = null, playing = null;
  async function listen(ir, values, onEnd) {
    stop();
    ac = ac || new AudioContext({ sampleRate: SR });
    if (ac.state === 'suspended') await ac.resume();
    const demo = S4.pack.get('S4T_DRUM') && S4.pack.get('S4T_DRUM').demo;
    if (!demo) throw new Error('no demo to play it on');
    const src = ac.createBufferSource();
    src.buffer = await ac.decodeAudioData(await (await fetch(S4.pack.BASE + demo)).arrayBuffer());
    const buf = ac.createBuffer(ir.length, ir[0].length, SR);
    ir.forEach((x, c) => buf.copyToChannel(x, c));
    const v = O.values(values), lv = Math.pow(10, v.Level / 20);
    const conv = ac.createConvolver();
    conv.normalize = true;
    conv.buffer = buf;
    const pre = ac.createDelay(0.3), lo = ac.createBiquadFilter(), hi = ac.createBiquadFilter();
    pre.delayTime.value = v.Pre / 1000;
    lo.type = 'highpass'; lo.frequency.value = v.LoCut; lo.Q.value = Math.SQRT1_2;
    hi.type = 'lowpass'; hi.frequency.value = v.HiCut; hi.Q.value = Math.SQRT1_2;
    const dry = ac.createGain(), wet = ac.createGain(), out = ac.createGain();
    dry.gain.value = v.Mix < 0.5 ? 1 : 2 * (1 - v.Mix);
    wet.gain.value = (v.Mix > 0.5 ? 1 : 2 * v.Mix) * lv;
    out.gain.value = 0.7;
    src.connect(dry).connect(out);
    src.connect(pre).connect(conv).connect(lo).connect(hi).connect(wet).connect(out);
    out.connect(ac.destination);
    src.onended = () => { if (playing === src) { playing = null; onEnd(); } };
    src.start();
    playing = src;
  }
  function stop() { if (playing) { const p = playing; playing = null; try { p.stop(); } catch (e) { /* done */ } } }
  // stops Listen (the Plugins view calls it when it hides, and before a card's demo plays); section() sets it
  O.stop = stop;

  // ---------- its part of the Plugins view ----------
  O.section = function () {
    const st = { src: null, file: '', busy: false, seq: 0 };
    const status = h('span', { class: 'oi-status' }, 'Choose a sound file: a reverb\'s impulse response (an IR), up to 12 s.');
    const input = h('input', { type: 'file', accept: 'audio/*,.wav,.aif,.aiff,.flac', hidden: true });
    const info = h('span', { class: 'oi-info' });
    const nameIn = h('input', { type: 'text', class: 'oi-name', maxlength: 16, spellcheck: 'false', 'aria-label': 'Its name', placeholder: 'MY_REVERB' });
    const trim = h('input', { type: 'checkbox', checked: true }), rev = h('input', { type: 'checkbox' });
    const len = h('input', { type: 'number', class: 'oi-num', min: 0.1, max: MAX_S, step: 0.1, value: MAX_S, 'aria-label': 'Its longest length, in seconds' });
    const knobIn = {};
    const knobs = O.KNOBS.map((k, i) => h('label', { class: 'oi-knob' },
      h('span', { class: 'oi-no' }, i + 1), h('span', { class: 'oi-kl' }, k.label),
      knobIn[k.label] = h('input', { type: 'number', class: 'oi-num', min: k.min, max: k.max, step: 'any', value: k.def }),
      h('span', { class: 'oi-unit' }, k.unit || '')));
    const btnInstall = h('button', { class: 'btn primary', disabled: true }, S4.icon('export'), 'Install on the S-4');
    const btnZip = h('button', { class: 'btn', disabled: true }, S4.icon('export'), 'Download (zip)');
    const btnListen = h('button', { class: 'btn', disabled: true }, 'Listen');
    const say = (t, kind) => { status.textContent = t; status.className = 'oi-status' + (kind ? ' ' + kind : ''); };
    const values = () => Object.fromEntries(O.KNOBS.map(k => [k.label, knobIn[k.label].value]));
    // the folder's name: as typed (its dots are part of it, not a file's extension), else from the file's name
    const chosen = () => (nameIn.value.trim() ? O.cleanName(nameIn.value.replace(/\./g, '_')) : nameIn.placeholder);
    const opts = () => ({ name: chosen(), chans: st.src.chans, file: st.file,
      trim: trim.checked, reverse: rev.checked, length: +len.value || MAX_S, values: values() });
    // the buttons, and (unless quiet: a message just said is kept) the line on the IR
    const refresh = quiet => {
      // a browser that can't write to the S-4's drive (Firefox, Safari): the zip only, as the pack's Install does
      btnInstall.hidden = !S4.drive.supported;
      btnZip.classList.toggle('primary', !S4.drive.supported);
      const n = chosen(), bad = O.nameProblem(n);
      btnInstall.disabled = btnZip.disabled = !st.src || !!bad || st.busy;
      btnListen.disabled = !playing && (!st.src || !!bad || st.busy);
      if (!st.src || quiet === true) return;
      if (bad) return say(bad, 'err');
      const ir = O.prepare(st.src.chans, opts()), m = O.measure(ir), c = O.cost(m.seconds);
      say(`${n}: ${m.seconds.toFixed(2)} s of IR, about ${c.cpu}% of an S-4 core and ${c.mb} MB for each copy`
        + (ir.length === 1 ? '. Width widens a stereo IR: with this one, mono, it does nothing.' : '.'));
    };
    input.addEventListener('change', async () => {
      const f = input.files && input.files[0];
      if (!f) return;
      const my = ++st.seq; // a later choice wins, whichever decodes first
      try {
        say('Reading ' + f.name + '…');
        const src = await O.decode(await f.arrayBuffer());
        if (my !== st.seq) return;
        const m = O.measure(src.chans);
        st.src = src;
        st.file = f.name;
        nameIn.placeholder = O.cleanName(f.name);
        info.textContent = `${f.name}: ${m.seconds.toFixed(2)} s, ${m.channels === 1 ? 'mono' : 'stereo'}, falling 60 dB in about ${m.decayS.toFixed(1)} s`
          + (m.seconds > MAX_S ? ` (the first ${MAX_S} s are used)` : '') + '.';
        refresh();
      } catch (e) {
        if (my !== st.seq) return;
        st.src = null;
        st.file = '';
        info.textContent = '';
        nameIn.placeholder = 'MY_REVERB';
        say(`The browser couldn't read ${f.name} as sound.`, 'err');
        refresh();
      } finally {
        input.value = '';
      }
    });
    [nameIn, trim, rev, len, ...Object.values(knobIn)].forEach(el => el.addEventListener('input', refresh));
    const run = async (what, fn) => {
      if (st.busy) return;
      st.busy = true;
      refresh();
      try { await fn(); } catch (e) {
        if (!(e && e.name === 'AbortError')) say(`${what}: ${e && e.message || e}`, 'err');
      } finally { st.busy = false; refresh(true); }
    };
    // Cancel or Replace, for a folder s4tools made from another file
    const ask = (text, yes) => new Promise(resolve => {
      let ok = false;
      const m = S4.modal('Your own reverb', h('div', { class: 'report' }, h('p', null, text),
        h('div', { class: 'pg-nt-btns' }, h('span', { class: 'sp' }),
          h('button', { class: 'btn', onclick: () => m.close() }, 'Cancel'),
          h('button', { class: 'btn primary', onclick: () => { ok = true; m.close(); } }, yes))),
      { onClose: () => resolve(ok) });
    });
    btnZip.addEventListener('click', () => run('The zip', async () => {
      const o = opts(), files = await O.build(o);
      S4.download(await O.zip(o.name, files), `${o.name}.zip`);
      O.remember(o.name, o.values, o.file);
      say(`${o.name}.zip: unzip it, then copy PLUGINS and the experimental-mode file to the top of the S-4's drive and restart it.`, 'ok');
    }));
    btnInstall.addEventListener('click', () => run('Installing', async () => {
      const dir = await S4.drive.root();
      if (!dir) return;
      const o = opts();
      // a folder of that name already: replaced only if s4tools made it (asked first if from another file)
      const old = await O.existing(dir, o.name);
      if (old && !old.mine) throw new Error(`PLUGINS/${o.name}.torsoplugin is already on the S-4, and s4tools didn't make it. Choose another name.`);
      if (old && old.file !== pdText(o.file || 'a sound file') && !(await ask(`${o.name} is already on the S-4, made from ${old.file}. Replace it with one made from ${o.file}?`, 'Replace'))) return;
      if (!(await S4.pack.notice(dir, 'Install', o.name))) return;
      const files = await O.build(o);
      const r = await S4.pack.writeFolder(dir, o.name, files);
      O.remember(o.name, o.values, o.file);
      say(`${o.name} is on the S-4${r.experimental ? ', and experimental mode is on' : ''}. ${S4.net.on ? 'Restart it' : 'Eject its drive and restart it'}; `
        + 'then pick it in an effect slot as USER.', 'ok');
    }));
    const listening = on => { btnListen.textContent = on ? 'Stop' : 'Listen'; refresh(true); };
    O.stop = () => { if (playing) { stop(); listening(false); } };
    btnListen.addEventListener('click', () => {
      if (playing) { O.stop(); return; }
      run('Listen', async () => {
        await S4.pack.load();
        if (S4.plugins && S4.plugins.stopDemo) S4.plugins.stopDemo(); // one sound at a time
        await listen(O.prepare(st.src.chans, opts()), values(), () => listening(false));
        listening(true);
      });
    });
    const field = (label, ...kids) => h('label', { class: 'oi-field' }, h('span', { class: 'oi-fl' }, label), ...kids);
    const el = h('section', { class: 'oi' },
      h('div', { class: 'pg-ghead' },
        h('h2', { class: 'pg-gname' }, 'Your own reverb'),
        h('span', { class: 'pg-slot' }, S4.icon('s4space'), 'any effect slot'),
        h('span', { class: 'pg-gnote' }, 'An impulse response of your own becomes a reverb plugin for the S-4, run by the pack\'s reverb engine.')),
      h('div', { class: 'oi-body' },
        h('div', { class: 'oi-row' }, h('button', { class: 'btn', onclick: () => input.click() }, 'Choose a sound file…'), input, info),
        h('div', { class: 'oi-row' },
          field('Name', nameIn),
          field('Start', trim, ' Cut the silence before it'),
          field('Reverse', rev, ' Play the IR backwards'),
          field('Longest', len, h('span', { class: 'oi-unit' }, 's'))),
        h('div', { class: 'oi-knobs' }, knobs),
        h('div', { class: 'oi-bar' }, btnInstall, btnZip, btnListen, h('div', { class: 'oi-st' }, status)),
        h('p', { class: 'pg-tips' }, 'The plugin is a folder in PLUGINS like the pack\'s, with your IR as a WAV in it, and the knobs that act on an IR from a file: '
          + 'Mix, Pre, LoCut, HiCut, Width (for a stereo IR) and Level, from the values above. Listen plays it on the drum demo in the browser, roughly as the S-4 will. '
          + 'It runs the pack\'s S4T IRHALL compiled part, and Install all above keeps that up to date. Live and Build know the ones made here or found by Check the S-4.')));
    refresh();
    return el;
  };
})(window.S4);
