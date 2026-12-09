'use strict';
// Web MIDI: port selection, sending to the S-4, MIDI clock tempo, controller input routing, MIDI feedback, monitor log.
//
// MIDI feedback (device/midi-bridge), an unofficial add-on that runs on the S-4, makes the S-4 send out what changes
// on it. s4tools talks to it on the S-4's USB port, on channel 14, without SysEx. A stock S-4 answers none of it.
//   s4tools -> S-4   0xF6 (Tune Request)   asks for everything: CC 106, 107, the threshold REC block, the routing
//                                          block (version 2), then the values
//                    CC 3 = r, CC 9 = v    writes v to register r. 1: target (0 MAIN, 1-4 T1-T4); 2: threshold
//                                          (-v dB, 0-60); 3: Stops after (v half seconds, 0-20). Writing register 0
//                                          runs a command and clears 1-3: 1 arm threshold REC, 2 stop, 3 keepalive.
//                                          Sent only after a hello on this connection.
//                                          Audio routing (js/routing.js): 10-19 USB out 1-10, 20-29 USB in 1-10,
//                                          values 0-21 (0-19 for a USB in); writing 1 to register 4 applies them and
//                                          clears 10-29. Sent only after a hello of version 2 or more: all 20, then
//                                          the apply.
//   S-4 -> s4tools   CC 102-105            tracks 1-4's material: 0 DISC, 1 TAPE, 2 POLY, 3 USER, 4 BYPASS
//                    CC 106                hello: the protocol version (1; 2 from MIDI feedback 1.2.0, with audio
//                                          routing)
//                    CC 107                reading the knobs: 0 off, 1 no S-4 app, 2 looking, 3 reading, 4 can't
//                    CC 108                threshold REC: 0 not installed (or MIDI feedback stopping), 1 switched
//                                          off, 2 ready, 3 armed, 4 recording
//                    CC 109                the run's target (0 MAIN, 1-4 T1-T4), just before 108 = 3 or 4
//                    CC 110                an event, ahead of the 109 / 108 after it: 1 a take started; 2 it ended
//                                          after the quiet; 3 stopped from s4tools; ended: 4 no keepalive for 90 s, 5
//                                          USB gone, 6 the S-4 app restarted, 7 a 10-minute take, 8 MIDI feedback
//                                          stopping (108 = 0 follows); refused: 10 settings, 11 armed already, 12 off
//                                          or not installed, 13 no S-4 app; 20 s4-thresh failed; 21 it died and MIDI
//                                          feedback put the input back (and ended the take); 22 the same, but the
//                                          input isn't back, or it can't tell
//                    CC 111                audio routing: 0 unavailable, 1 switched off, 2 the Launcher's own Audio
//                                          Routing service is running (nothing applied), 3 factory, 4 keeping the
//                                          table, 5 waiting, 6 paused. Last in the routing block, after 112
//                    CC 112                routing channels not in place yet (only in state 4)
//                    CC 113, 114           the routing block's 20 pairs: a channel (0-9 USB out 1-10, 10-19 USB in
//                                          1-10), then its value (0-21)
//                    CC 115                an apply's answer, ahead of the block: 1 applied; refused: 10 the table
//                                          incomplete, 11 the Launcher's service, 12 switched off, 13 not saved, 14
//                                          can't run here, 15 another apply under way; 20 the routing helper stopped
//                                          (also unasked)
(function (S4) {
  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  // S-4 docs number notes so that 24 = C0.
  S4.noteName = n => NOTE_NAMES[n % 12] + (Math.floor(n / 12) - 2);

  const M = S4.midi = {
    status: 'init', // init | unsupported | denied | ready
    access: null,
    out: null,
    s4in: null,
    tempo: null,
    log: [],
    answer: null, // null | 'ok' | 'none': whether the S-4 answered the last START / STOP (see expectAnswer)
    // MIDI feedback on the S-4 (see above). status: unknown | asking | none (no answer) | old (1.0.x: materials, no
    // hello) | on. mem, thresh, target: its CC 107, 108 and 109, null until reported. route, routeMissing: its CC
    // 111 and 112; routeTable: the 20 values of its last whole routing block (js/routing.js). helloAt: when its last
    // hello came (performance.now()).
    fb: { status: 'unknown', version: 0, mem: null, thresh: null, target: null, route: null, routeMissing: null, routeTable: null, helloAt: 0 },
    reopened: 0, // fresh MIDI accesses tried since the S-4 last answered
    settings: Object.assign({ outId: null, inId: null, ctrlIds: null, pcCh: 16, transport: 'note' }, S4.store.get('midi', {})),
  };

  M.saveSettings = function () { S4.store.set('midi', M.settings); M.refresh(); };
  // On Windows the S-4's USB MIDI port shows up as the generic gadget name "MIDI function".
  M.isS4 = name => /(^|[^a-z0-9])s-?4([^a-z0-9]|$)|torso|^midi function/i.test(name || '');
  M.outputs = () => (M.access ? [...M.access.outputs.values()] : []);
  M.inputs = () => (M.access ? [...M.access.inputs.values()] : []);
  M.connected = () => !!(M.out && M.out.state === 'connected');

  M.init = async function () {
    if (!navigator.requestMIDIAccess) { M.status = 'unsupported'; S4.emit('midi-ports'); return; }
    try {
      M.access = await navigator.requestMIDIAccess({ sysex: false });
      M.status = 'ready';
      // A hot-plugged port can fire statechange before it is listed in access.inputs,
      // so attach to the event's own port and refresh again once the lists settle.
      M.access.onstatechange = e => {
        const p = e.port;
        if (p && p.type === 'input' && p.state === 'connected' && !p.onmidimessage) p.onmidimessage = ev => onMessage(p, ev);
        M.refresh();
        setTimeout(M.refresh, 300);
      };
    } catch (e) {
      console.warn('MIDI access', e);
      M.status = 'denied';
    }
    M.refresh();
  };

  M.refresh = function () {
    if (!M.access) { S4.emit('midi-ports'); return; }
    const outs = M.outputs().filter(p => p.state === 'connected');
    const ins = M.inputs().filter(p => p.state === 'connected');
    const was = M.out && M.out.id, wasIn = M.s4in && M.s4in.id;
    M.out = outs.find(p => p.id === M.settings.outId) || outs.find(p => M.isS4(p.name)) || null;
    M.s4in = ins.find(p => p.id === M.settings.inId) || ins.find(p => M.isS4(p.name)) || null;
    const newOut = (M.out && M.out.id) !== was, newIn = (M.s4in && M.s4in.id) !== wasIn;
    if (newOut) M.answer = null; // another port: nothing known about it yet
    if (newOut || newIn) { // nor about MIDI feedback, which answers on the S-4's input
      clearTimeout(fbTimer);
      Object.assign(M.fb, { status: 'unknown', version: 0, mem: null, thresh: null, target: null, route: null, routeMissing: null, routeTable: null });
      S4.emit('s4-feedback');
    }
    for (const inp of M.inputs()) inp.onmidimessage = e => onMessage(inp, e);
    S4.emit('midi-ports');
    // a hot-plugged S-4's output can show up before its input (see M.init): it asks once it has both
    if (M.out && M.s4in && (newOut || newIn)) M.requestState();
  };

  // Asks MIDI feedback on the S-4 (device/midi-bridge) for its state and the current value of every parameter it
  // knows; they arrive as CCs from the S-4 and move the controls here. A Tune Request, which needs no SysEx
  // permission; a stock S-4 ignores it. Without a hello (CC 106) within FB_WAIT, M.fb says no answer, or an older
  // MIDI feedback if materials came back. Once it answers, only force (Settings' Check) asks the question again.
  // Without the S-4's input nothing can be heard, so M.fb stays unknown.
  M.FB_WAIT = 1500; // ms
  // threshold REC on the S-4 hasn't run on an S-4; every label says so until it has
  M.FB_UNTESTED = true;
  // audio routing on the S-4 hasn't run on an S-4; every label says so until it has
  M.ROUTE_UNTESTED = true;
  let fbTimer = 0, askedAt = 0, matAt = -1;
  M.requestState = function (force) {
    askedAt = performance.now();
    if (!M.send([0xF6]) || !M.s4in || (M.fb.status === 'on' && !force)) return;
    M.fb.status = 'asking';
    S4.emit('s4-feedback');
    clearTimeout(fbTimer);
    fbTimer = setTimeout(() => {
      if (M.fb.status !== 'asking') return;
      Object.assign(M.fb, { status: matAt >= askedAt ? 'old' : 'none', version: 0, mem: null, thresh: null, target: null, route: null, routeMissing: null, routeTable: null });
      S4.emit('s4-feedback');
    }, M.FB_WAIT);
  };
  // the S-4 answered with a hello on this connection (still so while Check asks again)
  M.fbOn = () => M.fb.status === 'on' || (M.fb.status === 'asking' && M.fb.version > 0);

  M.isController = function (port) {
    if (M.s4in && port.id === M.s4in.id) return false;
    if (Array.isArray(M.settings.ctrlIds)) return M.settings.ctrlIds.includes(port.id);
    return !M.isS4(port.name);
  };

  // ---------- sending ----------
  M.send = function (bytes, ts) {
    const ok = M.connected();
    if (ok) {
      try { M.out.send(bytes, ts); } catch (e) { console.warn('MIDI send', e); }
    }
    addLog('out', ok ? M.out.name : 'no S-4 output', bytes);
    return ok;
  };
  M.cc = (ch, cc, v) => M.send([0xB0 | (ch - 1), cc & 127, v & 127]);
  M.noteOn = (ch, n, vel = 127) => M.send([0x90 | (ch - 1), n & 127, vel & 127]);
  M.noteOff = (ch, n) => M.send([0x80 | (ch - 1), n & 127, 0]);
  // at: a performance.now() time to send at (Web MIDI schedules it); now when left out
  M.noteTap = function (ch, n, at) {
    M.send([0x90 | (ch - 1), n & 127, 127], at);
    M.send([0x80 | (ch - 1), n & 127, 0], (at || performance.now()) + 40);
  };
  M.pc = (ch, prog) => M.send([0xC0 | (ch - 1), prog & 127]);
  M.realtime = (b, at) => M.send([b], at);

  // Send a batch spaced ~1.5 ms apart so slow MIDI parsers keep up.
  M.sendBatch = function (list) {
    const t0 = performance.now();
    list.forEach((bytes, i) => M.send(bytes, t0 + i * 1.5));
  };

  // Threshold REC on the S-4, through MIDI feedback: register writes on channel 14 (see above). Each does nothing
  // and returns false unless the S-4 has said hello. Spaced like M.sendBatch, and a write never starts before the
  // last one ended, so two never mix their registers. now: all at once (the page is going).
  const FB_TARGET = { main: 0, t0: 1, t1: 2, t2: 3, t3: 4 };
  let fbNext = 0;
  function fbWrite(regs, now) {
    if (!M.fbOn()) return false;
    const list = regs.flatMap(([r, v]) => [[0xBD, 3, r], [0xBD, 9, v]]);
    if (now) list.forEach(b => M.send(b));
    else {
      const t0 = Math.max(performance.now(), fbNext);
      list.forEach((b, i) => M.send(b, t0 + i * 1.5));
      fbNext = t0 + list.length * 1.5;
    }
    return true;
  }
  // target: 'main' or 't0'-'t3'; db: the threshold (-60 to 0); hold: Stops after, in seconds (0-10, 0: until stopped)
  M.armOnS4 = (target, db, hold) => Object.hasOwn(FB_TARGET, target) &&
    fbWrite([[1, FB_TARGET[target]], [2, S4.clamp(Math.round(-db), 0, 60)], [3, S4.clamp(Math.round(hold * 2), 0, 20)], [0, 1]]);
  M.stopOnS4 = now => fbWrite([[0, 2]], now);
  M.keepS4 = () => fbWrite([[0, 3]]);
  // Audio routing on the S-4 (js/routing.js), through MIDI feedback 1.2.0: the whole table, registers 10-29, then
  // the apply. Only once the S-4 said hello with version 2 or more, and only values its lists have (0-21 for a USB
  // out, 0-19 for a USB in); false, and nothing sent, otherwise.
  M.routeOk = () => M.fbOn() && M.fb.version >= 2;
  M.routeApply = values => Array.isArray(values) && values.length === 20 && values.every((v, i) => Number.isInteger(v) && v >= 0 && v <= (i < 10 ? 21 : 19)) &&
    M.routeOk() && fbWrite([...values.map((v, i) => [10 + i, v]), [4, 1]]);

  // ---------- receiving ----------
  let lastTick = 0, ticks = [], lastTempoEmit = 0;
  function onMessage(port, e) {
    const d = e.data;
    const s = d[0];
    const isS4In = M.s4in && port.id === M.s4in.id;
    if (s >= 0xF8) {
      if (!isS4In) return; // ignore controller clocks
      if (s === 0xF8) clock(e.timeStamp || performance.now());
      else if (s === 0xFA || s === 0xFB) { gotAnswer(); S4.emit('s4-transport', true); addLog('in', port.name, d); }
      else if (s === 0xFC) { gotAnswer(); S4.emit('s4-transport', false); addLog('in', port.name, d); }
      return;
    }
    addLog('in', port.name, d);
    // A CC from the S-4's own port: a stock S-4 sends none for its knobs, but MIDI feedback on the S-4
    // (device/midi-bridge) sends what changes there, and passes on what a controller on its TRS jacks sent it.
    // Live shows the value.
    if (isS4In && (s & 0xF0) === 0xB0 && d.length >= 3) {
      if (s === 0xBD) feedback(d[1], d[2]);
      S4.emit('s4-cc', (s & 15) + 1, d[1], d[2]);
    }
    if (M.isController(port)) S4.emit('ctrl-midi', port, d);
  }
  // MIDI feedback's own CCs on channel 14 (see above). The routing block's pairs collect in routePending until its
  // 111, which takes them as the table only when all 20 came.
  let routeCh = -1, routePending = [];
  function feedback(cc, v) {
    const fb = M.fb;
    if (cc === 106) {
      clearTimeout(fbTimer);
      routeCh = -1;
      routePending = [];
      Object.assign(fb, { status: 'on', version: v, mem: null, thresh: null, target: null, route: null, routeMissing: null, routeTable: null, helloAt: performance.now() });
    } else if (cc === 107) fb.mem = v;
    else if (cc === 108) fb.thresh = v;
    else if (cc === 109) { fb.target = v; return; }
    else if (cc === 110) { S4.emit('s4-thresh-event', v); return; }
    else if (cc === 111) {
      fb.route = v;
      const t = Array.from(routePending);
      if (t.length === 20 && t.every(Number.isInteger)) fb.routeTable = t;
      routePending = [];
      routeCh = -1;
      S4.emit('s4-route');
      return;
    } else if (cc === 112) { fb.routeMissing = v; return; }
    else if (cc === 113) { routeCh = v < 20 ? v : -1; return; }
    else if (cc === 114) {
      if (routeCh >= 0 && v <= 21) routePending[routeCh] = v;
      routeCh = -1;
      return;
    } else if (cc === 115) { S4.emit('s4-route-event', v); return; }
    else { if (cc >= 102 && cc <= 105) matAt = performance.now(); return; }
    S4.emit('s4-feedback');
  }

  // USB MIDI timestamps jitter by several ms, so fit a line through up to
  // 8 beats of clock ticks (24 per beat) instead of averaging intervals.
  function clock(ts) {
    if (lastTick && ts - lastTick > 250) ticks = [];
    lastTick = ts;
    ticks.push(ts);
    if (ticks.length > 192) ticks.shift();
    if (ticks.length >= 48 && ts - lastTempoEmit > 300) {
      const n = ticks.length;
      let sx = 0, sy = 0, sxx = 0, sxy = 0;
      for (let i = 0; i < n; i++) { const y = ticks[i] - ticks[0]; sx += i; sy += y; sxx += i * i; sxy += i * y; }
      const msPerTick = (n * sxy - sx * sy) / (n * sxx - sx * sx);
      const bpm = Math.round((60000 / (msPerTick * 24)) * 10) / 10;
      lastTempoEmit = ts;
      if (bpm !== M.tempo) { M.tempo = bpm; S4.emit('tempo', bpm); }
    }
  }
  setInterval(() => {
    if (M.tempo != null && performance.now() - lastTick > 800) {
      M.tempo = null; ticks = []; lastTick = 0; S4.emit('tempo', null);
    }
  }, 400);

  // ---------- answer check ----------
  // The S-4 answers a START / STOP with its own START / STOP on its MIDI out. After it drops off USB (USB storage
  // mode, a replug), Chrome can keep a dead port that still reads "connected", and then nothing comes back.
  // A transport mode is checked only once the S-4 has answered it in this browser, so an S-4 that doesn't send
  // START / STOP never raises a false alarm.
  const ANSWER_MS = 1000;
  const answered = S4.store.get('midi.answered', {});
  let waiting = null;
  M.expectAnswer = function (onMiss, at) {
    if (waiting) clearTimeout(waiting.timer);
    const wait = ANSWER_MS + Math.max(0, (at || 0) - performance.now());
    const mode = M.settings.transport;
    waiting = {
      mode, timer: setTimeout(() => {
        waiting = null;
        if (!answered[mode] || !M.connected()) return;
        const tries = M.reopened;
        M.answer = 'none';
        S4.emit('midi-ports');
        M.reopen();
        onMiss(tries);
      }, wait),
    };
  };
  function gotAnswer() {
    if (waiting) {
      clearTimeout(waiting.timer);
      if (!answered[waiting.mode]) { answered[waiting.mode] = true; S4.store.set('midi.answered', answered); }
      waiting = null;
    }
    M.reopened = 0;
    if (M.answer !== 'ok') { M.answer = 'ok'; S4.emit('midi-ports'); }
  }

  // A fresh MIDI access, as a page reload gives (reloading fixed a dead port each time it was seen).
  M.reopen = async function () {
    M.reopened++;
    const old = M.access;
    if (old) {
      old.onstatechange = null;
      for (const p of old.inputs.values()) p.onmidimessage = null;
      await Promise.allSettled([...old.inputs.values(), ...old.outputs.values()].map(p => p.close()));
    }
    await M.init();
  };

  // ---------- monitor log ----------
  M.describe = function (d) {
    const s = d[0];
    if (s === 0xFA) return 'START';
    if (s === 0xFB) return 'CONTINUE';
    if (s === 0xFC) return 'STOP';
    const ch = (s & 15) + 1, t = s & 0xF0;
    if (t === 0xB0) return `CC ${d[1]} = ${d[2]} · CH ${ch}` + (ch === 14 && (d[1] === 3 || d[1] === 9 || (d[1] >= 102 && d[1] <= 115)) ? ' · MIDI feedback' : '');
    if (t === 0x90 && d[2]) return `NOTE ON ${d[1]} ${S4.noteName(d[1])} · VEL ${d[2]} · CH ${ch}`;
    if (t === 0x90 || t === 0x80) return `NOTE OFF ${d[1]} ${S4.noteName(d[1])} · CH ${ch}`;
    if (t === 0xC0) return `PROGRAM ${d[1]} · CH ${ch}`;
    if (t === 0xE0) return `PITCH BEND · CH ${ch}`;
    if (t === 0xD0) return `AFTERTOUCH · CH ${ch}`;
    return [...d].map(b => b.toString(16).padStart(2, '0')).join(' ');
  };
  let logQueued = false;
  function addLog(dir, port, bytes) {
    M.log.push({ t: performance.now(), dir, port, text: M.describe(bytes) });
    if (M.log.length > 200) M.log.splice(0, M.log.length - 200);
    if (!logQueued) { logQueued = true; requestAnimationFrame(() => { logQueued = false; S4.emit('midi-log'); }); }
  }
})(window.S4);
