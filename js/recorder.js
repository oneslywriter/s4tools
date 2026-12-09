'use strict';
// Recorder (Live view): listens to the S-4's main out, the only pair Chrome gets from the S-4's USB audio
// (it offers 2 of the 10 channels: the main pair). It shows the level, records takes to the PC as 24-bit WAVs,
// and starts takes two ways:
//   Threshold: armed, the first sound above the threshold starts a take, either on the PC (with pre-roll, so
//     nothing is cut) or with the S-4's own REC on a track or the main out. An S-4 take misses the first ~45 ms
//     of the sound: its way to the PC, Chrome's 10 ms blocks, the REC note and the S-4's start (VERIFY.md).
//     With threshold REC on the S-4 (device/thresh, through MIDI feedback), the S-4 listens at its own inputs and
//     presses REC itself; for a track it holds the input back 43 ms first, so the take has the whole sound. MAIN
//     has no pre-roll, so a MAIN take may still miss 3-26 ms (measured on tracks without the pre-roll, 2026-12-06).
//     Arming it from here is untested on the S-4 (S4.midi.FB_UNTESTED).
//   Pre-click: 1 or 2 bars at the project's BPM (the Build project), heard on this computer, on the S-4 (its
//     main-out USB pair: no setup there) or only seen. On the downbeat the S-4 gets START (and the REC), sent
//     timestamped, and the take begins; it ends by hand or after a set number of bars, exactly on the bar.
//     Measured with a click at the start of bar 1 (2026-10-22): with the click on the S-4, its bar 1 lands
//     about 7 ms after the click's beat (-8 to +30 ms over 6 runs).
// With audio routing on the S-4 (js/routing.js, untested there) USB 1/2 can carry something other than the main out:
// the bar then names what they carry, and the click on the S-4 warns when the USB inputs have moved. Nothing remaps.
(function (S4) {
  const h = S4.h;
  const R = S4.rec = {
    on: false, armed: false, device: '',
    inS4: false, // the input listened to is the S-4 (found by its name): only then does its audio routing apply
    level: 0, // the meter's level (peak, 0-1, falling 24 dB/s) while listening; Plugins' screens move with it
    settings: Object.assign({
      inId: null, thresh: -30, target: 'pc', hold: 2,
      mode: 'thresh', bars: 1, click: 'local', localOut: '', takeBars: 0,
      listen: 'here', // a threshold take into the S-4: 'here' (the main out, on this computer) | 's4' (at its inputs)
    }, S4.store.get('rec', {})),
  };
  // the click on the S-4 used to need a track in BYPASS; it now goes to the main out
  if (R.settings.click === 'bypass') R.settings.click = 's4';
  delete R.settings.clickTrack;
  const save = () => S4.store.set('rec', R.settings);
  const PRE = 0.5; // seconds of pre-roll for a PC take started by the threshold
  const TARGETS = [
    { value: 'pc', label: 'PC', hint: 'a WAV on this computer' },
    ...[0, 1, 2, 3].map(t => ({ value: 't' + t, label: 'T' + (t + 1), hint: `the S-4 records the track (note ${S4.NOTE.TRACK_REC + t})` })),
    { value: 'main', label: 'MAIN', hint: `the S-4 records its main out (note ${S4.NOTE.MAIN_REC})` },
  ];
  const targetLabel = v => (TARGETS.find(x => x.value === v) || TARGETS[0]).label;
  const lin = db => Math.pow(10, db / 20);
  R.bpm = () => { const p = S4.follow && S4.follow.project(); return (p && p.bpm) || 120; };

  let stream = null, sr = 48000, take = null; // take = { target, auto, count, date, quiet, blocks }
  let ring = []; // the last PRE seconds of blocks, for a threshold PC take
  let count = null; // a pre-click under way: { t0, beat, n, down, timers, click }
  const peak = [0, 0]; // highest sample since the meter last drew

  // ---------- devices ----------
  const listDevices = async kind => (await navigator.mediaDevices.enumerateDevices())
    .filter(d => d.kind === kind && !/^(default|communications)$/.test(d.deviceId));
  // On Windows the S-4's audio shows up as "Source/Sink"
  const isS4 = d => /source\/sink|(^|[^a-z0-9])s-?4([^a-z0-9]|$)|torso/i.test(d.label);
  async function devices(kind) {
    let list = await listDevices(kind);
    if (list.length && !list.some(d => d.label)) { // no names before microphone access is granted
      const s = await navigator.mediaDevices.getUserMedia({ audio: true });
      s.getTracks().forEach(t => t.stop());
      list = await listDevices(kind);
    }
    return list;
  }

  // ---------- input ----------
  R.start = async function () {
    if (R.on) return true;
    if (typeof MediaStreamTrackProcessor !== 'function') { S4.toast('Recording needs Chrome or Edge', 'err'); return false; }
    let dev;
    try {
      const list = await devices('audioinput');
      dev = list.find(d => d.deviceId === R.settings.inId) || list.find(isS4);
      if (!dev) { S4.toast('The S-4\'s audio input isn\'t there. Connect it over USB, or choose the input with the arrow next to the meter.', 'err'); return false; }
      stream = await navigator.mediaDevices.getUserMedia({ audio: {
        deviceId: { exact: dev.deviceId }, channelCount: 2, echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
    } catch (e) {
      S4.toast(e && e.name === 'NotAllowedError' ? 'This page may not use audio inputs. Allow the microphone for it in Chrome\'s site settings and try again.'
        : 'The S-4\'s audio input didn\'t open: ' + (e && e.message), 'err');
      return false;
    }
    R.on = true;
    R.device = dev.label;
    R.inS4 = isS4(dev);
    const heard = routed();
    if (heard) S4.toast(`Audio routing on the S-4${routeU()} sends ${heard.l} / ${heard.r} on USB 1/2, which is what s4tools hears, not the main out.`);
    const track = stream.getAudioTracks()[0];
    track.addEventListener('ended', () => R.stop());
    pump(new MediaStreamTrackProcessor({ track }).readable.getReader());
    last = 0;
    requestAnimationFrame(draw);
    S4.emit('rec');
    return true;
  };

  R.stop = function () {
    if (!R.on) return;
    if (count) cancelCount();
    if (take) R.stopTake();
    R.armed = false;
    R.on = false;
    if (stream) stream.getTracks().forEach(t => t.stop());
    stream = null;
    ring = [];
    R.level = 0;
    S4.emit('rec');
  };

  async function pump(reader) {
    for (;;) {
      let r;
      try { r = await reader.read(); } catch (e) { break; }
      if (r.done) break;
      block(r.value);
    }
    R.stop();
  }

  // Each block Chrome delivers (10 ms): meter, recording, threshold.
  function block(ad) {
    const n = ad.numberOfFrames, chans = [];
    let pk = 0;
    for (let c = 0; c < 2; c++) {
      const b = new Float32Array(n);
      ad.copyTo(b, { planeIndex: Math.min(c, ad.numberOfChannels - 1), format: 'f32-planar' });
      let p = 0;
      for (let i = 0; i < n; i++) { const v = b[i] < 0 ? -b[i] : b[i]; if (v > p) p = v; }
      if (p > peak[c]) peak[c] = p;
      if (p > pk) pk = p;
      chans.push(b);
    }
    sr = ad.sampleRate;
    ad.close();
    if (take && take.target === 'pc') take.blocks.push(chans);
    else {
      ring.push(chans);
      while (ring.length > 1 && ring.length * n > PRE * sr) ring.shift();
    }
    const thr = lin(R.settings.thresh);
    if (R.armed && !take && pk >= thr) fire();
    else if (take && take.auto && R.settings.hold > 0) {
      take.quiet = pk >= thr ? 0 : take.quiet + n / sr;
      if (take.quiet >= R.settings.hold) R.stopTake();
    }
  }

  // ---------- takes ----------
  // at: a performance.now() time to send the REC at (timestamped MIDI); now when left out
  const s4Rec = (target, at) => {
    const id = target === 'main' ? 'btn.rec' : 'btn.trec.' + target.slice(1);
    S4.ctl.press(id, true, { at });
    S4.ctl.press(id, false);
  };

  function fire() {
    R.armed = false;
    const target = R.settings.target;
    if (target !== 'pc') s4Rec(target); // first, before anything else delays it
    take = { target, auto: true, date: new Date(), quiet: 0, blocks: target === 'pc' ? ring.splice(0) : null };
    S4.emit('rec');
  }

  R.stopTake = function (at) {
    const tk = take;
    if (!tk) return;
    take = null;
    if (tk.timer) clearTimeout(tk.timer);
    if (tk.target === 'pc') savePc(tk);
    else s4Rec(tk.target, at);
    S4.emit('rec');
  };

  R.toggleRec = async function () {
    if (take && take.target === 'pc' && !take.count) return R.stopTake();
    if (take || R.armed || count || R.remote) return;
    if (!(await R.start())) return;
    take = { target: 'pc', auto: false, date: new Date(), quiet: 0, blocks: [] };
    S4.emit('rec');
  };

  R.toggleArm = async function () {
    if (R.remote) return stopRemote();
    if (take && take.auto) return R.stopTake();
    if (R.armed) { R.armed = false; S4.emit('rec'); return; }
    if (take || count) return;
    const target = R.settings.target;
    if (target !== 'pc' && !S4.midi.connected()) return S4.toast('There is no MIDI connection to the S-4, so it can\'t be told to record', 'err');
    if (onS4()) return armRemote(target);
    if (!(await R.start())) return;
    if (target !== 'pc' && !S4.state.playing) S4.ctl.setPlaying(true, true); // the S-4 only records while it plays
    R.armed = true;
    S4.emit('rec');
  };

  function savePc(tk) {
    const n = tk.blocks.reduce((a, b) => a + b[0].length, 0);
    if (!n) return;
    const chs = [0, 1].map(c => {
      const out = new Float32Array(n);
      let o = 0;
      tk.blocks.forEach(b => { out.set(b[c], o); o += b[c].length; });
      return out;
    });
    const d = tk.date, p = x => String(x).padStart(2, '0');
    const name = `s4 main ${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}.${p(d.getMinutes())}.${p(d.getSeconds())}.wav`;
    S4.download(new Blob([S4.audio.encodeWav(chs, sr, 24)], { type: 'audio/wav' }), name);
    S4.toast(`${name} saved (${(n / sr).toFixed(1)} s)`);
  }

  // ---------- threshold REC on the S-4 ----------
  // MIDI feedback on the S-4 runs s4-thresh for one take when s4tools arms it (S4.midi.armOnS4): it listens at the
  // S-4's inputs and presses REC itself, and for a track it holds the input back 43 ms while it waits, so the take has
  // the whole sound. s4tools keeps the run alive every R.KEEP and follows what the S-4 reports (S4.midi.fb): Live's
  // REC buttons show the take. The S-4 ends a run itself when s4tools goes quiet for 90 s, when USB goes, when the S-4
  // app restarts, and after a 10-minute take. REC stays a toggle that nothing reads back, as when s4tools sends it.
  // Keepalives get no answer, so s4tools also asks the S-4 for its state every R.CHECK while a run is on: a MIDI
  // feedback that has gone (removed, or killed, s4-thresh then ending the take itself) would otherwise leave the run
  // showing here. One unanswered ask can be MIDI feedback held up by a look at the app's memory (a project load); after
  // a second, it asks as Check does, and no answer within FB_WAIT is lost contact: 2 × R.CHECK + FB_WAIT at most.
  // When the S-4's ports go and come back (a quick replug, or Chrome's port list changing), the run stays as it was
  // for R.LOST: the answer to the ask that follows says whether it is still there (the S-4 ends a run itself once its
  // USB connection has been gone 3 s).
  // R.remote: null | { mine, state: 'arming' | 'armed' | 'recording', target, db, date, timer, ended, stopping, lost }
  //   mine: armed from this window; db: the threshold it was armed with; ended: an event or a stop said the run is
  //   over, so the S-4's next 108 of 2 or less ends it here quietly (a 108 of 3 or 4 once a stop's wait is over
  //   clears it: that stop never got there); stopping: a stop is on its way (see stopRemote); lost: the S-4's ports
  //   went, and it hasn't reported the run since
  R.remote = null;
  R.ARM_WAIT = 3000; // ms for the S-4 to report it armed
  R.KEEP = 5000; // ms between keepalives
  R.CHECK = 30000; // ms between asks while a run is on
  R.LOST = 5000; // ms for the S-4 to report the run again after its ports went
  const untested = () => (S4.midi.FB_UNTESTED ? ' (untested)' : '');
  const avail = () => S4.midi.fbOn() && S4.midi.fb.thresh >= 2;
  const onS4 = () => { const s = R.settings; return s.mode === 'thresh' && s.target !== 'pc' && s.listen === 's4' && avail(); };
  const recId = t => (t === 'main' ? 'btn.rec' : 'btn.trec.' + t.slice(1));
  let keep = 0, tick = 0, check = 0;

  function watchRemote() {
    let asked = 0;
    clearInterval(check);
    check = setInterval(() => {
      const rm = R.remote;
      if (!rm) return clearInterval(check);
      if (rm.state === 'arming' || rm.stopping) return; // each has its own wait
      const missed = asked > 0 && S4.midi.fb.helloAt < asked;
      asked = performance.now();
      S4.midi.requestState(missed);
    }, R.CHECK);
  }

  function armRemote(target) {
    const s = R.settings;
    if (!S4.state.playing) S4.ctl.setPlaying(true, true); // the S-4 only records while it plays
    if (!S4.midi.armOnS4(target, s.thresh, s.hold)) return;
    const rm = R.remote = { mine: true, state: 'arming', target, db: s.thresh };
    watchRemote();
    rm.timer = setTimeout(() => {
      if (R.remote !== rm || rm.state !== 'arming') return;
      S4.toast('The S-4 didn\'t arm threshold REC. Settings › MIDI ports › MIDI feedback says whether it answers.', 'err');
      stopRemote(); // it may still have armed: a report that comes late is this run's, not another window's
    }, R.ARM_WAIT);
    clearInterval(keep);
    keep = setInterval(() => { if (R.remote && R.remote.mine) S4.midi.keepS4(); else clearInterval(keep); }, R.KEEP);
    S4.emit('rec');
  }

  // Stop, from any window, or cancel an arm. The run stays here until the S-4 says it is over (108 of 2 or less), as
  // the S-4 answers in order: an arm it took just before the stop still reports 108 = 3, and that is this run ending,
  // not another window's. Without an answer within ARM_WAIT, Check asks the S-4 where it is: the run then shows as
  // the S-4 reports it, and ends here when nothing answers.
  function stopRemote() {
    const rm = R.remote;
    if (!rm || rm.stopping) return;
    clearTimeout(rm.timer);
    if (!S4.midi.stopOnS4()) { endRemote(); S4.emit('rec'); return; }
    rm.stopping = rm.ended = true;
    rm.timer = setTimeout(() => {
      if (R.remote !== rm) return;
      rm.stopping = false;
      S4.midi.requestState(true);
      S4.emit('rec');
    }, R.ARM_WAIT);
    S4.emit('rec');
  }

  function endRemote() {
    const rm = R.remote;
    if (!rm) return;
    clearTimeout(rm.timer);
    clearTimeout(rm.lost);
    clearInterval(keep);
    clearInterval(tick);
    clearInterval(check);
    if (rm.state === 'recording') S4.ctl.markRec(recId(rm.target), false);
    R.remote = null;
  }

  function lostRemote() {
    endRemote();
    S4.toast('Lost contact with threshold REC on the S-4. If it was recording, check the S-4.', 'err');
  }

  // what the S-4 reports: a run armed or recording (from here or from another window), or none. The bar redraws
  // either way, as whether the S-4 offers threshold REC may have changed.
  function syncRemote() {
    const fb = S4.midi.fb;
    let rm = R.remote;
    if (!S4.midi.fbOn()) {
      // the S-4's ports changed and it is being asked again (M.refresh): wait R.LOST for its answer, keeping the
      // run and this window's keepalive. No answer (none, or an older MIDI feedback) is lost contact.
      if (rm && (fb.status === 'unknown' || fb.status === 'asking')) {
        if (!rm.lost) rm.lost = setTimeout(() => { if (R.remote === rm && !S4.midi.fbOn()) { lostRemote(); S4.emit('rec'); } }, R.LOST);
      } else if (rm) lostRemote();
    } else if (fb.thresh === 3 || fb.thresh === 4) {
      if (rm && rm.lost) { clearTimeout(rm.lost); rm.lost = 0; } // still there, and still this window's if it was
      const target = fb.target === 0 ? 'main' : fb.target >= 1 && fb.target <= 4 ? 't' + (fb.target - 1) : rm ? rm.target : R.settings.target;
      if (!rm) { rm = R.remote = { mine: false, state: 'armed', target }; watchRemote(); }
      if (!rm.stopping) { // the S-4 armed it, or a stop never got there; a stop on its way keeps its own wait
        clearTimeout(rm.timer);
        rm.ended = false;
      }
      const rec = fb.thresh === 4, was = rm.state === 'recording';
      rm.target = target;
      if (rec && !was) {
        rm.date = new Date();
        S4.ctl.markRec(recId(target), true);
        tick = setInterval(() => { if (els.status) setStatus(); }, 200); // the take's seconds
      } else if (was && !rec) {
        S4.ctl.markRec(recId(target), false);
        clearInterval(tick);
      }
      rm.state = rec ? 'recording' : 'armed';
    } else if (rm && fb.thresh != null && rm.lost) {
      lostRemote(); // it ended on the S-4 while the ports were away (the USB connection went, say)
    } else if (rm && fb.thresh != null && (rm.state !== 'arming' || rm.ended)) {
      // with no event and no stop to explain it (MIDI feedback restarted, say: its hello then reports no run)
      if (!rm.ended) {
        S4.toast('Threshold REC on the S-4 isn\'t armed any more, and the S-4 didn\'t say why.'
          + (rm.state === 'recording' ? ` Check the take on ${targetLabel(rm.target)} on the S-4.` : ''), 'err');
      }
      endRemote();
    }
    S4.emit('rec');
  }
  S4.on('s4-feedback', syncRemote);

  // MIDI feedback's events (CC 110), ahead of the state they lead to. A refusal is for the window that armed.
  const REFUSED = {
    10: 'The S-4 didn\'t take the threshold REC settings.',
    11: 'Threshold REC on the S-4 is armed already, maybe from another window. Stop it first.',
    12: 'Threshold REC is switched off or not installed on the S-4.',
    13: 'Threshold REC on the S-4 couldn\'t start: the S-4 app isn\'t running.',
  };
  S4.on('s4-thresh-event', code => {
    const rm = R.remote;
    if (!rm || code === 1) return;
    if (REFUSED[code]) {
      if (!rm.mine || rm.state !== 'arming') return;
      if (code === 11) rm.mine = false; // the run that is there is another window's: it reports next
      else rm.ended = true;
      if (!rm.stopping) S4.toast(REFUSED[code], 'err'); // not for an arm cancelled here already
      return;
    }
    rm.ended = true;
    const tg = targetLabel(rm.target), rec = rm.state === 'recording', ended = rec ? ` It sent REC to end the take on ${tg}.` : '';
    // s4-thresh died (21, 22): MAIN has no input of its own held back
    const died = 'Threshold REC on the S-4 stopped unexpectedly.' + (rec ? ' MIDI feedback sent REC to end the take: check the S-4.' : '');
    const msg = {
      4: 'Threshold REC on the S-4 ended: s4tools went quiet for 90 s.' + ended,
      5: 'Threshold REC on the S-4 ended: the USB connection went.' + ended,
      6: 'Threshold REC on the S-4 ended: the S-4 app restarted.',
      7: `The take on ${tg} reached 10 minutes, so the S-4 ended it.`,
      8: 'Threshold REC on the S-4 ended: MIDI feedback stopped on the S-4 (restarted, updated or removed).' + ended,
      20: 'Threshold REC on the S-4 stopped with an error. Its log on the S-4: /tmp/s4-midi-bridge.log',
      21: rm.target === 'main' ? died
        : `Threshold REC on the S-4 stopped unexpectedly. MIDI feedback put ${tg}'s input back` + (rec ? ' and sent REC to end the take: check the S-4.' : '.'),
      // the input isn't back, or MIDI feedback can't tell: the track may hear nothing until the S-4 restarts
      22: rm.target === 'main' ? died
        : `Threshold REC on the S-4 stopped unexpectedly, and MIDI feedback couldn't put ${tg}'s input back` + (rec ? ', though it sent REC to end the take' : '')
          + `: ${tg} may get no input. Save, then restart the S-4. Its log on the S-4: /tmp/s4-midi-bridge.log`,
    }[code];
    if (msg) S4.toast(msg, code === 7 ? undefined : 'err');
  });

  // a window that armed and goes away stops the run, rather than leave it to the 90 s keepalive
  addEventListener('pagehide', () => { if (R.remote && R.remote.mine) S4.midi.stopOnS4(true); });

  // ---------- pre-click ----------
  // The click: on this computer (an output picked here), on the S-4 (the USB pair of its main out, as Play on
  // numbers them), or none. Each pre-click opens its own audio connection (one kept open between pre-clicks landed
  // the S-4's bar 1 about 20 ms later on average, measured 2026-10-22). The stream to the S-4 starts and ends with
  // silence, so the S-4 doesn't keep replaying a piece of click (it loops the last 1024 samples it got).
  async function clickOut() {
    const mode = R.settings.click;
    if (mode === 'visual') return null;
    let sinkId = R.settings.localOut || '';
    if (mode === 's4') {
      if (S4.route.inMoved()) S4.toast(`Audio routing on the S-4${routeU()} has moved some of its USB inputs, so the click on the S-4 may not reach its main out.`, 'err');
      const out = (await devices('audiooutput')).find(isS4);
      if (!out) { S4.toast('The S-4\'s audio output isn\'t there, so the pre-click is silent', 'err'); return null; }
      sinkId = out.deviceId;
    }
    const ctx = new AudioContext(sinkId ? { sampleRate: 48000, sinkId, latencyHint: 'interactive' } : { sampleRate: 48000, latencyHint: 'interactive' });
    await Promise.race([ctx.resume(), new Promise(r => setTimeout(r, 1000))]);
    if (ctx.state !== 'running') { ctx.close(); S4.toast('This computer\'s audio didn\'t start, so the pre-click is silent', 'err'); return null; }
    const dest = ctx.createGain(); // muted to cancel the clicks still to come
    if (mode === 's4') {
      const n = ctx.destination.maxChannelCount;
      ctx.destination.channelCount = n;
      ctx.destination.channelInterpretation = 'discrete';
      const merger = ctx.createChannelMerger(n);
      merger.connect(ctx.destination);
      const main = S4.hw.ORDERS[S4.hw.order()].master;
      dest.connect(merger, 0, main);
      dest.connect(merger, 0, main + 1);
      const sil = ctx.createConstantSource();
      sil.offset.value = 0;
      sil.connect(merger, 0, 0);
      sil.start();
    } else dest.connect(ctx.destination);
    // the output's timestamp is what lines the clicks up with the timestamped MIDI: wait for it
    for (let i = 0; i < 15 && !(ctx.getOutputTimestamp().performanceTime > 0); i++) await new Promise(r => setTimeout(r, 20));
    // wall clock (performance.now) -> this context's time, through what the output is playing right now
    const at = w => {
      const ts = ctx.getOutputTimestamp();
      return ts.performanceTime > 0 ? ts.contextTime + (w - ts.performanceTime) / 1000 : ctx.currentTime + (w - performance.now()) / 1000;
    };
    return { ctx, dest, at };
  }
  function click(c, w, accent) {
    const t = c.at(w);
    if (t <= c.ctx.currentTime) return;
    const o = c.ctx.createOscillator(), g = c.ctx.createGain();
    o.frequency.value = accent ? 2000 : 1000;
    g.gain.setValueAtTime(0, t);
    g.gain.linearRampToValueAtTime(accent ? 0.5 : 0.3, t + 0.001);
    g.gain.exponentialRampToValueAtTime(0.001, t + 0.05);
    o.connect(g);
    g.connect(c.dest);
    o.start(t);
    o.stop(t + 0.06);
  }

  R.toggleCount = async function () {
    if (count) return cancelCount();
    if (take && take.count) return R.stopTake();
    if (take || R.armed || R.remote) return;
    const target = R.settings.target, midi = S4.midi.connected();
    if (target !== 'pc' && !midi) return S4.toast('There is no MIDI connection to the S-4, so it can\'t be told to record', 'err');
    if (midi && S4.state.playing) return S4.toast('Stop the S-4 first: the pre-click starts it on the first beat', 'err');
    if (!(await R.start())) return;
    const c = await clickOut();
    const beat = 60000 / R.bpm(), n = R.settings.bars * 4;
    const t0 = performance.now() + 300, down = t0 + n * beat;
    count = { t0, beat, n, down, timers: [], click: c };
    count.timers.push(setInterval(showCount, 20)); // cleared with the timers (clearTimeout clears intervals too)
    if (c) for (let k = 0; k < n; k++) click(c, t0 + k * beat, k % 4 === 0);
    // shortly before the downbeat: START and the REC go out timestamped for it, and the take begins
    count.timers.push(setTimeout(() => {
      const cn = count;
      count = null;
      cn.timers.forEach(clearTimeout);
      if (midi) S4.ctl.setPlaying(true, true, down);
      if (target !== 'pc') s4Rec(target, down + 2);
      take = { target, count: true, date: new Date(Date.now() + (down - performance.now())), blocks: target === 'pc' ? [] : null };
      const bars = R.settings.takeBars;
      if (bars > 0) {
        const end = down + bars * 4 * cn.beat;
        // a PC take runs 120 ms past the bar, as the S-4's sound reaches the PC 20-60 ms after it plays (measured);
        // an S-4 take gets its REC timestamped for the bar
        take.timer = setTimeout(() => R.stopTake(target === 'pc' ? undefined : end), end - performance.now() - (target === 'pc' ? -120 : 30));
      }
      setTimeout(() => { if (cn.click) cn.click.ctx.close(); }, 600);
      S4.emit('rec');
    }, Math.max(0, down - performance.now() - 30)));
    S4.emit('rec');
  };
  function cancelCount() {
    const cn = count;
    if (!cn) return;
    count = null;
    cn.timers.forEach(clearTimeout);
    if (cn.click) {
      cn.click.dest.gain.value = 0; // the stream ends on silence, so the S-4 doesn't loop a click
      setTimeout(() => cn.click.ctx.close(), 300);
    }
    S4.emit('rec');
  }
  const countLeft = () => (count ? S4.clamp(count.n - Math.floor((performance.now() - count.t0) / count.beat), 1, count.n) : 0);
  function showCount() {
    if (!count) return;
    const left = String(countLeft());
    if (els.go.textContent !== left) { els.go.textContent = left; setStatus(); }
    els.go.classList.toggle('beat1', performance.now() >= count.t0 && (count.n - +left) % 4 === 0);
  }

  // ---------- bar ----------
  const els = {};
  const shown = [0, 0]; // meter ballistics: instant rise, fall 24 dB/s
  let last = 0;
  const pos = x => S4.clamp((20 * Math.log10(x || 1e-9) + 60) / 60, 0, 1); // -60..0 dBFS across the meter
  function draw(now) {
    if (!R.on) { R.level = 0; els.fills.forEach(f => { f.style.width = '0'; }); return; }
    const dt = last ? (now - last) / 1000 : 0;
    last = now;
    for (let c = 0; c < 2; c++) {
      shown[c] = Math.max(peak[c], shown[c] * Math.pow(10, (-24 * dt) / 20));
      peak[c] = 0;
      els.fills[c].style.width = pos(shown[c]) * 100 + '%';
      els.fills[c].classList.toggle('over', R.settings.mode === 'thresh' && shown[c] >= lin(R.settings.thresh));
      els.fills[c].classList.toggle('clip', shown[c] >= 0.999);
    }
    R.level = Math.max(shown[0], shown[1]);
    if (take && !count) setStatus();
    requestAnimationFrame(draw);
  }

  const clickText = () => {
    const s = R.settings;
    return s.click === 'visual' ? 'no click' : s.click === 's4' ? 'click on the S-4' : 'click here';
  };
  const setStatus = () => { els.status.textContent = els.status.title = statusText(); };
  // audio routing on the S-4: ' (untested)' while it is
  const routeU = () => (S4.midi.ROUTE_UNTESTED ? ' (untested)' : '');
  // what audio routing on the S-4 makes USB 1/2 carry (S4.route.heard), for the input listened to: nothing when that
  // isn't the S-4 (Listen to can be any input). While a hello's routing block is on its way (S4.route.settling) it
  // stays as it was, so the bar doesn't flicker.
  let heardWas = null;
  const routed = () => {
    const heard = S4.route.settling() ? heardWas : (heardWas = S4.route.heard());
    return R.on && !R.inS4 ? null : heard;
  };
  function statusText() {
    const s = R.settings, tg = s.target, rm = R.remote, heard = routed();
    if (rm) {
      const tl = targetLabel(rm.target);
      if (rm.stopping) return 'Stopping threshold REC on the S-4…';
      if (rm.state === 'arming') return 'Arming the S-4…';
      if (rm.state === 'recording') return `The S-4 is recording ${tl} · ${((Date.now() - rm.date) / 1000).toFixed(1)} s`;
      return rm.mine ? `Armed on the S-4: waiting for sound above ${rm.db} dB at its inputs, then REC on ${tl}` : `Armed on the S-4 from another window: REC on ${tl} when sound arrives`;
    }
    if (!take && !R.armed && !count && onS4()) return `On the S-4${untested()}: it listens at its inputs. ${tg === 'main' ? 'MAIN' : 'TRACK'} RECORD quantisation at NONE`;
    if (count) return `Pre-click: ${countLeft()} · ${R.bpm()} bpm`;
    if (take) {
      const sec = ((Date.now() - take.date) / 1000).toFixed(1) + ' s';
      return take.target === 'pc' ? `Recording ${heard ? heard.l + ' / ' + heard.r : 'the main out'} here · ${sec}` : `The S-4 is recording ${targetLabel(take.target)} · ${sec}`;
    }
    if (R.armed) return `Waiting for sound above ${s.thresh} dB, then ${tg === 'pc' ? 'recording here' : 'REC on ' + targetLabel(tg)}`;
    if (!R.on) return 'Not listening. Click the meter to start.';
    // listening, nothing under way: a routing on the S-4 sends something else than the main out on USB 1/2
    if (heard) return `Hearing ${heard.l} / ${heard.r}, not the main out (audio routing on the S-4${S4.midi.ROUTE_UNTESTED ? ', untested' : ''})`;
    if (s.mode === 'count') return `${R.bpm()} bpm, from the Build project. Then START${tg === 'pc' ? '' : ' and REC on ' + targetLabel(tg)}`;
    if (tg === 'pc') return R.device;
    return tg === 'main' ? 'On the S-4: MAIN RECORD quantisation at NONE' : `On the S-4: MON on for ${targetLabel(tg)}, TRACK RECORD quantisation at NONE`;
  }

  R.bar = function () {
    const thrMark = h('i', { class: 'rec-thr' });
    els.fills = [h('i', { class: 'rec-fill' }), h('i', { class: 'rec-fill' })];
    els.status = h('span', { class: 'rec-status' });
    const s = R.settings;
    const set = (k, v) => { s[k] = v; save(); render(); };
    const modeSeg = h('div', { class: 'seg mini rec-mode' });
    const meter = h('button', { class: 'rec-meter', title: 'The S-4\'s main out, -60 to 0 dB. Click to start or stop listening.',
      onclick: () => (R.on ? R.stop() : R.start()) },
    h('span', { class: 'rec-ch' }, els.fills[0]), h('span', { class: 'rec-ch' }, els.fills[1]), thrMark);
    const inBtn = h('button', { class: 'ib sm', title: 'What to listen to', onclick: async () => {
      let list;
      try { list = await devices('audioinput'); } catch (e) { return S4.toast('The inputs can only be listed once the page may use the microphone', 'err'); }
      S4.menu(inBtn, [{ head: 'Listen to' }, { label: 'The S-4 (found by its name)', checked: !s.inId, value: null },
        ...list.map(d => ({ label: d.label || 'Input', checked: d.deviceId === s.inId, value: d.deviceId }))], v => {
        set('inId', v);
        if (R.on) { R.stop(); R.start(); }
      });
    } }, S4.icon('chev'));
    const thr = S4.knob({
      label: 'Threshold', ccLabel: 'A take starts when the sound goes above this level', get: () => s.thresh, set: v => set('thresh', v),
      min: -60, max: 0, step: 1, def: -30, fmt: v => v + ' dB', parse: t => { const v = parseFloat(t); return isFinite(v) ? S4.clamp(Math.round(-Math.abs(v)), -60, 0) : null; },
    }, { size: 'inline' });
    const countBtn = h('button', { class: 'btn rec-count', title: 'How long the pre-click is, and where its click plays', onclick: async () => {
      let outs = [];
      try { outs = await devices('audiooutput'); } catch (e) { /* listed without names */ }
      S4.menu(countBtn, [
        { head: `Pre-click at ${R.bpm()} bpm (the Build project's tempo)` },
        ...[1, 2].map(b => ({ label: b === 1 ? '1 bar' : '2 bars', checked: s.bars === b, action: () => set('bars', b) })),
        { head: 'Click' },
        { label: 'Here: the default output', checked: s.click === 'local' && !s.localOut, action: () => { s.localOut = ''; set('click', 'local'); } },
        ...outs.filter(d => !isS4(d)).map(d => ({ label: 'Here: ' + (d.label || 'an output without a name'), checked: s.click === 'local' && s.localOut === d.deviceId, action: () => { s.localOut = d.deviceId; set('click', 'local'); } })),
        { label: 'On the S-4', hint: 'out of its main out', checked: s.click === 's4', action: () => set('click', 's4') },
        { label: 'None: the countdown only', checked: s.click === 'visual', action: () => set('click', 'visual') },
      ]);
    } });
    const hold = S4.knob({
      label: 'Stops after', ccLabel: 'A take that sound started stops after this much quiet (0: you stop it)', get: () => s.hold, set: v => set('hold', v),
      min: 0, max: 10, step: 0.5, def: 2, fmt: v => (v ? v + ' s quiet' : 'you stop it'),
    }, { size: 'inline' });
    const len = S4.knob({
      label: 'Length', ccLabel: 'How long a counted-in take runs (0: until you stop it)', get: () => s.takeBars, set: v => set('takeBars', v),
      min: 0, max: 16, step: 1, def: 0, fmt: v => (v ? v + (v === 1 ? ' bar' : ' bars') : 'you stop it'),
    }, { size: 'inline' });
    const recBtn = h('button', { class: 'btn rec-pc', onclick: () => R.toggleRec() });
    const tgtBtn = h('button', { class: 'btn rec-tgt', onclick: () => {
      const fb = S4.midi.fb, items = [{ head: 'Record into' }, ...TARGETS.map(x => ({ label: x.label, hint: x.hint, checked: x.value === s.target, value: x.value }))];
      // threshold REC on the S-4, once the S-4 reports it installed
      if (s.mode === 'thresh' && S4.midi.fbOn() && fb.thresh >= 1) {
        const off = fb.thresh === 1, pc = s.target === 'pc', there = onS4();
        items.push({ head: 'Listen for sound' },
          { label: 'Here, on the main out', hint: pc ? '' : 'the S-4 misses about 45 ms', checked: !there, action: () => set('listen', 'here') },
          { label: 'On the S-4, at its inputs', hint: off ? 'switched off on the S-4' : pc ? 'for T1-T4 and MAIN' : S4.midi.FB_UNTESTED ? 'untested' : '',
            disabled: off || pc, checked: there, action: () => set('listen', 's4') });
      }
      S4.menu(tgtBtn, items, v => set('target', v));
    } });
    const monSlot = h('span', { class: 'rec-mon' });
    const go = els.go = h('button', { class: 'btn rec-arm', onclick: () => (s.mode === 'count' && !R.remote ? R.toggleCount() : R.toggleArm()) });
    const slotA = h('span', { class: 'rec-slot' }), slotB = h('span', { class: 'rec-slot' });
    const el = h('div', { class: 'recbar' },
      modeSeg,
      h('div', { class: 'rec-in' }, h('div', { class: 'rec-in-top' }, meter, inBtn), els.status),
      slotA,
      h('span', { class: 'rec-sep' }),
      recBtn,
      h('span', { class: 'rec-sep' }),
      tgtBtn, monSlot, slotB, go);

    function render() {
      const tg = s.target, cnt = s.mode === 'count', pcTake = take && take.target === 'pc' && !take.auto && !take.count;
      const rm = R.remote, busy = !!(take || R.armed || count || rm), heard = routed();
      const remote = !!rm || (!busy && onS4()); // the go button is threshold REC on the S-4's
      el.classList.toggle('on-s4', remote); // the S-4 listens itself: the meter gives up the width its labels take
      modeSeg.replaceChildren(...[['thresh', 'Threshold'], ['count', 'Pre-click']].map(([v, label]) => h('button', {
        class: s.mode === v ? 'on' : '', disabled: busy || null, onclick: () => set('mode', v),
      }, label)));
      thrMark.style.display = cnt ? 'none' : '';
      thrMark.style.left = ((s.thresh + 60) / 60) * 100 + '%';
      meter.classList.toggle('on', R.on);
      meter.title = heard ? `What the S-4 sends on USB 1/2: ${heard.l} / ${heard.r}, set by audio routing on the S-4${routeU()}. -60 to 0 dB. Click to start or stop listening.`
        : 'The S-4\'s main out, -60 to 0 dB. Click to start or stop listening.';
      slotA.replaceChildren(cnt ? countBtn : thr);
      slotB.replaceChildren(cnt ? len : hold);
      countBtn.replaceChildren(`${s.bars} bar${s.bars > 1 ? 's' : ''} · ${clickText()}`, S4.icon('chev'));
      recBtn.replaceChildren(h('i', { class: 'dot rec' }), pcTake ? 'Stop' : 'Record to PC');
      recBtn.classList.toggle('recording', !!pcTake);
      recBtn.disabled = busy && !pcTake;
      recBtn.title = pcTake ? 'Stop, and save the WAV' : heard ? `Record what the S-4 sends on USB 1/2 (${heard.l} / ${heard.r}, set by audio routing on the S-4) into a WAV on this computer, starting now`
        : 'Record the S-4\'s main out into a WAV on this computer, starting now';
      tgtBtn.replaceChildren('→ ' + targetLabel(rm ? rm.target : tg) + (remote ? ' · S-4' : ''), S4.icon('chev'));
      tgtBtn.disabled = !!rm;
      tgtBtn.title = remote ? `Where the take is recorded. The S-4 listens for the sound itself (threshold REC on the S-4${S4.midi.FB_UNTESTED ? ', untested' : ''}).`
        : 'Where an armed or counted-in take is recorded';
      // MON lets the sound reach the main out, where this computer listens; the S-4 listens at its inputs itself
      monSlot.replaceChildren(/^t\d$/.test(tg) && !remote ? S4.tbutton('btn.mon.' + tg.slice(1), [S4.icon('mon'), 'MON'], { cls: 'sm', title: `Monitor ${targetLabel(tg)}: it passes its input while it waits` }) : '');
      const ownTake = take && (cnt ? take.count : take.auto);
      const rs = rm ? (rm.stopping ? 'stopping' : rm.state) : '';
      go.classList.toggle('armed', remote ? rs === 'armed' : R.armed || !!count);
      if (!count) go.classList.remove('beat1');
      go.classList.toggle('recording', remote ? rs === 'recording' : !!ownTake);
      go.disabled = remote ? rs === 'stopping' : !!(take && !ownTake);
      if (remote) {
        go.replaceChildren(rs === 'stopping' ? 'Stopping…' : rs === 'recording' ? 'Stop take' : rs === 'armed' ? 'Armed' : rs === 'arming' ? 'Arming…' : 'Arm');
        go.title = rs === 'stopping' ? 'Waiting for the S-4 to stop' : rs === 'recording' ? 'Stop the take' : rs === 'armed' ? 'Stop waiting' : rs === 'arming' ? 'Cancel' : tg === 'main'
          ? `Arm threshold REC on the S-4${untested()}: the S-4 listens at its inputs and presses MAIN RECORD itself. Starts the S-4 if it is stopped.`
          : `Arm threshold REC on the S-4${untested()}: the S-4 listens at its inputs and presses REC on ${targetLabel(tg)} itself. While it waits, ${targetLabel(tg)} hears its input 43 ms late, so the take has the whole sound. Starts the S-4 if it is stopped.`;
      } else if (cnt) {
        go.replaceChildren(ownTake ? 'Stop take' : count ? String(countLeft()) : 'Pre-click');
        go.title = ownTake ? 'Stop the take' : count ? 'Cancel the pre-click'
          : `A pre-click of ${s.bars} bar${s.bars > 1 ? 's' : ''} at ${R.bpm()} bpm; on the first beat the S-4 starts${tg === 'pc' ? ' and its main out is recorded here' : ' and REC goes to ' + targetLabel(tg)}. Stop the S-4 before you start.`;
      } else {
        go.replaceChildren(ownTake ? 'Stop take' : R.armed ? 'Armed' : 'Arm');
        go.title = ownTake ? 'Stop the take' : R.armed ? 'Stop waiting' : tg === 'pc'
          ? 'Wait for sound, then record it here, from half a second before it started'
          : 'Wait for sound, then send REC to the S-4 (starting it if it is stopped: it records only while it plays). The S-4 misses roughly the first 45 ms; a take on the PC keeps everything.';
      }
      setStatus();
      thr._update && thr._update();
    }
    S4.on('rec', render);
    // what USB 1/2 carry follows the routing the S-4 reports (and goes with MIDI feedback's answer)
    S4.on('s4-route', render);
    S4.on('s4-feedback', render);
    render();
    return el;
  };
})(window.S4);
