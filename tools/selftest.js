// Self-test for the whole app, run inside the page (it is not part of the site). It replaces MIDI with a fake S-4
// (which answers START / STOP, and as MIDI feedback when asked to) and a fake controller, the audio input with a
// generated signal, and downloads, prompts and file pickers with stubs; then it drives Live, Learn, the recorder,
// Build, Plugins (on a drive kept in memory), the dialogs and every theme, and checks what goes out over MIDI, what
// lands in the project and what the screen shows.
// Usage (a test browser profile, never one with work in it: it replaces the Build project):
//   const src = await (await fetch('/tools/selftest.js', { cache: 'no-store' })).text(); await (0, eval)(src)
// -> { pass, fail: [...], notes: {...}, errors: [...] }
(async () => {
  const T = { pass: 0, fail: [], notes: {}, errors: [] };
  const ok = (cond, name, info) => { if (cond) T.pass++; else T.fail.push(name + (info !== undefined ? ' :: ' + JSON.stringify(info).slice(0, 300) : '')); return !!cond; };
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  // a page in a hidden pane gets no animation frames: run them on a timer so drawing code still runs
  const rafOk = await Promise.race([new Promise(r => requestAnimationFrame(() => r(true))), sleep(150).then(() => false)]);
  if (!rafOk) { window.requestAnimationFrame = cb => setTimeout(() => cb(performance.now()), 16); T.notes.raf = 'shimmed (hidden page)'; }
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const ce = console.error;
  console.error = (...a) => { T.errors.push(a.map(x => (x && x.stack) || String(x)).join(' ').slice(0, 300)); ce.apply(console, a); };
  const onErr = e => T.errors.push('uncaught: ' + (e.message || e.reason));
  addEventListener('error', onErr);
  addEventListener('unhandledrejection', onErr);
  const section = async (name, fn) => {
    const f0 = T.fail.length;
    try { await fn(); } catch (e) { T.fail.push(`${name}: threw ${e && e.stack ? e.stack.split('\n').slice(0, 3).join(' | ') : e}`); }
    T.notes['section ' + name] = T.fail.length === f0 ? 'ok' : `${T.fail.length - f0} failed`;
    S4.closeMenu();
    $$('.modal-back').forEach(m => m.remove());
  };

  // ---------- fakes ----------
  const M = S4.midi, sent = [];
  let s4playing = false;
  // MIDI feedback on the S-4 (device/midi-bridge), while set: { mem, thresh, hello, answerArm, stopAfter, dropStop, gone }.
  // As device/midi-bridge/threshctl.py does, it answers 0xF6 with its hello, 107 and the threshold REC block (none of
  // them with hello false, as 1.0.x), then T1's material (TAPE), and the register writes (channel 14, CC 3 then 9;
  // js/midi.js): an arm with 109 and 108 = 3 (nothing with answerArm false; refused with event 11 while a run is on,
  // 10 if a setting is missing, 12 unless thresh is 2); a stop with event 3 and 108 = thresh, stopAfter ms later
  // (s4-thresh takes that long to end; 5 by default), or with the block alone when no run is on (with dropStop, the
  // stop is lost on the way); and counts keepalives. Its run (run: 0 none, 3 armed, 4 recording; t: the target) also
  // follows what a test reports in its name with say(). gone: it answers nothing (removed, or held up). null: a stock
  // S-4, which answers none of it.
  // Audio routing, as device/midi-bridge/routectl.py does it (version 2 and up; its hello says version, 1 by default):
  // route (its state, 3 by default), routeTable (20 values, zeros by default), missing, launcher (the Launcher's own
  // service running: state 2), routeOff (switched off: state 1). Its hello ends with the routing block. An apply
  // (registers 10-29, then 4 = 1; counted in applies) is refused with event 10 if a register is missing or above 21,
  // 11 with launcher, 12 with routeOff, applyCode if set; with applyAnswer false it gets no answer; otherwise the table
  // is kept (state 4, or 3 for all factory) and answered with event 1. Every answer is followed by the routing block.
  let fakeBridge = null, fbSel = null, fbRSel = null;
  const fbRegs = {}, fbRRegs = {};
  const fakeS4in = { id: 'fake-s4-in', name: 'MIDI function', type: 'input', state: 'connected', onmidimessage: null, close: async () => {} };
  const inject = (...bytes) => fakeS4in.onmidimessage && fakeS4in.onmidimessage({ data: new Uint8Array(bytes), timeStamp: performance.now() });
  const say = (...bytes) => {
    const fb = fakeBridge;
    if (fb && bytes[0] === 0xBD && bytes[1] === 109) fb.t = bytes[2];
    if (fb && bytes[0] === 0xBD && bytes[1] === 108) fb.run = bytes[2] >= 3 ? bytes[2] : 0;
    inject(...bytes);
  };
  function bridge(a) {
    const fb = fakeBridge, later = (ms, ...msgs) => setTimeout(() => msgs.forEach(m => inject(...m)), ms);
    if (fb.gone) return;
    const block = () => (fb.run ? [[0xBD, 109, fb.t], [0xBD, 108, fb.run]] : [[0xBD, 108, fb.thresh]]);
    const version = fb.version || 1;
    const routeBlock = () => (version >= 2 ? [...(fb.routeTable || Array(20).fill(0)).flatMap((v, i) => [[0xBD, 113, i], [0xBD, 114, v]]),
      [0xBD, 112, fb.missing || 0], [0xBD, 111, fb.launcher ? 2 : fb.routeOff ? 1 : fb.route == null ? 3 : fb.route]] : []);
    if (a[0] === 0xF6) return later(5, ...(fb.hello === false ? [] : [[0xBD, 106, version], [0xBD, 107, fb.mem], ...block(), ...routeBlock()]), [0xBD, 102, 1]);
    if (a[0] !== 0xBD) return;
    if (a[1] === 3) {
      fbSel = a[2] <= 3 ? a[2] : null;
      fbRSel = a[2] === 4 || (a[2] >= 10 && a[2] <= 29) ? a[2] : null;
    }
    if (a[1] === 9 && fbRSel !== null) { // audio routing's registers (threshold REC's never clear them, nor these its)
      const r = fbRSel;
      fbRSel = null;
      if (r >= 10) fbRRegs[r] = a[2];
      else {
        if (a[2] === 1 && version >= 2) {
          fb.applies = (fb.applies || 0) + 1;
          const regs = Array.from({ length: 20 }, (_, i) => fbRRegs[10 + i]);
          const code = !regs.every(v => Number.isInteger(v) && v <= 21) ? 10 : fb.launcher ? 11 : fb.routeOff ? 12 : fb.applyCode || 0;
          if (code) later(5, [0xBD, 115, code], ...routeBlock());
          else if (fb.applyAnswer !== false) {
            fb.routeTable = regs;
            fb.route = regs.some(v => v) ? 4 : 3;
            later(5, [0xBD, 115, 1], ...routeBlock());
          }
        }
        for (const k in fbRRegs) delete fbRRegs[k];
      }
    }
    if (a[1] !== 9 || fbSel === null) return;
    const r = fbSel;
    fbSel = null;
    if (r) { fbRegs[r] = a[2]; return; }
    const refuse = code => later(5, [0xBD, 110, code], ...block());
    if (a[2] === 1) {
      if (fb.run) refuse(11);
      else if (![1, 2, 3].every(k => k in fbRegs)) refuse(10);
      else if (fb.thresh !== 2) refuse(12);
      else if (fb.answerArm !== false) { fb.run = 3; fb.t = fbRegs[1]; later(5, ...block()); }
    } else if (a[2] === 2 && !fb.dropStop) {
      if (fb.run) { fb.run = 0; later(fb.stopAfter || 5, [0xBD, 110, 3], ...block()); } else later(5, ...block());
    } else if (a[2] === 3) fb.keeps = (fb.keeps || 0) + 1;
    for (const k in fbRegs) delete fbRegs[k];
  }
  const fakeCtl = { id: 'fake-ctl', name: 'Fake Controller', type: 'input', state: 'connected', onmidimessage: null, close: async () => {} };
  const fakeOut = {
    id: 'fake-s4-out', name: 'MIDI function', type: 'output', state: 'connected', close: async () => {},
    send(b, ts) {
      const a = [...b];
      sent.push({ a, ts: ts || performance.now() });
      const play = a[0] === 0x9F && a[1] === 24 && a[2] > 0;
      if (play || a[0] === 0xFA || a[0] === 0xFC) { // the S-4 answers with its own START / STOP
        s4playing = a[0] === 0xFA ? true : a[0] === 0xFC ? false : !s4playing;
        const msg = s4playing ? 0xFA : 0xFC;
        setTimeout(() => fakeS4in.onmidimessage && fakeS4in.onmidimessage({ data: new Uint8Array([msg]), timeStamp: performance.now() }),
          Math.max(0, (ts || performance.now()) - performance.now()) + 30);
      }
      if (fakeBridge) bridge(a);
    },
  };
  if (M.access) { M.access.onstatechange = null; for (const p of M.access.inputs.values()) p.onmidimessage = null; }
  M.init = async () => {};
  M.reopen = async () => { M.reopened++; };
  M.access = { inputs: new Map([[fakeS4in.id, fakeS4in], [fakeCtl.id, fakeCtl]]), outputs: new Map([[fakeOut.id, fakeOut]]), onstatechange: null };
  M.status = 'ready';
  Object.assign(M.settings, { outId: null, inId: null, ctrlIds: null, transport: 'note', pcCh: 16 });
  M.refresh();
  const hex = a => a.map(x => x.toString(16).padStart(2, '0')).join(' ');
  const take = () => sent.splice(0).map(x => hex(x.a));
  const ctlSend = (...bytes) => fakeCtl.onmidimessage({ data: new Uint8Array(bytes), timeStamp: performance.now() });
  const downloads = [];
  S4.download = (blob, name) => downloads.push({ blob, name });
  let promptAnswer = null;
  window.prompt = () => promptAnswer;
  window.confirm = () => true;
  let pickQueue = [];
  S4.pickFiles = async () => pickQueue.shift() || [];
  const press = (el, down = true) => el.dispatchEvent(new PointerEvent(down ? 'pointerdown' : 'pointerup', { bubbles: true, button: 0, pointerId: 1 }));
  const tap = el => { press(el, true); press(el, false); };
  const key = (el, k, extra) => el.dispatchEvent(new KeyboardEvent('keydown', Object.assign({ key: k, bubbles: true, cancelable: true }, extra)));
  // a menu item's text without its check mark
  const itemText = b => b.textContent.replace(/^●/, '');
  const menuItems = () => $$('.menu .menu-item').map(itemText);
  const pick = text => { const b = $$('.menu .menu-item').find(x => itemText(x).startsWith(text)); if (b) b.click(); return !!b; };
  const ctxmenu = el => el.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
  const view = v => { $(`.vtab[data-view=${v}]`).click(); };
  // no colour transitions: a hidden page doesn't run them, and the contrast checks read the end colours
  document.head.append(Object.assign(document.createElement('style'), { textContent: '*, *::before, *::after { transition: none !important; }' }));

  // ---------- contrast ----------
  function parseColor(c) {
    c = (c || '').trim();
    let m;
    if ((m = /^#([0-9a-f]{6})$/i.exec(c))) return [0, 2, 4].map(i => parseInt(m[1].slice(i, i + 2), 16)).concat(1);
    if ((m = /^rgba?\(([^)]+)\)/.exec(c))) { const p = m[1].split(/[\s,/]+/).filter(Boolean).map(parseFloat); return [p[0], p[1], p[2], p[3] == null ? 1 : p[3]]; }
    if ((m = /^color\(srgb ([^)]+)\)/.exec(c))) { const p = m[1].split(/[\s/]+/).filter(Boolean).map(parseFloat); return [p[0] * 255, p[1] * 255, p[2] * 255, p[3] == null ? 1 : p[3]]; }
    return null;
  }
  const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const over = (top, bot) => [0, 1, 2].map(i => top[i] * top[3] + bot[i] * (1 - top[3])).concat(1);
  const tok = n => parseColor(getComputedStyle(document.documentElement).getPropertyValue(n));
  function bgOf(el) {
    // the picked track's key is filled by its masked ::before (css/style.css): the number sits on that colour
    const key = el.closest('.lane.sel .lane-name');
    if (key) return parseColor(getComputedStyle(key, '::before').backgroundColor);
    const layers = [];
    for (let x = el; x && x.nodeType === 1; x = x.parentElement) {
      const c = parseColor(getComputedStyle(x).backgroundColor);
      if (c && c[3] > 0.02) { layers.push(c); if (c[3] > 0.99) break; }
    }
    let base = tok('--bg');
    for (let i = layers.length - 1; i >= 0; i--) base = layers[i][3] > 0.99 ? layers[i] : over(layers[i], base);
    return base;
  }
  // every visible element with its own text: contrast of its colour on what is behind it
  function audit(minRatio) {
    const low = [];
    for (const el of $$('#app *, .modal *, .menu *, .pop *')) {
      if (!el.offsetParent && getComputedStyle(el).position !== 'fixed') continue;
      const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
      if (!own) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) continue;
      let faded = false;
      for (let x = el; x; x = x.parentElement) { const s = getComputedStyle(x); if (+s.opacity < 0.9 || x.disabled) { faded = true; break; } }
      if (faded) continue;
      const fg = parseColor(getComputedStyle(el).color), bg = bgOf(el);
      if (!fg || !bg) continue;
      const q = ratio(over(fg, bg), bg);
      if (q < minRatio) low.push(`${el.className || el.tagName}:"${el.textContent.trim().slice(0, 18)}" ${q.toFixed(2)}`);
    }
    return low;
  }
  function overflow() {
    const bad = [];
    ['#hdr', '#subbar', '.lv-top', '.pane-head', '.lane', '.tiles', '.lane-head', '.lane-mix', '.recbar', '.lv-insp', '.lv-mac', '.insp-head', '.bd-pads', '.pads-head',
      '.blane', '.bl-info', '.bl-head', '.bd-insp', '.ibody', '.itabs', '.lib-head', '.modal', '.pg-bar', '.pg-step', '.pg-card', '.pg-chead', '.pk', '#connBar', '.home-in'].forEach(sel => $$(sel).forEach(el => {
      if (el.offsetParent && el.scrollWidth > el.clientWidth + 1) bad.push(`${sel} ${el.scrollWidth}>${el.clientWidth}`);
    }));
    $$('#hdr > *, #subbar > *, .recbar > *, .lv-top > *, .pane-head > *, #connBar > *').forEach(el => {
      const r = el.getBoundingClientRect(), p = el.parentElement.getBoundingClientRect();
      if (el.offsetParent && r.right > p.right + 1) bad.push('clipped ' + (el.className || el.tagName));
    });
    if (document.documentElement.scrollWidth > innerWidth + 1) bad.push('page ' + document.documentElement.scrollWidth);
    return bad;
  }
  T.audit = audit;
  T.overflow = overflow;
  // Live's panes
  const PANES = ['tracks', 'device', 'macros'];
  const paneEl = n => $(`.lv-pane[data-pane="${n}"]`);
  const folded = n => paneEl(n).classList.contains('folded');
  const setPane = (n, open) => { if (folded(n) === open) $(open ? '.pane-strip' : '.pane-fold', paneEl(n)).click(); };

  await section('startup', async () => {
    ok(M.out === fakeOut && M.s4in === fakeS4in, 'fake ports picked');
    ok($('.set-dot').classList.contains('ok') && $('.gear').title.includes('MIDI function'), 'the dot on Settings is green', $('.gear').title);
    ok(!!S4.live && !!S4.build && !!S4.rec && !!S4.listen, 'modules present');
    ok($$('.vtab').map(b => b.textContent).join() === 'Live,Build,Plugins', 'view tabs', $$('.vtab').map(b => b.textContent));
  });

  // ---------- Live ----------
  await section('live layout', async () => {
    view('live');
    ok(document.body.dataset.view === 'live' && !$('#view-live').hidden && $('#view-build').hidden && $('#subbar').hidden, 'live view shown');
    ok($$('.lane').length === 4, 'four lanes');
    $$('.lane').forEach((l, t) => {
      ok($$('.tile', l).length === 6, `lane ${t} has six tiles`);
      ok($$('.lane-mix .knob', l).length === 3, `lane ${t} has three mixer knobs`);
      ok($$('[data-target]', l).filter(e => /^btn\.(mute|solo|tplay|trec|mon)\./.test(e.dataset.target)).length === 5, `lane ${t} has five buttons`);
    });
    ok($('.lv-master') && $$('.lv-master .knob').length === 2, 'master knobs');
    ok(!!$('.recbar'), 'recorder bar');
    ok(overflow().length === 0, 'live: nothing overflows', overflow());
    // the panes: tracks, device, macros; each folds to a strip, the grips share the width
    const lv = $('.lv'), was = PANES.map(n => !folded(n));
    lv.style.transition = 'none';
    ok($$('.lv-pane').map(p => p.dataset.pane).join() === PANES.join() && $$('.lv-grip').length === 2, 'three panes, two grips');
    ok(!$$('#hdr .btn').some(b => b.textContent === 'Macros'), 'no Macros button');
    PANES.forEach(n => setPane(n, true));
    ok(PANES.every(n => !folded(n)) && $$('.lv-grip.off').length === 0, 'a strip opens its pane');
    ok(overflow().length === 0, 'all three panes: nothing overflows', overflow());
    setPane('device', false);
    ok(folded('device') && $('.pane-strip', paneEl('device')).offsetWidth > 0 && paneEl('device').offsetWidth < 40, 'the device pane folds to a strip', paneEl('device').offsetWidth);
    ok($$('.lv-grip.off').length === 2, 'no grip beside a folded pane');
    ok(S4.store.get('livePanes').open.join() === 'true,false,true', 'the panes are remembered', S4.store.get('livePanes'));
    $$('.lane')[0].querySelector('.tile').click();
    ok(!folded('device'), 'a tile opens the device pane');
    setPane('tracks', false); setPane('macros', false);
    const last = $('.pane-fold', paneEl('device'));
    ok(last.disabled, 'the last open pane cannot fold');
    last.click();
    ok(!folded('device'), 'and stays open');
    setPane('tracks', true); setPane('macros', true);
    ok(!last.disabled, 'it can fold again once another pane is open');
    const g = $$('.lv-grip')[0], tw = () => paneEl('tracks').getBoundingClientRect().width;
    g.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
    const w0 = tw();
    key(g, 'ArrowLeft');
    ok(Math.abs(tw() - (w0 - 24)) < 1.5, 'the arrow keys move a grip', [w0, tw()]);
    g.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
    ok(Math.abs(tw() - w0) < 1.5, 'double-clicking a grip evens the two panes out again', [w0, tw()]);
    PANES.forEach((n, i) => setPane(n, was[i]));
    lv.style.transition = '';
  });

  await section('live knobs send', async () => {
    const st = S4.state;
    for (let t = 0; t < 4; t++) {
      for (const s of S4.SLOTS) {
        for (const dev of s.devices) {
          S4.ctl.setDevice(t, s.id, dev);
          S4.ctl.select(t, s.id);
          const ids = S4.ctl.paramIds(t, s.id);
          const knobs = $$('.lv-insp .knob');
          ok(knobs.length === ids.length, `T${t + 1} ${dev}: a knob per parameter`, [knobs.length, ids.length]);
          if (!ids.length) { ok(!!$('.lv-insp .insp-note'), `T${t + 1} ${dev}: explains why there are no knobs`); continue; }
          const tile = $$('.lane')[t].querySelectorAll('.tile')[S4.SLOTS.indexOf(s)];
          ok(tile.querySelector('.tile-dev').textContent.startsWith(dev), `T${t + 1} tile shows ${dev}`);
          ok(tile.querySelectorAll('.sky i').length === ids.length, `T${t + 1} ${dev}: a skyline bar per parameter`);
          take();
          for (const k of knobs) {
            const id = k.dataset.target, i = S4.ctl.info(id), v0 = S4.ctl.get(id);
            key(k, v0 >= 127 ? 'ArrowDown' : 'ArrowUp');
            const exp = hex([0xB0 | (t), i.cc, v0 >= 127 ? 126 : v0 + 1]);
            const got = take();
            if (!ok(got.length === 1 && got[0] === exp, `${id} sends CC ${i.cc} on ch ${t + 1}`, { got, exp })) break;
          }
          const k0 = knobs[0], bar = tile.querySelectorAll('.sky i')[0], h0 = bar.style.height;
          key(k0, 'End');
          ok(bar.style.height !== h0 || h0 === '100%', 'skyline follows the knob', [h0, bar.style.height]);
          take();
        }
      }
    }
    // restore the S-4 defaults per slot
    for (let t = 0; t < 4; t++) S4.SLOTS.forEach(s => S4.ctl.setDevice(t, s.id, s.devices[0]));
    take();
    ok(st.tracks.every(tr => tr.devices.material === 'DISC'), 'devices restored');
  });

  await section('live device menu, switch off, reset, roll', async () => {
    S4.ctl.select(1, 'filter');
    $('.lv-insp .insp-dev').click();
    ok(menuItems().some(x => x.includes('RING')) && menuItems().some(x => x.includes('Empty')), 'device menu lists RING and Empty', menuItems());
    pick('Empty');
    ok(S4.state.tracks[1].devices.filter === null && $$('.lane')[1].querySelectorAll('.tile')[2].classList.contains('off'), 'Empty makes the tile pale');
    S4.ctl.setDevice(1, 'filter', 'RING');
    S4.ctl.select(1, 'filter');
    const ids = S4.ctl.paramIds(1, 'filter'), wet = S4.DEVICES.RING.wet;
    S4.ctl.set(`p.1.filter.${wet[0]}`, 90);
    take();
    const tools = $$('.lv-insp .insp-tools .ib');
    ok(tools.length === 3, 'switch off, reset, roll buttons');
    tools[0].click();
    ok(S4.ctl.isBypassed(1, 'filter') && S4.ctl.get(`p.1.filter.${wet[0]}`) === 0, 'switch off zeroes the wet');
    ok(take().includes(hex([0xB1, wet[0], 0])), 'switch off sends wet 0');
    ok($$('.lane')[1].querySelectorAll('.tile')[2].classList.contains('off'), 'switched-off tile is pale');
    $$('.lv-insp .insp-tools .ib')[0].click();
    ok(!S4.ctl.isBypassed(1, 'filter') && S4.ctl.get(`p.1.filter.${wet[0]}`) === 90, 'switch on restores the wet');
    ok(take().includes(hex([0xB1, wet[0], 90])), 'switch on sends the old wet');
    $$('.lv-insp .insp-tools .ib')[1].click();
    ok(ids.every(id => S4.ctl.get(id) === S4.ctl.info(id).def), 'reset puts every knob at its default');
    // the defaults are the S-4's own (s4params.js): RING WET 100%, DISC TEMPO 120 BPM, LEVEL 0 dB
    ok(S4.ctl.get(`p.1.filter.${wet[0]}`) === 127 && S4.param('DISC', 47).def === 13 && S4.param('DISC', 56).def === 66 && S4.param('TAPE', 50).def === 66,
      'the defaults are the S-4\'s', [S4.ctl.get(`p.1.filter.${wet[0]}`), S4.param('DISC', 47).def, S4.param('DISC', 56).def]);
    take();
    $$('.lv-insp .insp-tools .ib')[2].click();
    const vals = ids.map(id => [id, S4.ctl.get(id), S4.ctl.info(id)]);
    ok(vals.every(([, v, i]) => v <= ((i.p && i.p.safeMax) || 127)), 'roll stays inside the safe range');
    take();
  });

  await section('live mods, mixer, master, macros', async () => {
    for (let t = 0; t < 4; t++) {
      $$('.lane')[t].querySelectorAll('.tile')[5].click();
      for (let m = 0; m < 4; m++) {
        $$('.lv-insp .insp-tabs .seg button')[m].click();
        const ks = $$('.lv-insp .knob');
        ok(ks.length === 8, `T${t + 1} MOD ${m + 1} has eight knobs`);
        take();
        key(ks[0], 'ArrowUp');
        const id = ks[0].dataset.target, i = S4.ctl.info(id);
        ok(i.cc === S4.modCC(m, 0) && take().length === 1, `T${t + 1} MOD ${m + 1} knob sends CC ${S4.modCC(m, 0)}`);
      }
      $('.lv-insp .insp-dev').click();
      pick('ADSR');
      ok(S4.state.tracks[t].modTypes[3] === 'ADSR' && $$('.lane')[t].querySelectorAll('.tile')[5].textContent.includes('ADSR'), `T${t + 1} MOD 4 type set to ADSR`);
      ok($$('.lv-insp .knob .k-label').map(x => x.textContent).includes('SUSTAIN'), 'ADSR knobs named');
      S4.state.tracks[t].modTypes[3] = 'WAVE';
      // mixer
      const lane = $$('.lane')[t];
      ['lvl', 'pan', 'fltr'].forEach((k, j) => {
        S4.ctl.set(`mix.${k}.${t}`, 64, { send: false });
        take();
        key(lane.querySelectorAll('.lane-mix .knob')[j], 'ArrowDown');
        const got = take(), cc = S4.MIX_CC[k] + t;
        ok(got.length === 1 && got[0].startsWith(hex([0xBF, cc])), `T${t + 1} ${k} sends CC ${cc} on ch 16`, got);
      });
    }
    S4.saveState();
    // MAIN's curve, as measured (VERIFY.md, 2026-12-16): -100 dB at CC 0, -17.97 at 64, 0 at 127
    const mainSpec = S4.ctl.spec('master.main');
    ok(mainSpec && mainSpec.unit === 'dB' && mainSpec.curve.to(0) === -100 && Math.abs(mainSpec.curve.to(64) + 17.9668) < 1e-3 && Math.abs(mainSpec.curve.to(127)) < 1e-9,
      'MAIN in dB on its measured curve', mainSpec && [0, 64, 127].map(c => mainSpec.curve.to(c)));
    [['master.main', 61], ['master.comp', 58]].forEach(([id, cc]) => {
      take();
      key($(`.lv-master .knob[data-target="${id}"]`), 'ArrowUp');
      ok(take()[0].startsWith(hex([0xBF, cc])), `${id} sends CC ${cc}`);
    });
    const macOpen = !folded('macros');
    setPane('macros', true);
    ok($$('.lv-mac .knob').length === 8 && $$('.lv-mac .macro-btns .tb').length === 4, 'macros: eight knobs and four buttons');
    $$('.lv-mac .knob').forEach((k, n) => { S4.ctl.set('macro.' + (n + 1), 10, { send: false }); take(); key(k, 'ArrowUp'); ok(take()[0].startsWith(hex([0xBE, 46 + n])), `M${n + 1} sends CC ${46 + n} on ch 15`); });
    $$('.lv-mac .macro-btns .tb').forEach((b, n) => {
      take(); tap(b);
      ok(take().join() === [hex([0x9E, 24 + n, 127]), hex([0x8E, 24 + n, 0])].join(), `M${n + 9} plays note ${24 + n} on ch 15`);
    });
    $$('.lane')[0].querySelectorAll('.tile')[0].click();
    ok(!folded('macros') && !!$('.lv-mac .macro-btns') && !$('.lv-insp .macro-btns'), 'a tile click leaves the macros where they are');
    setPane('macros', macOpen);
  });

  await section('live buttons and transport', async () => {
    S4.state.tracks.forEach(tr => { tr.mute = tr.solo = tr.s4muted = false; });
    S4.state.rec = false;
    S4.emit('mutes');
    for (let t = 0; t < 4; t++) {
      const lane = $$('.lane')[t];
      [['tplay', 29], ['trec', 37], ['mon', 41]].forEach(([k, base]) => {
        take();
        tap(lane.querySelector(`[data-target="btn.${k}.${t}"]`));
        const got = take();
        ok(got[0] === hex([0x9F, base + t, 127]), `T${t + 1} ${k} taps note ${base + t}`, got);
        tap(lane.querySelector(`[data-target="btn.${k}.${t}"]`));
        take();
      });
    }
    // mute and solo: the S-4's mute note toggles, so only changes go out
    tap($('[data-target="btn.mute.2"]'));
    ok(take()[0] === hex([0x9F, 27, 127]) && S4.ctl.effectiveMuted(2) && $$('.lane')[2].classList.contains('muted'), 'mute T3');
    tap($('[data-target="btn.solo.0"]'));
    const g = take().filter(x => x.startsWith('9f'));
    ok(g.length === 2 && [1, 3].every(t => S4.ctl.effectiveMuted(t)) && !S4.ctl.effectiveMuted(0), 'solo T1 mutes T2 and T4 (T3 already muted)', g);
    tap($('[data-target="btn.solo.0"]'));
    tap($('[data-target="btn.mute.2"]'));
    take();
    ok([0, 1, 2, 3].every(t => !S4.ctl.effectiveMuted(t)), 'all unmuted again');
    // play / stop through the header; the fake S-4 answers
    s4playing = false;
    S4.state.playing = false;
    tap($('[data-target="btn.play"]'));
    ok(take()[0] === hex([0x9F, 24, 127]) && S4.state.playing, 'play taps C0 on ch 16');
    await sleep(120);
    ok(M.answer === 'ok' && s4playing, 'the S-4 answered START');
    key(document.body, ' ');
    ok(!S4.state.playing, 'Space stops');
    await sleep(120);
    take();
    tap($('[data-target="btn.rec"]'));
    ok(take()[0] === hex([0x9F, 36, 127]), 'Rec taps note 36');
    tap($('[data-target="btn.rec"]'));
    take();
    // keys 1-4 and L
    key(document.body, '3');
    ok(S4.state.sel.track === 2 && $('.lv-insp').classList.contains('tc2'), 'key 3 picks track 3');
    key(document.body, 'l');
    ok(S4.listen.active && !$('#listenBar').hidden, 'L turns Learn on');
    key(document.body, 'Escape');
    ok(!S4.listen.active, 'Esc ends Learn');
  });

  await section('live scenes', async () => {
    S4.ctl.launch(1);
    take();
    $('.lv-top [data-target="scene.next"]').click();
    ok(take()[0] === hex([0xCF, 1]) && $('.scn-no').textContent === '002', 'next scene: program 1, shows 002');
    $('.lv-top [data-target="scene.prev"]').click();
    ok(take()[0] === hex([0xCF, 0]) && $('.scn-no').textContent === '001', 'previous scene');
    $('.scn-btn').click();
    ok($$('.pop .pad').length === 128 && $('.pop .pad.cur').textContent === '1', 'scene pads popover with the current one marked');
    $('.pop .pad[data-target="scene.77"]').click();
    ok(take()[0] === hex([0xCF, 76]) && $('.scn-no').textContent === '077' && $('.pop .pad.cur').textContent === '77', 'pad 77 launches program 76');
    key(document, 'Escape');
    ok(!$('.pop'), 'Esc closes the popover');
    S4.ctl.launch(1);
    take();
  });

  // ---------- Learn ----------
  await section('learn', async () => {
    const L = S4.listen;
    L.data.presets[L.data.current] = []; // start from an empty map
    L.data.opts.soft = true;
    L.data.opts.playNotes = false;
    L.data.opts.pc = true;
    const pan = $('[data-target="mix.pan.0"]');
    S4.ctl.set('mix.pan.0', 64);
    ctxmenu(pan);
    ok(menuItems()[0].startsWith('Learn from controller'), 'right-click offers Learn from controller', menuItems());
    pick('Learn from controller');
    ok(L.active && L.once && L.target === 'mix.pan.0' && $('#listenBar').textContent.includes('MIX PAN'), 'learning the pan knob');
    for (const v of [10, 20, 30, 40, 50]) { ctlSend(0xB0, 21, v); await sleep(30); }
    await sleep(650);
    const m = L.maps.find(x => x.target === 'mix.pan.0');
    ok(m && m.src.num === 21 && m.mode === 'abs' && !L.active, 'learned CC 21 as absolute, learning ended', m);
    await sleep(60);
    ok(pan.dataset.map === 'CC21', 'the knob shows its learned control', pan.dataset.map);
    take();
    ctlSend(0xB0, 21, 127);
    ok(S4.ctl.get('mix.pan.0') === 64 && !take().length, 'Catch: a far value does not jump');
    ctlSend(0xB0, 21, 65);
    ctlSend(0xB0, 21, 100);
    ok(S4.ctl.get('mix.pan.0') === 100 && take().length === 2, 'Catch: takes over once reached, then follows');
    L.data.opts.soft = false;
    ctlSend(0xB0, 21, 0);
    ok(S4.ctl.get('mix.pan.0') === 0, 'without Catch it jumps');
    L.data.opts.soft = true;
    // invert and range
    m.inv = true; m.min = 20; m.max = 40;
    ctlSend(0xB0, 21, 0);
    ok(S4.ctl.get('mix.pan.0') === 40, 'inverted, ranged: 0 gives 40', S4.ctl.get('mix.pan.0'));
    L.pick = {};
    S4.ctl.set('mix.pan.0', 30);
    ctlSend(0xB0, 21, 127);
    ok(S4.ctl.get('mix.pan.0') === 30 || S4.ctl.get('mix.pan.0') === 20, 'inverted, ranged: 127 gives 20 (or waits for Catch)', S4.ctl.get('mix.pan.0'));
    m.inv = false; m.min = 0; m.max = 127;
    // a relative encoder
    L.learnOne('mix.fltr.1');
    for (let k = 0; k < 6; k++) { ctlSend(0xB0, 22, 1); await sleep(20); }
    await sleep(650);
    const r = L.maps.find(x => x.target === 'mix.fltr.1');
    ok(r && r.mode === 'rel1', 'endless encoder detected as Relative 1', r);
    S4.ctl.set('mix.fltr.1', 64);
    ctlSend(0xB0, 22, 1); ctlSend(0xB0, 22, 1); ctlSend(0xB0, 22, 127);
    ok(S4.ctl.get('mix.fltr.1') === 65, 'relative: +1 +1 -1', S4.ctl.get('mix.fltr.1'));
    L.learnOne('mix.lvl.2');
    for (let k = 0; k < 6; k++) { ctlSend(0xB0, 23, 65); await sleep(20); }
    await sleep(650);
    ok((L.maps.find(x => x.target === 'mix.lvl.2') || {}).mode === 'rel2', 'offset encoder detected as Relative 2');
    // a pad on a button: toggle, then hold
    L.learnOne('btn.mute.3');
    ctlSend(0x90, 60, 100);
    const b = L.maps.find(x => x.target === 'btn.mute.3');
    ok(b && b.src.type === 'note' && !L.active, 'a pad learned for mute');
    take();
    ctlSend(0x90, 60, 100); ctlSend(0x80, 60, 0);
    ok(S4.state.tracks[3].mute && take()[0] === hex([0x9F, 28, 127]), 'toggle: press mutes');
    ctlSend(0x90, 60, 100); ctlSend(0x80, 60, 0);
    ok(!S4.state.tracks[3].mute, 'toggle: press again unmutes');
    b.btn = 'gate';
    ctlSend(0x90, 60, 100);
    ok(S4.state.tracks[3].mute, 'hold: muted while held');
    ctlSend(0x80, 60, 0);
    ok(!S4.state.tracks[3].mute, 'hold: released');
    take();
    // many in a row
    L.toggle(true);
    const lv = $('[data-target="mix.lvl.3"]');
    lv.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0, pointerId: 1 }));
    await sleep(20);
    ok(L.target === 'mix.lvl.3' && lv.classList.contains('learn-sel'), 'click picks the control while learning');
    ctlSend(0x90, 61, 90);
    ok(L.active && L.maps.some(x => x.target === 'mix.lvl.3'), 'learned and still learning');
    const sc = $('.lv-top [data-target="scene.next"]');
    sc.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0, pointerId: 1 }));
    take();
    sc.click();
    ok(!take().length && S4.state.scene === 1, 'a click while learning does not act');
    key(document, 'Escape');
    ok(!L.active, 'Esc ends learning');
    // forget
    ctxmenu(pan);
    ok(menuItems().some(x => x.startsWith('Forget CC 21')), 'right-click offers Forget', menuItems());
    pick('Forget');
    ok(!L.maps.some(x => x.target === 'mix.pan.0'), 'forgotten');
    // program changes and unlearned notes
    take();
    ctlSend(0xC0, 4);
    ok(take()[0] === hex([0xCF, 4]) && S4.state.scene === 5, 'program change from the controller picks scene 5');
    L.data.opts.playNotes = true;
    S4.ctl.select(1);
    ctlSend(0x90, 72, 99);
    ok(take()[0] === hex([0x91, 72, 99]), 'an unlearned key plays the picked track');
    L.data.opts.playNotes = false;
    S4.ctl.launch(1);
    take();
  });

  await section('control maps', async () => {
    const L = S4.listen;
    L.openPanel();
    ok($('.modal-head .lbl').textContent === 'Control maps', 'panel title');
    ok($$('.map-row').length === L.maps.length, 'a row per learned control', [$$('.map-row').length, L.maps.length]);
    const enc = $$('.map-row').find(r => r.querySelector('.btn.mode'));
    if (enc) {
      enc.querySelector('.btn.mode').click();
      ok(menuItems().length === 4, 'four encoder types');
      pick('Relative 3');
    }
    ok(L.maps.some(m => m.mode === 'rel3'), 'encoder type changed');
    const inv = $('.map-row .btn.inv');
    inv.click();
    ok(inv.classList.contains('on'), 'invert toggles');
    ok($$('.map-opt').length === 3 && $$('.map-opt .mo-title').map(x => x.textContent).join() === 'Catch,Play notes on the S-4,Scenes from program changes', 'three options');
    $('.modal-head .ib').click();
    // maps: new, copy, rename, delete, save, load
    const n0 = Object.keys(L.data.presets).length, cur = L.data.current;
    promptAnswer = 'Test map';
    L.presetMenu($('#hdr'));
    pick('New map');
    ok(L.data.current === 'Test map' && L.maps.length === 0, 'new empty map');
    promptAnswer = 'Copy test';
    L.data.current = cur;
    L.presetMenu($('#hdr')); pick('Copy this map');
    ok(L.data.current === 'Copy test' && L.maps.length === L.data.presets[cur].length, 'copied map');
    promptAnswer = 'Renamed test';
    L.presetMenu($('#hdr')); pick('Rename');
    ok(L.data.current === 'Renamed test' && !L.data.presets['Copy test'], 'renamed');
    L.presetMenu($('#hdr')); pick('Delete');
    ok(!L.data.presets['Renamed test'], 'deleted');
    L.data.current = 'Test map';
    L.presetMenu($('#hdr')); pick('Delete');
    L.data.current = cur;
    ok(Object.keys(L.data.presets).length === n0, 'back to the maps there were');
    L.presetMenu($('#hdr')); pick('Save maps to a file');
    const d = downloads.pop();
    const j = d && JSON.parse(await d.blob.text());
    ok(d && d.name === 's4tools-control-maps.json' && j.presets && j.presets[cur], 'maps saved to a file');
    pickQueue.push([new File([JSON.stringify({ presets: { Loaded: [] } })], 'm.json')]);
    L.presetMenu($('#hdr')); pick('Load maps');
    await sleep(50);
    ok(!!L.data.presets.Loaded, 'maps loaded from a file');
    delete L.data.presets.Loaded;
    L.data.current = cur;
    S4.store.set('mappings', L.data);
    S4.emit('mappings');
    ok($('#hdr .count').textContent === String(L.maps.length || ''), 'header count follows the map');
  });

  // ---------- recorder (a generated signal as the S-4's input) ----------
  await section('recorder', async () => {
    const R = S4.rec;
    if (typeof MediaStreamTrackGenerator !== 'function') { T.notes.recorder = 'no MediaStreamTrackGenerator: skipped'; return; }
    let amp = 0, gen = null, timer = null, tsu = 0;
    navigator.mediaDevices.enumerateDevices = async () => [{ kind: 'audioinput', deviceId: 'fake-in', label: 'Source/Sink (fake)', groupId: '' },
      { kind: 'audiooutput', deviceId: 'fake-out', label: 'Speakers (fake)', groupId: '' }];
    navigator.mediaDevices.getUserMedia = async () => {
      gen = new MediaStreamTrackGenerator({ kind: 'audio' });
      const w = gen.writable.getWriter();
      // 10 ms blocks, as many as the clock says are due (a throttled page fires its timers late)
      const start = performance.now();
      let written = 0;
      timer = setInterval(() => {
        const n = 480, due = Math.floor(((performance.now() - start) * 48) / n);
        for (; written < due; written++) {
          const d = new Float32Array(n * 2);
          for (let i = 0; i < n; i++) d[i] = d[n + i] = amp * Math.sin(i / 7);
          w.write(new AudioData({ format: 'f32-planar', sampleRate: 48000, numberOfFrames: n, numberOfChannels: 2, timestamp: tsu, data: d })).catch(() => {});
          tsu += 10000;
        }
      }, 10);
      return new MediaStream([gen]);
    };
    Object.assign(R.settings, { mode: 'thresh', thresh: -30, target: 'pc', hold: 0.3, click: 'visual', bars: 1, takeBars: 1 });
    S4.emit('rec');
    ok(await R.start(), 'input starts');
    ok(R.on && R.device.includes('Source/Sink'), 'listening to the S-4 input', R.device);
    await sleep(300);
    // record to PC by hand
    amp = 0.5;
    await R.toggleRec();
    ok($('.rec-pc').classList.contains('recording') && $('.rec-pc').textContent === 'Stop', 'Record to PC shows Stop');
    await sleep(500);
    await R.toggleRec();
    let d = downloads.pop();
    ok(d && /^s4 main \d{4}-\d\d-\d\d \d\d\.\d\d\.\d\d\.wav$/.test(d.name), 'a WAV with the date in its name', d && d.name);
    if (d) {
      const v = new DataView(await d.blob.arrayBuffer());
      ok(v.getUint32(0, false) === 0x52494646 && v.getUint16(22, true) === 2 && v.getUint32(24, true) === 48000 && v.getUint16(34, true) === 24, 'RIFF, stereo, 48 kHz, 24-bit');
      const secs = (d.blob.size - 44) / (48000 * 6);
      ok(secs > 0.35 && secs < 0.8, 'about half a second long', secs);
    }
    // threshold, to the PC: pre-roll, then stops after 0.3 s of quiet
    amp = 0;
    await sleep(700);
    await R.toggleArm();
    ok(R.armed && $('.rec-arm').classList.contains('armed') && $('.rec-arm').textContent === 'Armed', 'armed');
    ok($$('.rec-mode button').every(b => b.disabled), 'mode switch locked while armed');
    await sleep(200);
    amp = 0.5;
    await sleep(400);
    ok($('.rec-arm').classList.contains('recording'), 'sound started the take');
    amp = 0;
    await sleep(700);
    d = downloads.pop();
    ok(!!d, 'quiet ended the take and saved it');
    if (d) { const secs = (d.blob.size - 44) / (48000 * 6); ok(secs > 1.0 && secs < 1.6, 'pre-roll + sound + quiet ≈ 1.2 s', secs); }
    // threshold, into T2 on the S-4: starts the S-4, REC on the threshold and again on quiet
    R.settings.target = 't1';
    S4.emit('rec');
    ok($('.rec-mon .tb') && $('.rec-mon .tb').dataset.target === 'btn.mon.1', 'MON button for T2');
    s4playing = false; S4.state.playing = false;
    take();
    await R.toggleArm();
    ok(take()[0] === hex([0x9F, 24, 127]) && S4.state.playing, 'arming starts the S-4');
    await sleep(150);
    amp = 0.5;
    await sleep(150);
    const recOn = take();
    ok(recOn[0] === hex([0x9F, 38, 127]), 'sound sends REC on T2', recOn);
    amp = 0;
    await sleep(700);
    ok(take().some(x => x === hex([0x9F, 38, 127])), 'quiet sends REC again');
    tap($('[data-target="btn.play"]'));
    await sleep(100);
    take();
    // pre-click, then a one-bar take on the PC
    Object.assign(R.settings, { mode: 'count', target: 'pc', takeBars: 1, bars: 1, click: 'visual' });
    S4.cr.proj.bpm = 240;
    S4.emit('rec');
    ok($('.rec-count').textContent.startsWith('1 bar · no click'), 'pre-click button', $('.rec-count').textContent);
    s4playing = false; S4.state.playing = false;
    const t0 = performance.now();
    await R.toggleCount();
    await sleep(500);
    ok(/^[1-4]$/.test($('.rec-arm').textContent), 'counting down', $('.rec-arm').textContent);
    await sleep(900);
    const st = sent.find(x => x.a[0] === 0x9F && x.a[1] === 24);
    const down = t0 + 300 + 4 * 250;
    ok(st && Math.abs(st.ts - down) < 40, 'START timestamped for the downbeat', st && [st.ts - t0, down - t0]);
    await sleep(1400);
    d = downloads.pop();
    ok(!!d, 'the one-bar take saved itself');
    if (d) { const secs = (d.blob.size - 44) / (48000 * 6); ok(secs > 0.95 && secs < 1.3, 'one bar at 240 bpm ≈ 1 s', secs); }
    tap($('[data-target="btn.play"]'));
    await sleep(100);
    take();
    // pre-click into MAIN: REC timestamped just after START; cancel works
    R.settings.target = 'main';
    s4playing = false; S4.state.playing = false;
    await R.toggleCount();
    await sleep(200);
    await R.toggleCount();
    ok(!/^[1-4]$/.test($('.rec-arm').textContent) && !take().length, 'cancelled pre-click sends nothing');
    R.settings.takeBars = 0;
    const t1 = performance.now();
    await R.toggleCount();
    await sleep(1500);
    const s = sent.map(x => ({ h: hex(x.a), dt: x.ts - t1 }));
    const start = s.find(x => x.h === hex([0x9F, 24, 127])), rec = s.find(x => x.h === hex([0x9F, 36, 127]));
    ok(start && rec && rec.dt - start.dt > 1 && rec.dt - start.dt < 10, 'MAIN REC 2 ms after START', s.slice(0, 4));
    await R.toggleCount();
    ok(take().some(x => x === hex([0x9F, 36, 127])), 'Stop take sends REC');
    tap($('[data-target="btn.play"]'));
    await sleep(100);
    take();
    // on a busy S-4 the pre-click refuses
    S4.state.playing = true;
    await R.toggleCount();
    ok(!$('.rec-arm').classList.contains('armed') && $('#toast').textContent.startsWith('Stop the S-4 first'), 'pre-click refuses while playing');
    S4.state.playing = false;
    R.stop();
    clearInterval(timer);
    ok(!R.on && $('.rec-status').textContent.startsWith('Not listening'), 'input off');
    Object.assign(R.settings, { mode: 'thresh', target: 'pc', takeBars: 0, hold: 2 });
    S4.emit('rec');
  });

  // ---------- Build ----------
  const zipBlob = await (await fetch('/tools/uploads/S4T_VERIFY5.zip', { cache: 'no-store' })).blob();
  await section('build import', async () => {
    view('build');
    ok(!$('#view-build').hidden && !$('#subbar').hidden && $('#view-live').hidden, 'build view shown');
    const entries = S4.s4p.entriesFromZip(await S4.zip.read(new File([zipBlob], 'v5.zip')));
    const r = await S4.build.importEntries(entries, { noConfirm: true, quiet: true });
    ok(r && !r.missing.length, 'VERIFY5 imported with every sample', r && r.missing);
    ok($$('.bd-pads .pad.used').length === r.proj.scenes.filter(Boolean).length, 'a used pad per scene');
    ok($('.proj-name').value === r.proj.name, 'name in the toolbar');
    // the export is the original, field for field
    const b = await S4.s4p.build(S4.cr.proj);
    const orig = JSON.parse(new TextDecoder().decode((await S4.zip.read(new File([zipBlob], 'v5.zip'))).get([...(await S4.zip.read(new File([zipBlob], 'v5.zip'))).keys()].find(k => /project\.json$/.test(k)))));
    const mine = JSON.parse(b.files.find(f => /project\.json$/.test(f.name)).data);
    ok(JSON.stringify(orig) === JSON.stringify(mine), 'export round trip: identical project.json');
  });

  await section('build lanes and inspector', async () => {
    const P = S4.cr.proj;
    const used = P.scenes.map((s, i) => [s, i]).filter(([s]) => s);
    for (const [sc, i] of used) {
      $$('.bd-pads .pad')[i].click();
      ok(S4.cr.sel.scene === i && $$('.bd-pads .pad')[i].classList.contains('cur'), `pad ${i + 1} selects the scene`);
      for (let t = 0; t < 4; t++) {
        const lane = $$('.blane')[t], tr = sc.tracks[t];
        ok(lane.querySelector('.mat').textContent.startsWith(tr.device), `scene ${i + 1} T${t + 1} shows ${tr.device}`);
        press(lane);
        ok(S4.cr.sel.track === t && lane.classList.contains('sel'), 'clicking a lane selects the track');
        for (const tab of ['sample', 'fx', 'sends', 'mods']) {
          $(`.itab[data-tab="${tab}"]`).click();
          ok($(`.itab[data-tab="${tab}"]`).classList.contains('on'), `${tab} tab opens`);
          if (tab === 'fx') ok($$('.bd-insp .kgrid .knob').length > 0, `scene ${i + 1} T${t + 1} effect knobs`);
          if (tab === 'sends') ok($$('.bd-insp .kgrid .knob').length === 4, 'four send knobs');
          if (tab === 'mods') ok($$('.bd-insp .mod-ed .kgrid .knob').length === 8, 'eight modulator knobs');
          if (tab === 'sample' && tr.device !== 'BYPASS') ok($$('.bd-insp .kgrid .knob').length >= 4, `scene ${i + 1} T${t + 1} ${tr.device} knobs`);
        }
      }
    }
    $$('.bd-pads .pad')[used[0][1]].click();
    $('.itab[data-tab="sample"]').click();
  });

  await section('build materials and tempo', async () => {
    const lane = () => $$('.blane')[0];
    press(lane());
    const tr = S4.cr.proj.scenes[S4.cr.sel.scene].tracks[0];
    const dev0 = tr.device;
    for (const d of ['TAPE', 'POLY', 'BYPASS', 'DISC']) {
      lane().querySelector('.mat').click();
      pick(d);
      ok(tr.device === d && lane().querySelector('.mat').textContent.startsWith(d), `material ${d}`);
      if (d === 'BYPASS') ok($('.bd-insp .note').textContent.startsWith('BYPASS plays'), 'BYPASS explains itself');
      if (d === 'POLY') ok(!$$('.bd-insp .seg').some(s => s.textContent.includes('Sync')), 'POLY has no tempo modes');
    }
    lane().querySelector('.mat').click(); pick(dev0);
    if (tr.sample && tr.sample.bpm) {
      const segs = () => $$('.bd-insp .seg').find(s => s.textContent.includes('Stretch'));
      [...segs().children].find(b => b.textContent === 'Stretch').click();
      ok(tr.tempo === 'stretch' && $$('.bd-insp .keyrow').some(k => k.textContent.startsWith('Warp')), 'Stretch shows Warp');
      $$('.bd-insp .keyrow').find(k => k.textContent.startsWith('Warp')).querySelectorAll('button')[1].click();
      ok(tr.warp === S4.warp.MODES[1], 'warp mode set', tr.warp);
      [...segs().children].find(b => b.textContent === 'As recorded').click();
      ok(tr.tempo === 'recorded', 'As recorded');
      [...segs().children].find(b => b.textContent.startsWith('Sync')).click();
      ok(tr.tempo === 'sync', 'Sync');
      const bpm = tr.sample.bpm;
      lane().querySelector('.tag-btn').click();
      pick('Double');
      ok(Math.abs(tr.sample.bpm - bpm * 2) < 0.11, 'tempo doubled', [bpm, tr.sample.bpm]);
      lane().querySelector('.tag-btn').click();
      pick('Halve');
      ok(Math.abs(tr.sample.bpm - bpm) < 0.11, 'tempo halved back');
      // project key: loops with a key move into it
      tr.sample.key = 'A'; tr.sample.keySrc = 'user';
      S4.build.show(true);
      $$('#subbar .btn').find(b => b.textContent.includes('None')).click();
      pick('C');
      ok(S4.cr.proj.key === 'C' && tr.tempo === 'stretch', 'a key on the project switches the track to Stretch', [S4.cr.proj.key, tr.tempo]);
      ok(lane().textContent.includes('A→C'), 'the key tag shows the move', lane().querySelector('.bl-info').textContent);
      $$('#subbar .btn').find(b => b.textContent.startsWith('C')).click();
      pick('None');
      tr.tempo = 'sync';
    }
    // material switches
    const sw = $$('.bd-insp .sw-row .tb');
    if (sw.length) { const was = sw[0].classList.contains('on'); sw[0].click(); ok(sw[0].classList.contains('on') !== was && tr.ex && tr.ex.mat, 'material switch stored'); sw[0].click(); }
    // knobs write the project
    const k = $('.bd-insp .kgrid .knob');
    const before = JSON.stringify(tr);
    key(k, 'ArrowUp');
    ok(JSON.stringify(tr) !== before, 'a sample knob changes the track');
    $$('.bd-insp .ihead .btn').find(b => b.textContent === 'Reset').click();
  });

  await section('build effects, sends, mods', async () => {
    const tr = S4.cr.proj.scenes[S4.cr.sel.scene].tracks[S4.cr.sel.track];
    $('.itab[data-tab="fx"]').click();
    for (const dev of ['MOSAIC', 'RING', 'DEFORM', 'VAST']) {
      $$('.bd-insp .seg.wide button').find(b => b.textContent === dev).click();
      ok($$('.bd-insp .ihead .lbl.bright')[1].textContent.endsWith(dev), `${dev} shown`);
      const onoff = $('.bd-insp .fx-onoff');
      [...onoff.children].find(b => b.textContent === 'Bypass').click();
      ok(tr.fx && tr.fx[dev] && tr.fx[dev].on === false, `${dev} bypassed`);
      key($('.bd-insp .kgrid .knob'), 'ArrowUp');
      ok(tr.fx[dev].on === true && $('.bd-insp .fx-onoff button.on').textContent === 'On', `a ${dev} knob switches it on`);
      $$('.bd-insp .ihead .btn').find(b => b.textContent === 'Reset').click();
    }
    const chip = $('.bd-insp .kgrid .gridsel');
    if (chip) { chip.click(); ok(menuItems().length > 1, 'a mode chip offers modes'); S4.closeMenu(); }
    ok($('.itab[data-tab="fx"]').classList.contains('lit'), 'Effects tab lit');
    $('.itab[data-tab="sends"]').click();
    const sk = $$('.bd-insp .kgrid .knob');
    key(sk[1], 'End');
    const blk = S4.s4p.peek(tr, 'track_output');
    ok(blk && blk.track_output && blk.track_output.send2.value > -100, 'send to T2 stored', blk);
    ok($('.itab[data-tab="sends"]').classList.contains('lit'), 'Sends tab lit');
    $$('.bd-insp .ihead .btn').find(b => b.textContent === 'Reset').click();
    $('.itab[data-tab="mods"]').click();
    $$('.bd-insp .mod-slots button')[2].click();
    ok($('.bd-insp .mod-slots button.on').textContent === 'MOD 3', 'MOD 3 picked');
    $$('.bd-insp .mod-top .seg button').find(b => b.textContent === 'FOLLOW').click();
    ok($$('.bd-insp .kgrid .knob .k-label').map(x => x.textContent).includes('RISE'), 'FOLLOW knobs');
    $$('.bd-insp .mod-rh .btn')[0].click();
    const items = menuItems();
    ok(items.length > 10, 'targets listed', items.length);
    $$('.menu .menu-item')[0].click();
    ok($$('.bd-insp .mod-route').length === 1 && $('.itab[data-tab="mods"]').classList.contains('lit'), 'a routing added');
    $('.bd-insp .mod-route .ib').click();
    ok($$('.bd-insp .mod-route').length === 0, 'routing removed');
    $('.itab[data-tab="sample"]').click();
  });

  await section('build editor, audition, preview', async () => {
    const i = S4.cr.sel.track, tr = S4.cr.proj.scenes[S4.cr.sel.scene].tracks[i];
    if (!tr.sample) { T.notes.editor = 'no sample on the selected track'; return; }
    await sleep(300);
    const wave = $('.bd-insp .ed-wave'), mk = $('.bd-insp .mk-in'), r = wave.getBoundingClientRect();
    mk.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0, pointerId: 1, clientX: r.left, clientY: r.top + 5 }));
    mk.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerId: 1, clientX: r.left + r.width * 0.25, clientY: r.top + 5 }));
    mk.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, pointerId: 1, clientX: r.left + r.width * 0.25, clientY: r.top + 5 }));
    ok(Math.abs(tr.trimIn - 0.25) < 0.02, 'IN marker trims', tr.trimIn);
    tr.trimIn = 0;
    const fades = $$('.bd-insp .ed-row .knob');
    key(fades[0], 'ArrowUp');
    ok(tr.fadeIn === 5, 'fade in knob', tr.fadeIn);
    tr.fadeIn = 0;
    $('.bd-insp .hear').click();
    await sleep(200);
    ok(S4.audio.hearing === i && $('.bd-insp .hear').textContent === 'Stop', 'Audition plays the track');
    $('.bd-insp .hear').click();
    await sleep(50);
    ok(S4.audio.hearing < 0, 'Audition stops');
    $('.bd-insp .ed .ihead .ib').click();
    ok($('.bd-lanes').classList.contains('expand') && $('.big-ed'), 'editor opens big');
    $$('.big-ed .seg button')[(i + 1) % 4].click();
    ok(S4.cr.sel.track === (i + 1) % 4 && $('.big-ed').classList.contains('tc' + ((i + 1) % 4)), 'track switch inside the big editor');
    $('.big-ed .ihead .ib').click();
    ok(!$('.big-ed') && $$('.blane').length === 4, 'back to the lanes');
    // preview: play, queue another scene, stop
    const used = S4.cr.proj.scenes.map((s, k) => (s ? k : -1)).filter(k => k >= 0);
    S4.build.togglePlay();
    await sleep(400);
    ok(S4.audio.playing && $('#subbar .btn.on.icon-only'), 'preview plays');
    if (used.length > 1) {
      $$('.bd-pads .pad')[used[1]].click();
      ok(S4.audio.pending && S4.audio.pending.idx === used[1], 'another pad queues while playing');
    }
    key(document.body, ' ');
    ok(!S4.audio.playing, 'Space stops the preview');
  });

  await section('build mixer and scenes', async () => {
    const mx = S4.cr.proj.mix.tracks;
    const lane = $$('.blane')[2];
    key(lane.querySelectorAll('.bl-mix .knob')[0], 'ArrowDown');
    ok(mx[2].lvl < 0, 'LVL knob in dB', mx[2].lvl);
    key(lane.querySelectorAll('.bl-mix .knob')[1], 'ArrowUp');
    ok(mx[2].pan === 1, 'PAN knob');
    mx[2].lvl = 0; mx[2].pan = 0;
    lane.querySelector('.lane-btns .tb').click();
    ok(mx[2].mute && $$('.blane')[2].classList.contains('muted'), 'M mutes');
    $$('.blane')[2].querySelector('.lane-btns .tb').click();
    $$('.blane')[1].querySelectorAll('.lane-btns .tb')[1].click();
    ok(mx[1].solo && $$('.blane')[0].classList.contains('muted'), 'S solos (the others look muted)');
    $$('.blane')[1].querySelectorAll('.lane-btns .tb')[1].click();
    // scene operations
    const P = S4.cr.proj, from = S4.cr.sel.scene;
    const usedN = () => P.scenes.filter(sc => sc && sc.tracks.some(t => t.sample || t.libRef)).length, n0 = usedN();
    $$('.pads-head .btn').find(b => b.textContent === 'Copy').click();
    ok(usedN() === n0 + 1 && S4.cr.sel.scene !== from, 'Copy makes a new scene and goes there');
    const copy = S4.cr.sel.scene;
    promptAnswer = 'COPYTEST';
    $$('.bd-pads .pad')[copy].dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
    ok(P.scenes[copy].name === 'COPYTEST' && $$('.bd-pads .pad')[copy].title.includes('COPYTEST'), 'double-click renames');
    ctxmenu($$('.bd-pads .pad')[copy]);
    ok(menuItems().join('|').includes('Chain') && menuItems().join('|').includes('Lock'), 'pad menu', menuItems());
    pick('Chain');
    ok(!!$$('.bd-pads .pad')[copy].querySelector('.marks'), 'chain mark');
    ctxmenu($$('.bd-pads .pad')[copy]); pick('Chain');
    $$('.pads-head .btn').find(b => b.textContent === 'Clear').click();
    ok(usedN() === n0 && !P.scenes[copy].name && !$$('.bd-pads .pad')[copy].classList.contains('used'), 'Clear empties it');
    $$('.pads-head .btn').find(b => b.textContent.includes('New')).click();
    ok(!P.scenes[S4.cr.sel.scene] || !P.scenes[S4.cr.sel.scene].tracks.some(t => t.sample), 'New goes to an empty scene');
    $$('.bd-pads .pad')[from].click();
    // fold
    const pads = $('.bd-pads'), was = pads.classList.contains('short');
    $('.pads-head .ib:last-child').click();
    ok(pads.classList.contains('short') !== was && S4.store.get('build.padsShort') === !was, 'pads fold and remember');
    const visible = $$('.bd-pads .pad').filter(p => getComputedStyle(p).display !== 'none').length;
    ok(visible === (was ? 128 : 16), 'folded shows one row, unfolded all', [was, visible]);
    $('.pads-head .ib:last-child').click();
  });

  await section('build library', async () => {
    const idx = await (await fetch('/ext/index.json')).json();
    if (!idx.length) { T.notes.library = 'no test material served'; return; }
    if ($('.bd').classList.contains('lib-off')) $('.lib-toggle').click();
    const files = [];
    for (const p of idx.slice(0, 5)) files.push(new File([await (await fetch('/ext/' + p)).blob()], p.split('/')[1], { type: 'audio/wav' }));
    pickQueue.push(files);
    $$('.lib-head .btn')[0].click();
    await sleep(100);
    ok($$('.lib-item').length === 5 && $('.lib-count').textContent.includes('5 files'), 'folder in the Library', $('.lib-count') && $('.lib-count').textContent);
    const q = $('.lib-search input');
    q.value = files[2].name.slice(0, 7); q.dispatchEvent(new Event('input'));
    ok($$('.lib-item').length >= 1 && $$('.lib-item').length < 5, 'search narrows', $$('.lib-item').length);
    q.value = ''; q.dispatchEvent(new Event('input'));
    $$('.lib-item')[0].click();
    await sleep(400);
    ok($$('.lib-item')[0].classList.contains('playing'), 'click listens');
    ok(!!$$('.lib-item')[0].querySelector('.lib-dur'), 'its length shows');
    $$('.lib-item')[0].click();
    ok(!$('.lib-item.playing'), 'click again stops');
    $$('.lib-item')[1].click();
    key(document, 'Escape');
    ok(!$('.lib-item.playing'), 'Esc stops');
    const target = S4.cr.proj.scenes.findIndex(s => !s);
    $$('.bd-pads .pad')[target].click();
    $$('.lib-item')[1].querySelectorAll('.lib-to button')[2].click();
    await sleep(1200);
    ok((S4.cr.proj.scenes[target].tracks[2].sample || {}).file === files[1].name, 'the 3 button loads into T3');
    const dt = new DataTransfer();
    dt.setData('application/x-s4tools-sample', '3');
    $$('.blane')[0].dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
    await sleep(1200);
    ok((S4.cr.proj.scenes[target].tracks[0].sample || {}).file === files[3].name, 'dragging onto T1 loads it');
    ok($$('.bd-pads .pad')[target].classList.contains('used'), 'the pad shows the scene in use');
    // several files dropped on a lane: the first loads, the rest go to the Library
    const dt2 = new DataTransfer();
    files.slice(0, 3).forEach(f => dt2.items.add(f));
    $$('.blane')[3].dispatchEvent(new DragEvent('drop', { dataTransfer: dt2, bubbles: true, cancelable: true }));
    await sleep(1500);
    ok((S4.cr.proj.scenes[target].tracks[3].sample || {}).file === files[0].name && $$('.lib-item').length === 3, 'drop of three: one loads, the Library holds them');
    $('.lib-toggle').click();
    ok($('.bd').classList.contains('lib-off') && S4.store.get('build.libOff') === true, 'Library folds away');
    $('.lib-toggle').click();
    // take the sample off a track
    $$('.blane')[3].querySelector('.bl-info .ib').click();
    ok(!S4.cr.proj.scenes[target].tracks[3].sample, '× takes the sample off');
    $$('.pads-head .btn').find(b => b.textContent === 'Clear').click();
  });

  await section('build dialogs and menus', async () => {
    $$('#subbar .btn')[0].click();
    const items = menuItems();
    ['New project', 'Project settings…', 'Perform: macros and modulators…', 'Mix modulators…', 'Import an S-4 project folder…', 'Import a project zip…',
      'Export as a zip for the S-4…', 'Back up for s4tools…', 'Clear out unused samples'].forEach(x => ok(items.some(y => y.startsWith(x)), 'Project menu: ' + x, items));
    pick('Project settings');
    ok($('.modal-head .lbl').textContent === 'Project settings' && $$('.modal .set-row').length > 20, 'Project settings open');
    $$('.modal .seg')[0].children[1].click();
    ok(S4.s4p.peekSettings(S4.cr.proj).audio_settings.input_source === 1, 'INPUT set to MIC');
    $$('.modal .seg')[0].children[0].click();
    key(document, 'Escape');
    ok(!$('.modal-back'), 'Esc closes the dialog');
    $$('#subbar .btn')[0].click(); pick('Perform');
    ok($('.modal-head .lbl').textContent === 'Perform' && $$('.modal .perf-dest').length === 5, 'Perform opens with four tracks and the mix');
    $$('.modal .seg.mini')[0].children[9].click();
    ok($('.modal .set-row .lbl').textContent.includes('action'), 'macro 10 is an action');
    key(document, 'Escape');
    $$('#subbar .btn')[0].click(); pick('Mix modulators');
    ok($('.modal-head .lbl').textContent === 'Mix modulators' && $$('.modal .knob').length === 8, 'Mix modulators open');
    key(document, 'Escape');
    $('.pads-head .ib[title^="Scene changes"]').click();
    ok($('.modal-head .lbl').textContent === 'Scene changes', 'Scene changes open');
    const rule = $$('.modal .seg')[0];
    rule.children[3].click();
    ok(S4.s4p.peekGlobal(S4.cr.proj).scene.scene.rule.value === 3, 'RULE RANDOM stored');
    rule.children[0].click();
    key(document, 'Escape');
    $$('#subbar .btn').find(b => b.classList.contains('hw')).click();
    for (let k = 0; k < 20 && !$('.menu'); k++) await sleep(25);
    ok(menuItems().some(x => x.startsWith('Its tracks')) && menuItems().some(x => x.startsWith('Its main out')) && $$('.menu .menu-head').some(x => x.textContent === 'This computer'),
      'Play on: the S-4\'s tracks, its main out, this computer', menuItems());
    S4.closeMenu();
    // bpm
    const b0 = S4.cr.proj.bpm;
    $('#subbar .bpm .ib').click();
    ok(S4.cr.proj.bpm === b0 - 1 && $('.bpm-val').textContent === String(b0 - 1), 'tempo −1');
    $$('#subbar .bpm .ib')[1].click();
    promptAnswer = '133';
    $('.bpm-val').click();
    ok(S4.cr.proj.bpm === 133, 'tempo typed');
    promptAnswer = String(b0);
    $('.bpm-val').click();
    $('.proj-name').value = 'SELFTEST'; $('.proj-name').dispatchEvent(new Event('input'));
    ok(S4.cr.proj.name === 'SELFTEST', 'name typed');
    // Loop
    const lp = $$('#subbar .btn').find(b => b.textContent === 'Loop'), l0 = S4.cr.proj.loop;
    lp.click();
    ok(S4.cr.proj.loop === !l0 && lp.classList.contains('on') === !l0, 'Loop toggles');
    lp.click();
  });

  await section('build export and backup', async () => {
    $$('#subbar .btn')[0].click(); pick('Export as a zip');
    for (let k = 0; k < 60 && !downloads.length; k++) await sleep(100);
    const d = downloads.pop();
    ok(d && /\.s4project\.zip$/.test(d.name), 'zip for the S-4', d && d.name);
    if (d) {
      const z = await S4.zip.read(new File([d.blob], d.name));
      const names = [...z.keys()];
      ok(names.some(n => /\.s4project\/project\.json$/.test(n)) && names.filter(n => /\.wav$/.test(n)).length > 0, 'project.json and WAVs inside', names.length);
    }
    ok($('.modal-head .lbl') && $('.modal-head .lbl').textContent === 'Ready for the S-4', 'export report');
    key(document, 'Escape');
    $$('#subbar .btn')[0].click(); pick('Back up');
    for (let k = 0; k < 100 && !downloads.length; k++) await sleep(100);
    const bk = downloads.pop();
    ok(bk && /\.zip$/.test(bk.name), 'backup zip', bk && bk.name);
    if (bk) {
      // a backup holds the scenes with something in them, as build.js's isEmpty sees it: not the empty ones that
      // selecting a pad, New or Clear leave behind
      const inUse = sc => sc && sc.tracks.some(t => t.sample || t.libRef || (t.device && t.device !== 'DISC') || S4.s4p.users(t).length);
      const scenesOf = f => S4.cr.proj.scenes.map((sc, k) => (f(sc) ? k : -1)).filter(k => k >= 0).join();
      const used = scenesOf(inUse), name = S4.cr.proj.name, before = S4.cr.proj;
      pickQueue.push([new File([bk.blob], bk.name)]);
      $$('#subbar .btn')[0].click(); pick('Import a project zip');
      // the name comes back the same, so wait for the imported project itself
      for (let k = 0; k < 100 && S4.cr.proj === before; k++) await sleep(100);
      await sleep(300);
      ok(S4.cr.proj !== before && S4.cr.proj.name === name && scenesOf(Boolean) === used, 'backup imports back', [S4.cr.proj.name, scenesOf(Boolean), used]);
    }
  });

  await section('follow the project', async () => {
    const entries = S4.s4p.entriesFromZip(await S4.zip.read(new File([zipBlob], 'v5.zip')));
    await S4.build.importEntries(entries, { noConfirm: true, quiet: true });
    view('live');
    S4.follow.settings.on = true;
    const used = S4.cr.proj.scenes.map((s, k) => (s ? k : -1)).filter(k => k >= 0);
    // make the second scene's MOSAIC on T1 differ for sure
    const mos = S4.params.DEV.MOSAIC, t1 = S4.cr.proj.scenes[used[1]].tracks[0];
    t1.fx = t1.fx || {};
    t1.fx.MOSAIC = { on: true, n: S4.params.defaults(mos.params) };
    const sp = mos.params.find(x => !x.modes) || mos.params[0], m0 = S4.params.inMode(sp, '');
    t1.fx.MOSAIC.n[sp.key] = m0.curve.to(S4.params.cc(m0, m0.def) > 64 ? 0 : 127);
    const snap = () => JSON.stringify(S4.state.tracks.map(t => [t.devices, t.vals, t.mods, t.modTypes]));
    take();
    S4.ctl.launch(used[0] + 1);
    const a = snap();
    S4.ctl.launch(used[1] + 1);
    const b = snap();
    ok(a !== b, 'picking another scene changes the knobs');
    S4.ctl.launch(used[0] + 1);
    ok(snap() === a, 'and back');
    const out = take();
    ok(out.length === 3 && out.every(x => x.startsWith('cf')), 'follow sends nothing but the program changes', out.slice(0, 5));
    // the material's SPEED and TEMPO follow too (curves from S4T CAL4)
    const lin = S4.params.curves.lin, sc0 = S4.cr.proj.scenes[used[0]], tr0 = sc0.tracks.find(t => t.device === 'DISC' && t.sample);
    if (tr0) {
      const ti = sc0.tracks.indexOf(tr0), sv = S4.s4p.stored(S4.cr.proj, tr0), vals = S4.state.tracks[ti].vals;
      const spd = S4.ctl.spec(`p.${ti}.material.46`), tmp = S4.ctl.spec(`p.${ti}.material.47`);
      ok(vals['DISC.46'] === Math.round(spd.curve.from(sv.speed)) && vals['DISC.47'] === Math.round(tmp.curve.from(sv.tempo)), 'DISC SPEED and TEMPO follow', [vals['DISC.46'], vals['DISC.47'], sv]);
      ok(S4.ctl.exact(`p.${ti}.material.47`) === sv.tempo, 'the TEMPO knob shows the project\'s exact value', [S4.ctl.exact(`p.${ti}.material.47`), sv.tempo]);
    }
    // the mixer belongs to the project: taken on the first launch after the import, then left to Live
    const mt = S4.cr.proj.mix.tracks[0], cs0 = S4.state.tracks[0];
    ok(cs0.lvl === Math.round(S4.params.curves.rexp(-100, 6, 3).from(mt.lvl <= -95 ? -100 : mt.lvl)), 'the project mixer on the first launch', [cs0.lvl, mt.lvl]);
    cs0.lvl = 5;
    S4.ctl.launch(used[1] + 1);
    ok(cs0.lvl === 5, 'later launches leave the mixer to Live');
    S4.follow.fresh();
    S4.ctl.launch(used[0] + 1);
    ok(cs0.lvl !== 5 && snap() === a, 'after an export or an import the next launch takes it again');
    take();
    S4.follow.settings.on = false;
    S4.ctl.launch(used[1] + 1);
    ok(snap() === a, 'off: knobs stay');
    S4.follow.settings.on = true;
    S4.ctl.launch(1);
    take();
  });

  // ---------- Plugins ----------
  // a folder kept in memory, as the File System Access API gives one: the S-4's drive in USB storage mode
  function memDir(name) {
    const kids = new Map();
    const d = {
      kind: 'directory', name, kids, broken: null,
      async getDirectoryHandle(n, o) {
        if (d.broken) throw new DOMException('broken', d.broken);
        let k = kids.get(n);
        if (!k) { if (!(o && o.create)) throw new DOMException(`no ${n}`, 'NotFoundError'); kids.set(n, k = memDir(n)); }
        if (k.kind !== 'directory') throw new DOMException(n, 'TypeMismatchError');
        return k;
      },
      async getFileHandle(n, o) {
        let k = kids.get(n);
        if (!k) { if (!(o && o.create)) throw new DOMException(`no ${n}`, 'NotFoundError'); kids.set(n, k = memFile(n)); }
        if (k.kind !== 'file') throw new DOMException(n, 'TypeMismatchError');
        return k;
      },
      async *entries() { for (const e of [...kids]) yield e; },
      async *keys() { for (const k of [...kids.keys()]) yield k; },
      async removeEntry(n) { kids.delete(n); },
      async queryPermission() { return 'granted'; },
      async requestPermission() { return 'granted'; },
    };
    return d;
  }
  function memFile(name) {
    const f = {
      kind: 'file', name, data: new Uint8Array(0),
      async getFile() { return new File([f.data], name); },
      async createWritable() {
        const parts = [];
        return { async write(x) { parts.push(x); }, async close() { f.data = new Uint8Array(await new Blob(parts).arrayBuffer()); }, async abort() {} };
      },
    };
    return f;
  }
  const same = (a, b) => !!a && !!b && a.length === b.length && a.every((x, i) => x === b[i]);

  await section('plugins', async () => {
    view('plugins');
    ok(document.body.dataset.view === 'plugins' && !$('#view-plugins').hidden && $('#view-live').hidden && $('#view-build').hidden && $('#subbar').hidden, 'plugins view shown');
    ok(!$$('#hdr .only-live').some(e => e.offsetParent), 'Live\'s controls leave the header');
    for (let k = 0; k < 100 && !$('.pg-card'); k++) await sleep(50);
    const Pk = S4.pack, list = Pk.list;
    ok(list.length > 0 && $$('.pg-card').length === list.length, 'a card per plugin', [$$('.pg-card').length, list.length]);
    const groups = $$('.pg-group').map(g => `${g.dataset.kind}:${$$('.pg-card', g).length}`);
    ok(groups.join() === ['material', 'effect', 'modulator'].map(k => `${k}:${list.filter(p => p.kind === k).length}`).join(), 'instruments, effects, then modulators', groups);
    ok(/\d+ plugins for the S-4/.test($('.pg-text').textContent) && $$('.pg-step').length === 4, 'one line on it and four steps', $('.pg-text').textContent);
    for (const p of list) {
      const c = $(`.pg-card[data-id="${p.id}"]`);
      const nos = $$('.pk-no', c).map(e => +e.textContent);
      ok(nos.join() === p.params.map(k => k.index + 1).sort((a, b) => a - b).join(), `${p.id}: its knobs, numbered`, nos);
      ok(!!$('.pg-screen', c) === p.files.some(f => /\.glsl$/i.test(f)), `${p.id}: a picture only with a .glsl`);
      ok($('.pg-about', c).textContent === p.about, `${p.id}: its line`);
    }
    ok($$('.pg-act', $('.pg-card[data-id="S4T_VERB"]')).some(a => /Triangle\s*Freeze/i.test(a.textContent)), 'a button the plugin declares');

    // a knob: the picture gets its value in the knob's own units, a stepped choice its position
    const tc = S4.plugins.cards.get('S4T_TREMOLO'), kn = $$('.pg-card[data-id="S4T_TREMOLO"] .pk'), rate = kn[0];
    ok(/6\.0 Hz/.test(rate.textContent) && tc.params[0] === 6 && tc.params[1] === 1, 'Rate starts at 6 Hz; param1 is 6', [rate.textContent, tc.params[0]]);
    key(rate, 'End');
    ok(tc.params[0] === 20 && /20\.0 Hz/.test(rate.textContent) && rate.getAttribute('aria-valuenow') === '20', 'End: the top of the range', tc.params[0]);
    key(rate, 'ArrowLeft');
    ok(Math.abs(tc.params[0] - 19.81) < 0.001, 'an arrow key: a hundredth of the range', tc.params[0]);
    rate.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
    ok(tc.params[0] === 6, 'double-click: back to the start', tc.params[0]);
    key(kn[2], 'ArrowRight');
    ok(tc.params[2] === 1 && /TRI/.test(kn[2].textContent), 'a stepped choice: its position, and its name shown', [tc.params[2], kn[2].textContent]);
    key(kn[2], 'Home');
    const r = $('.pk-bar', rate).getBoundingClientRect();
    rate.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0, pointerId: 1, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 }));
    rate.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, pointerId: 1 }));
    ok(Math.abs(tc.params[0] - 10.5) < 0.3, 'a click in the middle of the bar: the middle of the range', tc.params[0]);
    const wheel = new WheelEvent('wheel', { bubbles: true, cancelable: true, deltaY: -100 });
    rate.dispatchEvent(wheel);
    ok(!wheel.defaultPrevented && Math.abs(tc.params[0] - 10.5) < 0.3, 'the wheel scrolls the page, not the knob');
    rate.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
    // a knob with a curve (the convolution reverbs): its bar where the S-4 draws it, an arrow key a hundredth of its travel
    const dk = Pk.get('S4T_IRHALL').params.find(k => k.label === 'Dark'), hc = S4.plugins.cards.get('S4T_IRHALL');
    const dark = $$('.pg-card[data-id="S4T_IRHALL"] .pk')[dk.index], dpos = v => Math.log1p((v - dk.min) / (dk.max - dk.min) * Math.expm1(dk.curve)) / dk.curve;
    ok(dk.curve > 0 && Math.abs(parseFloat($('.pk-fill', dark).style.width) - dpos(dk.default) * 100) < 0.1, 'a knob with a curve: its bar along the curve', [$('.pk-fill', dark).style.width, dpos(dk.default)]);
    key(dark, 'Home');
    key(dark, 'ArrowRight');
    ok(Math.abs(hc.params[dk.index] - (dk.min + Math.expm1(dk.curve * 0.01) / Math.expm1(dk.curve) * (dk.max - dk.min))) < 1e-3, 'a knob with a curve: an arrow key moves it a hundredth along the curve', hc.params[dk.index]);
    dark.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
    ok(!S4.plugins.cards.get('S4T_STEPS').canvas && !$('.pg-card[data-id="S4T_STEPS"] .pg-screen'), 'the modulator: a plain card');

    // the pictures (WebGL2): drawn for the cards on screen
    if (!S4.plugins.screens.ok) T.notes.plugins = 'no WebGL2: no pictures';
    else if (!rafOk) T.notes.plugins = 'hidden page: pictures not checked';
    else {
      $('.pg-card[data-id="S4T_TREMOLO"]').scrollIntoView({ block: 'center' });
      const drawn = () => [...S4.plugins.cards.values()].filter(c => c.drawn > 0);
      for (let k = 0; k < 60 && !drawn().length; k++) await sleep(50);
      const lit = drawn().filter(c => { const px = c.canvas.getContext('2d').getImageData(0, 0, c.canvas.width, c.canvas.height).data; for (let i = 0; i < px.length; i += 4) if (px[i] > 60) return true; return false; });
      ok(drawn().length > 0 && lit.length > 0, 'pictures drawn, live', drawn().map(c => c.p.id));
      ok(drawn().length < list.length, 'only the cards on screen are drawn', drawn().length);
      ok(!$$('.pg-card.no-pic').length, 'every shader compiles', $$('.pg-card.no-pic').map(c => c.dataset.id));
      const dc = drawn()[0] || tc, n0 = dc.drawn || 0;
      view('live');
      await sleep(200);
      const n1 = dc.drawn || 0;
      await sleep(200);
      ok((dc.drawn || 0) === n1 && n1 >= n0, 'no drawing while the view is hidden', [n0, n1, dc.drawn]);
      view('plugins');
    }

    // Install, on a drive in memory
    const keep = { supported: S4.drive.supported, root: S4.drive.root, known: S4.drive.known };
    const drv = memDir('S4');
    await drv.getDirectoryHandle('PROJECTS', { create: true });
    let refuse = null;
    S4.drive.supported = true;
    S4.drive.root = async () => { if (refuse) throw refuse; return drv; };
    S4.drive.known = async () => null;
    const btn = re => $$('.pg-bar .btn').find(b => re.test(b.textContent) && !b.hidden);
    const st = id => $(`.pg-card[data-id="${id}"] .pg-state`);
    const settle = async () => { await sleep(30); for (let k = 0; k < 400 && $('.pg-bar .btn.primary').disabled; k++) await sleep(25); };
    // the pack's files fetched once first, so an install's time is the writing (on a cold cache the fetches alone
    // could outlast settle)
    await Promise.all(list.map(p => Pk.files(p.id)));
    const toast = $('#toast');
    try {
      view('live'); view('plugins');
      ok(btn(/^Install all \d+ on the S-4$/) && btn(/^Check the S-4$/) && btn(/^Download the pack \(zip\)$/), 'Install, Check and the zip', $('.pg-bar').textContent);
      ok(/isn't checked/.test($('.pg-status').textContent), 'the drive isn\'t checked yet');
      btn(/^Check the S-4$/).click();
      await settle();
      ok(/Experimental mode off/.test($('.pg-status').textContent) && new RegExp(`${list.length} not installed`).test($('.pg-status').textContent), 'an empty drive: nothing installed, experimental mode off', $('.pg-status').textContent);
      ok(list.every(p => /Not installed/.test(st(p.id).textContent)), 'every card: not installed');
      // tick two and install them
      for (const id of ['S4T_TREMOLO', 'S4T_VERB']) $(`.pg-card[data-id="${id}"] .pg-tick`).click();
      ok(btn(/^Install 2 on the S-4$/) && btn(/^Download 2 \(zip\)$/) && $$('.pg-card.ticked').length === 2, 'ticked: Install takes only those');
      // the first time, what installing means (S4.pack.notice): Cancel writes nothing
      if (Pk.notice) {
        localStorage.removeItem('s4tools.plugins.notice');
        const notice = async () => { for (let k = 0; k < 100 && !$('.modal'); k++) await sleep(25); return $('.modal'); };
        btn(/^Install 2/).click();
        let m = await notice();
        ok(m && /Before writing to the S-4/.test(m.textContent) && /experimental mode/.test(m.textContent), 'the first Install: what it means, first', m && m.textContent.slice(0, 120));
        $$('.modal .btn').find(b => b.textContent === 'Cancel').click();
        await settle();
        ok(!$('.modal') && !drv.kids.get('PLUGINS') && !drv.kids.get(Pk.EXPERIMENTAL), 'Cancel writes nothing');
        btn(/^Install 2/).click();
        m = await notice();
        $('.modal .btn.primary').click();
      } else btn(/^Install 2/).click();
      await settle();
      const pl = drv.kids.get('PLUGINS');
      ok(pl && [...pl.kids.keys()].sort().join() === 'S4T_TREMOLO.torsoplugin,S4T_VERB.torsoplugin', 'the two folders in PLUGINS', pl && [...pl.kids.keys()]);
      const exp = drv.kids.get(Pk.EXPERIMENTAL);
      ok(exp && exp.kind === 'file' && exp.data.length === 0, 'the empty experimental-mode file at the top');
      const site = await Pk.files('S4T_TREMOLO'), there = pl && pl.kids.get('S4T_TREMOLO.torsoplugin');
      ok(there && site.every(f => same(there.kids.get(f.name) && there.kids.get(f.name).data, f.data)), 'the files byte for byte');
      const doneEl = $('.pg-done');
      ok(!doneEl.hidden && /2 plugins are on the S-4, and experimental mode is on/.test(doneEl.textContent) && /eject/i.test(doneEl.textContent) && /off and on again/.test(doneEl.textContent), 'then: eject the drive and restart the S-4', doneEl.textContent);
      ok(/Installed/.test(st('S4T_TREMOLO').textContent) && /Not installed/.test(st('S4T_SYNTH').textContent), 'the cards say what the drive has');
      ok(/Experimental mode on/.test($('.pg-status').textContent) && /2 installed/.test($('.pg-status').textContent), 'the status line too', $('.pg-status').textContent);
      // a changed file, and a plugin of the user's own
      there.kids.get('S4T_TREMOLO.pd').data = new Uint8Array([1, 2, 3]);
      await pl.getDirectoryHandle('MY_OWN.torsoplugin', { create: true });
      btn(/^Check the S-4$/).click();
      await settle();
      ok(/Update available/.test(st('S4T_TREMOLO').textContent) && /1 with an update/.test($('.pg-status').textContent), 'a changed plugin: an update', $('.pg-status').textContent);
      ok(/1 other plugin\b/.test($('.pg-status').textContent) && !$('.pg-card[data-id="MY_OWN"]'), 'the user\'s own plugins are counted, not shown');
      // untick: Install takes them all
      btn(/^Untick$/).click();
      ok(!$$('.pg-card.ticked').length && btn(/^Install all/), 'Untick');
      $('.pg-done .btn').click();
      ok($('.pg-done').hidden, 'the message closes');
      btn(/^Install all/).click();
      await settle();
      ok(pl.kids.size === list.length + 1 && list.every(p => /Installed/.test(st(p.id).textContent)), 'Install all: every plugin, and the user\'s own left alone', pl.kids.size);
      ok(/^\d+ plugins are on the S-4\./.test($('.pg-done').textContent), 'experimental mode was on already: not said again', $('.pg-done').textContent);
      // errors: plain words
      for (const [name, re] of [['NotFoundError', /USB storage mode/], ['NotAllowedError', /allow/i], ['QuotaExceededError', /full/]]) {
        toast.className = '';
        if (name === 'QuotaExceededError') drv.broken = name; else refuse = new DOMException('x', name);
        btn(/^Install all/).click();
        await settle();
        ok(toast.classList.contains('err') && re.test(toast.textContent), `${name}: said plainly`, toast.textContent);
        refuse = null; drv.broken = null;
      }
      toast.className = '';
      refuse = new DOMException('cancelled', 'AbortError');
      btn(/^Install all/).click();
      await settle();
      ok(!toast.classList.contains('show'), 'cancelling the folder picker: nothing said', toast.textContent);
      refuse = null;
    } finally {
      Object.assign(S4.drive, keep);
    }

    // no folder access (Firefox, Safari): the pack as a zip
    S4.drive.supported = false;
    try {
      view('live'); view('plugins');
      const first = $$('.pg-bar .btn.primary').filter(x => !x.hidden);
      ok(!btn(/^Install/) && !btn(/^Check/) && first.length === 1 && /^Download the pack \(zip\)$/.test(first[0].textContent), 'without folder access: the zip, first', $('.pg-bar').textContent);
      ok(/Chrome and Edge/.test($('.pg-status').textContent) && /top of the S-4's drive/.test($('.pg-status').textContent), 'and where to put it');
      downloads.length = 0;
      btn(/^Download the pack/).click();
      for (let k = 0; k < 100 && !downloads.length; k++) await sleep(50);
      const d = downloads.pop();
      ok(d && d.name === 's4tools-plugins.zip', 'the pack downloads', d && d.name);
      if (d) {
        const z = await S4.zip.read(new File([d.blob], d.name));
        const want = [...['README.txt', 'LICENSE.txt'].filter(n => z.has(n)), Pk.EXPERIMENTAL, ...list.flatMap(p => p.files.map(f => `PLUGINS/${p.id}.torsoplugin/${f}`))];
        ok(want.every(n => z.has(n)) && z.size === want.length && z.get(Pk.EXPERIMENTAL).length === 0, 'the zip: the plugins and the experimental-mode file, ready for the drive', [z.size, want.length]);
      }
    } finally {
      S4.drive.supported = keep.supported;
      view('live'); view('plugins');
    }
    ok(overflow().length === 0, 'plugins: nothing overflows', overflow());
  });

  // ---------- plugins (USER devices) ----------
  let userScene = 0; // the scene the Build checks put plugins in, for Live's
  // ---------- your own reverb (js/ownir.js, a draft): a sound file becomes a plugin folder ----------
  await section('own reverb', async () => {
    const O = S4.ownir, Pk = S4.pack;
    ok(O && O.cleanName('My Hall v2.wav') === 'MY_HALL_V2' && O.cleanName('  ') === 'MY_REVERB', 'a name from a file name', O && O.cleanName('My Hall v2.wav'));
    ok(O.nameProblem('S4T_ROOM') && O.nameProblem('my hall') && O.nameProblem('A'.repeat(17)) && !O.nameProblem('MY_HALL'), 'the names it refuses');
    // a made IR: stereo noise falling 60 dB in 1.2 s, after 0.1 s of silence
    const n = Math.round(1.6 * 48000), chans = [new Float32Array(n), new Float32Array(n)];
    let seed = 7;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647 * 2 - 1;
    for (let i = 4800; i < n; i++) { const g = 0.5 * Math.pow(10, -3 * (i / 48000 - 0.1) / 1.2); chans[0][i] = g * rnd(); chans[1][i] = g * rnd(); }
    const m = O.measure(chans);
    ok(Math.abs(m.decayS - 1.2) < 0.15 && Math.abs(m.startS - 0.1) < 0.002 && m.channels === 2, 'its decay and start, measured', m);
    const ir = O.prepare(chans, { trim: true, length: 1, reverse: true });
    const pk = Math.max(...ir.map(x => x.reduce((a, v) => Math.max(a, Math.abs(v)), 0)));
    const edge = (x, a, b) => x.slice(a, b).reduce((s2, v) => s2 + v * v, 0);
    ok(ir[0].length === 48000 && Math.abs(pk - Math.pow(10, -1 / 20)) < 1e-4 && edge(ir[0], 0, 4800) < 1e-3 * edge(ir[0], 43200, 48000),
      'trimmed, 1 s long with its end faded, reversed (quiet first), its peak at -1 dBFS', [ir[0].length, pk]);
    await Pk.load();
    const vals = { Mix: 0.4, Pre: 12, LoCut: 90, HiCut: 15000, Width: 1.1, Level: -2 };
    const files = await O.build({ name: 'TEST_IR', chans, file: 'test ir.wav', trim: true, reverse: false, length: 12, values: vals });
    const get = nm => files.find(f => f.name === nm), td = new TextDecoder();
    ok(files.map(f => f.name).join() === 'metadata.json,TEST_IR.pd,TEST_IR.glsl,s4t_irhall~.pd_linux,settings.txt,TEST_IR.wav', 'its files', files.map(f => f.name));
    const ext = (await Pk.files(O.BASE)).find(f => f.name === O.EXT);
    ok(same(get(O.EXT).data, ext.data), 'the compiled part: the pack\'s S4T_IRHALL, byte for byte');
    const pd = td.decode(get('TEST_IR.pd').data);
    const knobMsgs = [...pd.matchAll(/#X msg \d+ \d+ knob (\d+) \\\$1;/g)].map(x => +x[1]);
    ok(/#X obj \d+ \d+ s4t_irhall~;/.test(pd) && knobMsgs.join() === '0,2,6,7,8,9', 'the patch: the external, and the six knobs sent to its Mix, Pre, LoCut, HiCut, Width and Level', knobMsgs);
    ok(['Mix', 'Pre', 'LoCut', 'HiCut', 'Width', 'Level'].every((l, i) => pd.includes(`list ${l} index ${i} `)) && pd.includes('list Pre default 12 ') && !/Decay|Reverse/.test(pd),
      'the patch declares those six to the S-4, from where they start, and no others');
    const conn = [...pd.matchAll(/#X connect (\d+) (\d+) (\d+) (\d+);/g)].map(x => x.slice(1).map(Number));
    const objs = pd.split('\n').filter(l => /^#X (obj|msg|text)/.test(l)).length;
    ok(conn.length === 18 && conn.every(c => c[0] < objs && c[2] < objs), 'its connections point at its objects', [conn.length, objs]);
    const st = td.decode(get('settings.txt').data);
    ok(/^ir = TEST_IR\.wav$/m.test(st) && /^mix = 0\.4$/m.test(st) && /^predelay = 12$/m.test(st) && /^level = -2$/m.test(st) && /^partitions = 64 512 4096$/m.test(st) && /^log = off$/m.test(st),
      'settings.txt: the IR, the knobs\' starts, the partitions for a short IR');
    const wav = get('TEST_IR.wav').data, wv = new DataView(wav.buffer, wav.byteOffset);
    ok(td.decode(wav.slice(0, 4)) === 'RIFF' && wv.getUint32(24, true) === 48000 && wv.getUint16(22, true) === 2 && wv.getUint16(34, true) === 24
      && Math.abs(wv.getUint32(40, true) / 6 / 48000 - 1.501) < 0.002, 'the IR: a 48 kHz 24-bit stereo WAV, its silence cut', wv.getUint32(40, true) / 6 / 48000);
    const gl = td.decode(get('TEST_IR.glsl').data), pic = gl.slice(gl.indexOf('\nfloat X0, L, LS, HW'));
    const used = [...new Set(pic.match(/\b(param|k)\d+\b/g))].sort();
    ok(/k6 = clamp\(\(param6 - \(-24\.0000\)\) \/ 36\.0000/.test(gl) && /k7 = 0\.0;/.test(gl) && used.every(t => /^(param[1-6]|k[1-6])$/.test(t)),
      'the picture: its six knobs, and only those', used);
    const meta = JSON.parse(td.decode(get('metadata.json').data));
    ok(meta.main_plugin_file === 'TEST_IR.pd' && meta.name === 'TEST IR', 'metadata.json', meta);
    const long = await O.build({ name: 'TEST_LONG', chans: [new Float32Array(9 * 48000).fill(0.01)], file: 'x.wav', length: 12, values: {} });
    ok(/^partitions = 128 1024 8192$/m.test(td.decode(long.find(f => f.name === 'settings.txt').data)), 'a long IR: the partitions IRVAST has');
    // onto a drive (a folder in memory), and as a zip
    const drv = memDir('S4');
    const r = await Pk.writeFolder(drv, 'TEST_IR', files);
    const fold = drv.kids.get('PLUGINS') && drv.kids.get('PLUGINS').kids.get('TEST_IR.torsoplugin');
    ok(r.experimental && fold && fold.kids.size === 6 && same(fold.kids.get('TEST_IR.wav').data, wav) && drv.kids.get(Pk.EXPERIMENTAL), 'Install: its folder in PLUGINS, and experimental mode on');
    ok(!(await Pk.writeFolder(drv, 'TEST_IR', files)).experimental, 'again: experimental mode already on');
    const zipped = await S4.zip.read(new File([await O.zip('TEST_IR', files)], 'x.zip'));
    ok(zipped.has('PLUGINS/TEST_IR.torsoplugin/TEST_IR.pd') && zipped.has(Pk.EXPERIMENTAL) && same(zipped.get('PLUGINS/TEST_IR.torsoplugin/s4t_irhall~.pd_linux'), ext.data), 'the zip');
    // the review's cases (2026-12-15): a reversed IR's picture from its shape as made, as IRSWELL's draws
    const revGl = td.decode((await O.build({ name: 'TEST_REV', chans, file: 'x.wav', trim: true, reverse: true, values: {} })).find(f => f.name === 'TEST_REV.glsl').data);
    const dm = /float dec = max\(([\d.]+), 0\.05\), att = clamp\(([\d.]+), 0\.0, 2\.0\)/.exec(revGl);
    ok(dm && Math.abs(+dm[1] - 1.2) < 0.2 && +dm[2] < 0.05 && /REV = 1\.0;/.test(revGl), 'a reversed IR: the picture has its decay and REV, so it draws a swell', dm && dm.slice(1));
    ok(O.values({ Mix: '', HiCut: ' ', Width: 'abc', Level: '3' }).Mix === 0.35 && O.values({ HiCut: ' ' }).HiCut === 16000 && O.values({ Width: 'abc' }).Width === 1
      && O.values({ Level: '3' }).Level === 3, 'a knob left empty, or not a number, starts at its default');
    ok(O.prepare(chans, { length: 0.00001 })[0].length === 4800 && O.prepare(chans, { length: -1 })[0].length === 4800, 'Longest under 0.1 s: 0.1 s');
    // a float WAV with an Inf and a NaN in it: decoded with them made 0
    const fw = new Uint8Array(44 + 4800 * 4), fdv = new DataView(fw.buffer);
    [['RIFF', 0], ['WAVE', 8], ['fmt ', 12], ['data', 36]].forEach(([t, o]) => { for (let i = 0; i < 4; i++) fw[o + i] = t.charCodeAt(i); });
    fdv.setUint32(4, 36 + 4800 * 4, true); fdv.setUint32(16, 16, true); fdv.setUint16(20, 3, true); fdv.setUint16(22, 1, true);
    fdv.setUint32(24, 48000, true); fdv.setUint32(28, 48000 * 4, true); fdv.setUint16(32, 4, true); fdv.setUint16(34, 32, true); fdv.setUint32(40, 4800 * 4, true);
    for (let i = 0; i < 4800; i++) fdv.setFloat32(44 + 4 * i, i === 100 ? Infinity : i === 200 ? NaN : 0.5 * Math.pow(10, -3 * i / 4800) * rnd(), true);
    const dec = await O.decode(fw.buffer);
    const allFinite = dec.chans.every(x => x.every(Number.isFinite)), nonzero = O.prepare(dec.chans, {})[0].some(v => v !== 0);
    ok(allFinite && nonzero, 'a float file with Inf and NaN in it: those made 0, the IR still there', [allFinite, nonzero]);
    // what is already on the drive: Install replaces only a reverb made here
    const d2 = memDir('S4');
    ok((await O.existing(d2, 'TEST_IR')) === null, 'nothing there yet');
    await Pk.writeFolder(d2, 'TEST_IR', files);
    const mine = await O.existing(d2, 'TEST_IR');
    ok(mine && mine.mine && mine.file === 'test ir.wav', 'a reverb made here, and the file it was made from', mine);
    const other = await (await d2.getDirectoryHandle('PLUGINS')).getDirectoryHandle('MY_HALL.torsoplugin', { create: true });
    for (const [n, text] of [['settings.txt', 'ir = mine.wav\nmix = 0.9\n'], ['metadata.json', '{"name": "MY HALL", "creator": "me"}']]) {
      const w = await (await other.getFileHandle(n, { create: true })).createWritable(); await w.write(text); await w.close();
    }
    const handMade = await O.existing(d2, 'MY_HALL');
    const withClap = await (async () => { const w = await (await (await (await d2.getDirectoryHandle('PLUGINS')).getDirectoryHandle('TEST_IR.torsoplugin')).getFileHandle('TEST_IR.clap', { create: true })).createWritable(); await w.write('x'); await w.close(); return O.existing(d2, 'TEST_IR'); })();
    ok(handMade && !handMade.mine && withClap && !withClap.mine, 'a folder made by hand, or with a .clap in it: not one Install may replace', [handMade, withClap]);
    // the notice before the first Install names the reverb's own folder
    const agreed = localStorage.getItem('s4tools.plugins.notice');
    localStorage.removeItem('s4tools.plugins.notice');
    const asked = Pk.notice(d2, 'Install', 'TEST_IR');
    for (let k = 0; k < 100 && !$('.modal'); k++) await sleep(25);
    const nt = $('.modal') ? $('.modal').textContent : '';
    const cancel = $$('.modal .btn').find(b => b.textContent === 'Cancel');
    if (cancel) cancel.click();
    ok(!(await asked) && /TEST_IR\.torsoplugin, your own reverb/.test(nt) && /S4T_\* folders and TEST_IR\.torsoplugin in PLUGINS/.test(nt), 'the notice names its folder, to write and to undo', nt.slice(0, 200));
    if (agreed !== null) localStorage.setItem('s4tools.plugins.notice', agreed);
    // the reverbs s4tools knows (made here, or found on a drive): Live names their knobs, Build can pick them
    const knownBefore = localStorage.getItem('s4tools.ownir.made');
    try {
      O.remember('TEST_KNOWN', { Mix: 0.6, Pre: 20 }, 'k.wav');
      const kp = S4.user.plugin('TEST_KNOWN');
      ok(kp && kp.own && kp.params.length === 6 && kp.params[0].default === 0.6 && kp.params[1].default === 20 && kp.params[3].default === 16000,
        'a reverb s4tools knows: its six knobs, starting where it was made', kp && kp.params.map(c => c.default));
      const sp = S4.user.items('space', ''), mt = S4.user.items('material', '');
      ok(sp.some(i => i.value === 'USER:TEST_KNOWN' && i.hint === 'your own reverb') && !mt.some(i => i.value === 'USER:TEST_KNOWN'),
        'Build and Live offer it in the effect slots, not MATERIAL');
      const lk = S4.user.liveKnobs('TEST_KNOWN', 'space');
      ok(lk.length === 6 && !lk.some(c => c.generic) && lk.map(c => c.label).join() === 'Mix,Pre,LoCut,HiCut,Width,Level', 'Live: its knobs by name', lk.map(c => c.label));
      const kb = S4.user.block('TEST_KNOWN');
      ok(kb.plugin_path === '/data/PLUGINS/TEST_KNOWN.torsoplugin' && kb.param1.value === 0.6 && kb.param6.value === 0 && !kb.param7,
        'Build: its block, every knob stored at its start', kb);
      const ps = O.parseSettings(td.decode(get('settings.txt').data));
      ok(ps.file === 'test ir.wav' && ps.values.Mix === 0.4 && ps.values.Pre === 12 && ps.values.Level === -2, 'its settings.txt read back: the knobs\' starts and the file', ps);
      // the drive: Check finds it, Install gives it the pack's compiled part when it has another
      const d3 = memDir('S4');
      await Pk.writeFolder(d3, 'TEST_IR', files);
      let stt = await Pk.status(d3);
      ok(stt.own.length === 1 && stt.own[0].id === 'TEST_IR' && stt.own[0].current && !stt.others.includes('TEST_IR'), 'Check: a reverb of your own, its compiled part current', stt.own.map(o => [o.id, o.current]));
      const extFile = (await d3.getDirectoryHandle('PLUGINS')).kids.get('TEST_IR.torsoplugin').kids.get(O.EXT);
      extFile.data = extFile.data.slice(0, 1000);
      stt = await Pk.status(d3);
      const ins = await Pk.install(d3, []);
      const after = await Pk.status(d3);
      ok(!stt.own[0].current && ins.refreshed.join() === 'TEST_IR' && after.own[0].current && same(extFile.data, ext.data),
        'an older compiled part: Install all brings the pack\'s', [stt.own[0].current, ins.refreshed, after.own[0].current]);
      // Install touches nothing else: a plugin of another maker, or a hand copy of the pack's reverb, keeps its files
      const putFolder = async (drv, name, files) => {
        const d = await (await drv.getDirectoryHandle('PLUGINS', { create: true })).getDirectoryHandle(`${name}.torsoplugin`, { create: true });
        for (const [n, text] of Object.entries(files)) { const w = await (await d.getFileHandle(n, { create: true })).createWritable(); await w.write(text); await w.close(); }
        return d;
      };
      const someone = await putFolder(d3, 'SOMEONES', { 'metadata.json': '{"creator": "me"}', [O.EXT]: 'x'.repeat(100) });
      const copy = await putFolder(d3, 'MY_COPY', { 'metadata.json': '{"creator": "s4tools"}', [O.EXT]: 'y'.repeat(100) });
      await putFolder(d3, 'NULLMETA', { 'metadata.json': 'null' });
      extFile.data = extFile.data.slice(0, 1000);
      const ins2 = await Pk.install(d3, []);
      ok(ins2.refreshed.join() === 'TEST_IR' && someone.kids.get(O.EXT).data.length === 100 && copy.kids.get(O.EXT).data.length === 100,
        'Install updates only reverbs made here, and only their compiled part', [ins2.refreshed, someone.kids.get(O.EXT).data.length, copy.kids.get(O.EXT).data.length]);
      // the view's Check remembers the reverbs it finds, and forgets a remembered name that holds something else now
      O.remember('SOMEONES', {}, 'gone.wav');
      const keep = { supported: S4.drive.supported, root: S4.drive.root, known: S4.drive.known };
      S4.drive.supported = true; S4.drive.root = async () => d3; S4.drive.known = async () => null;
      try {
        O.forget('TEST_IR');
        view('live'); view('plugins');
        $$('.pg-bar .btn').find(b => /^Check the S-4$/.test(b.textContent)).click();
        for (let k = 0; k < 200 && !/reverb of your own/.test($('.pg-status').textContent); k++) await sleep(25);
        ok(!!S4.user.plugin('TEST_IR') && !S4.user.plugin('SOMEONES') && /1 reverb of your own\./.test($('.pg-status').textContent),
          'Check: the reverb of your own remembered, a name holding another plugin forgotten', [$('.pg-status').textContent, Object.keys(O.known())]);
      } finally { Object.assign(S4.drive, keep); }
      // any name a drive can hold, not those of plain objects; settings.txt read as the engine reads it
      O.remember('My_Hall_2', {}, 'x.wav');
      ok(!!S4.user.plugin('My_Hall_2') && !O.plugin('toString') && !O.plugin('constructor') && (O.remember('S4T_VERB', {}), !O.plugin('S4T_VERB') || O.plugin('S4T_VERB') === null),
        'remembered: any folder name, not the pack\'s, not toString');
      const ps2 = O.parseSettings('# x\nMIX = 0.7 # a comment\nmix = 0.2\npredelay=30\nlevel = nope\n');
      ok(ps2.values.Mix === 0.2 && ps2.values.Pre === 30 && !('Level' in ps2.values), 'settings.txt: keys in any case, comments, the later line', ps2.values);
    } finally {
      if (knownBefore === null) localStorage.removeItem('s4tools.ownir.made'); else localStorage.setItem('s4tools.ownir.made', knownBefore);
    }
    // its part of the Plugins view
    view('live'); view('plugins');
    for (let k = 0; k < 80 && !$('.oi'); k++) await sleep(25);
    const sec = $('.oi');
    ok(sec && !sec.closest('.pg-groups') && $$('.oi-bar .btn', sec).length === 3 && $$('.oi-bar .btn', sec).every(b => b.disabled) && $$('.oi-knob', sec).length === 6,
      'the Plugins view: the section (after the plugin groups, not among them), its buttons off until a file is chosen');
  });

  await section('user devices in Build', async () => {
    const U = S4.user;
    await S4.pack.load();
    view('build');
    await S4.build.importEntries(S4.s4p.entriesFromZip(await S4.zip.read(new File([zipBlob], 'v5.zip'))), { noConfirm: true, quiet: true });
    const si = S4.cr.proj.scenes.findIndex(Boolean), tr = t => S4.cr.proj.scenes[si].tracks[t];
    const labels = () => $$('.bd-insp .kgrid .knob .k-label').map(x => x.textContent);
    const byIndex = id => S4.pack.get(id).params.slice().sort((a, b) => a.index - b.index);
    $$('.bd-pads .pad')[si].click();
    press($$('.blane')[0]);
    $('.itab[data-tab="sample"]').click();
    // MATERIAL: a synth from the pack, every knob at its default, by name
    $$('.blane')[0].querySelector('.mat').click();
    ok(menuItems().some(x => x.startsWith('USER · S4T SYNTH')) && !menuItems().some(x => x.startsWith('USER · S4T VERB')), 'the material menu offers the pack\'s instruments', menuItems());
    pick('USER · S4T SYNTH');
    const mb = () => tr(0).user && tr(0).user.material;
    ok(tr(0).device === 'USER' && U.idOf(mb()) === 'S4T_SYNTH' && mb().plugin_path === '/data/PLUGINS/S4T_SYNTH.torsoplugin', 'USER · S4T SYNTH picked', [tr(0).device, mb()]);
    ok($$('.blane')[0].querySelector('.mat').textContent.includes('S4T SYNTH'), 'the lane shows the plugin');
    ok(byIndex('S4T_SYNTH').every(c => mb()['param' + (c.index + 1)].value === S4.pack.defaultOf(c)), 'every knob stored at the plugin\'s default', mb());
    ok(labels().join() === byIndex('S4T_SYNTH').map(c => c.label).join(), 'its knobs by name', labels());
    ok(/silent here/.test($('.bd-insp').textContent), 'the preview says the track is silent');
    key($$('.bd-insp .kgrid .knob')[14], 'End'); // Octave
    ok(mb().param15.value === 2 && $$('.bd-insp .kgrid .knob')[14].querySelector('.k-val').textContent === '+2', 'a knob in its own units', [mb().param15, $$('.bd-insp .kgrid .knob')[14].textContent]);
    // COLOR: a reverb, its knobs with units, its Freeze button
    $('.itab[data-tab="fx"]').click();
    $$('.bd-insp .seg.wide button').find(b => b.textContent === 'DEFORM').click();
    $('.bd-insp .dev-chip').click();
    ok(menuItems()[0] === 'DEFORM' && menuItems().some(x => x.startsWith('USER · S4T VERB')) && !menuItems().some(x => x.includes('S4T SYNTH')), 'COLOR offers DEFORM and the pack\'s effects', menuItems());
    pick('USER · S4T VERB');
    const cb = () => tr(0).user && tr(0).user.color;
    ok(U.idOf(cb()) === 'S4T_VERB' && $$('.bd-insp .ihead .lbl.bright')[1].textContent.endsWith('S4T VERB'), 'USER · S4T VERB in COLOR', cb());
    ok($$('.bd-insp .seg.wide button').some(b => b.textContent === 'USER') && !$('.bd-insp .fx-onoff'), 'the slot reads USER, without On / Bypass');
    ok(labels().join() === 'Size,Damp,Width,Mix,Pre' && /ms$/.test($$('.bd-insp .kgrid .knob .k-val')[4].textContent), 'VERB knobs, Pre in ms', [labels(), $$('.bd-insp .kgrid .knob .k-val')[4].textContent]);
    ok(/passes the sound through/.test($('.bd-insp').textContent), 'the preview says it passes the sound through');
    key($$('.bd-insp .kgrid .knob')[3], 'Home'); // Mix
    $$('.bd-insp .user-act .seg button').find(b => b.textContent === 'ON').click();
    ok(cb().param4.value === 0 && cb().action1.value === 1, 'Mix 0 and Freeze ON stored', cb());
    ok($('.itab[data-tab="fx"]').classList.contains('lit'), 'Effects tab lit');
    // MOD 2: S4T STEPS
    $('.itab[data-tab="mods"]').click();
    $$('.bd-insp .mod-slots button')[1].click();
    $$('.bd-insp .mod-top .seg button').find(b => b.textContent === 'USER').click();
    const m2 = () => S4.s4p.peek(tr(0), 'modulator2');
    ok(m2().selected === 5 && U.idOf(m2().user) === 'S4T_STEPS' && labels().join() === byIndex('S4T_STEPS').map(c => c.label).join(), 'MOD 2: USER · S4T STEPS', [m2(), labels()]);
    key($$('.bd-insp .kgrid .knob')[5], 'End'); // Seed
    ok(m2().user.param6.value === 127, 'its Seed stored', m2().user.param6);
    // a project from the S-4 with a plugin s4tools doesn't have (T2 GRANULAR): written back as it was
    const b1 = await S4.s4p.build(S4.cr.proj), pf = b1.files.find(f => /project\.json$/.test(f.name));
    const j1 = JSON.parse(typeof pf.data === 'string' ? pf.data : new TextDecoder().decode(pf.data));
    const other = { plugin_path: '/data/PLUGINS/MYTHING.torsoplugin', param1: { value: 0.3, mode: '' }, param2: { value: 7, mode: '' }, action1: { value: 1 }, array_data: [] };
    const t1 = j1.data.scenes[String(si)].tracks[1];
    t1.granular = Object.assign(t1.granular || {}, { selected: 1, user: other });
    pf.data = JSON.stringify(j1);
    const j0 = j1.data.scenes[String(si)].tracks[0];
    ok(j0.material.selected === 3 && j0.color.selected === 1 && j0.modulator2.selected === 5 && U.idOf(j0.color.user) === 'S4T_VERB', 'exported: selected and user per slot', [j0.material.selected, j0.color.selected, j0.modulator2.selected]);
    const kept = JSON.parse(JSON.stringify(j0));
    // export -> import -> export: the same project
    await S4.build.importEntries(S4.s4p.entriesFromZip(await S4.zip.read(new File([S4.zip.write(b1.files)], 'u.zip'))), { noConfirm: true, quiet: true });
    ok(tr(0).device === 'USER' && JSON.stringify(tr(0).user.material) === JSON.stringify(kept.material.user) && JSON.stringify(tr(0).user.color) === JSON.stringify(kept.color.user), 'imported: the material and COLOR plugins', tr(0).user);
    ok(JSON.stringify(S4.s4p.peek(tr(0), 'modulator2')) === JSON.stringify(kept.modulator2) && JSON.stringify(tr(1).user.granular) === JSON.stringify(other), 'imported: the modulator and the unknown plugin');
    const b2 = await S4.s4p.build(S4.cr.proj), j2 = JSON.parse(b2.files.find(f => /project\.json$/.test(f.name)).data);
    ok(JSON.stringify(j2) === JSON.stringify(j1), 'USER devices: export, import, export gives the same project.json');
    // the unknown plugin: its folder name, its stored knobs
    $$('.bd-pads .pad')[si].click();
    press($$('.blane')[1]);
    $('.itab[data-tab="fx"]').click();
    $$('.bd-insp .seg.wide button').find(b => b.textContent === 'USER').click();
    ok($('.bd-insp .dev-chip').textContent === 'USER · MYTHING' && labels().join() === 'PARAM 1,PARAM 2' && /doesn.t know MYTHING/.test($('.bd-insp').textContent), 'a plugin not in the pack shows its folder and stored knobs', [$('.bd-insp .dev-chip').textContent, labels()]);
    // the routing targets know the plugin's knobs
    press($$('.blane')[0]);
    $('.itab[data-tab="mods"]').click();
    $$('.bd-insp .mod-rh .btn')[0].click();
    ok(menuItems().some(x => /S4T VERB Size/.test(x)) && !menuItems().some(x => /DEFORM/.test(x)), 'routings offer the plugin\'s knobs in its slot', menuItems().filter(x => /VERB|DEFORM/.test(x)).slice(0, 4));
    S4.closeMenu();
    // back to the device: on, and written as the S-4's own again
    $('.itab[data-tab="fx"]').click();
    $$('.bd-insp .seg.wide button').find(b => b.textContent === 'USER').click();
    $('.bd-insp .dev-chip').click();
    pick('DEFORM');
    const b3 = await S4.s4p.build(S4.cr.proj), j3 = JSON.parse(b3.files.find(f => /project\.json$/.test(f.name)).data).data.scenes[String(si)].tracks[0];
    ok(!tr(0).user.color && j3.color.selected === 0 && j3.color.deform && U.idOf(j3.color.user) === 'S4T_VERB', 'DEFORM again: selected 0, the plugin\'s block kept beside it', j3.color.selected);
    // the export report names the plugins
    $$('#subbar .btn')[0].click(); pick('Export as a zip');
    for (let k = 0; k < 60 && !downloads.length; k++) await sleep(100);
    downloads.pop();
    ok(/S4T SYNTH, S4T STEPS|S4T STEPS, S4T SYNTH/.test($('.report').textContent) && /MYTHING/.test($('.report').textContent) && /Plugins view/.test($('.report').textContent), 'the zip export names the plugins it needs', $('.report') && $('.report').textContent.slice(0, 400));
    key(document, 'Escape');
    // a reverb of your own that s4tools knows (js/ownir.js): offered with the pack's effects, its six knobs by name,
    // and an export names it as one that has to be on the S-4 already
    const knownB = localStorage.getItem('s4tools.ownir.made');
    try {
      S4.ownir.remember('TEST_OWN', { Mix: 0.5 }, 'own.wav');
      press($$('.blane')[1]);
      $('.itab[data-tab="fx"]').click();
      $$('.bd-insp .seg.wide button').find(b => b.textContent === 'DEFORM').click();
      $('.bd-insp .dev-chip').click();
      ok(menuItems().some(x => x.startsWith('USER · TEST OWN')), 'COLOR offers a reverb of your own', menuItems().filter(x => /USER/.test(x)).slice(-3));
      pick('USER · TEST OWN');
      const ob = () => tr(1).user && tr(1).user.color;
      ok(U.idOf(ob()) === 'TEST_OWN' && ob().param1.value === 0.5 && labels().join() === 'Mix,Pre,LoCut,HiCut,Width,Level', 'picked: its six knobs by name, from where it was made', [ob(), labels()]);
      const u = U.used(S4.cr.proj);
      ok(u.own.includes('TEST_OWN') && !u.pack.includes('TEST_OWN') && !u.other.includes('TEST_OWN'), 'a project with it: one of your own, not the pack\'s', u);
      $('.bd-insp .dev-chip').click();
      pick('DEFORM');
    } finally {
      if (knownB === null) localStorage.removeItem('s4tools.ownir.made'); else localStorage.setItem('s4tools.ownir.made', knownB);
    }
    userScene = si;
  });

  await section('user devices in Live', async () => {
    const U = S4.user, st = S4.state, si = userScene;
    view('live');
    S4.follow.settings.on = true;
    S4.ctl.launch(si + 1);
    take();
    const t0 = st.tracks[0];
    ok(t0.devices.material === 'USER' && t0.plugins.material === 'S4T_SYNTH' && t0.modTypes[1] === 'USER' && t0.plugins.modulator2 === 'S4T_STEPS'
      && st.tracks[1].devices.granular === 'USER' && st.tracks[1].plugins.granular === 'MYTHING', 'following the project: its plugins per slot', [t0.devices, t0.plugins, t0.modTypes]);
    const tile = (t, k) => $$('.lane')[t].querySelectorAll('.tile')[k];
    ok(tile(0, 0).querySelector('.tile-dev').textContent.startsWith('S4T SYNTH') && tile(1, 1).querySelector('.tile-dev').textContent.startsWith('MYTHING'), 'the tiles show the plugins');
    ok(t0.vals['USER.60'] === U.toCC({ min: -2, max: 2 }, 2) && S4.ctl.format('p.0.material.60', t0.vals['USER.60']) === '+2', 'the project\'s Octave +2 on CC 60', [t0.vals['USER.60'], S4.ctl.format('p.0.material.60', t0.vals['USER.60'])]);
    // a CC onto a plugin knob as measured on the S-4 (VERIFY.md, 2026-12-07): linear, a choice the nearest state, `curve` exponential
    const rate = { min: 1, max: 20 }, shape = { states: ['SINE', 'SQUARE', 'SAW'] }, level = { min: 0, max: 1, curve: 2 };
    ok(Math.abs(U.fromCC(rate, 64) - 10.575) < 0.001 && U.fromCC(shape, 64) === 1 && U.fromCC(shape, 42) === 1 && U.fromCC(shape, 21) === 0
      && Math.abs(U.fromCC(level, 64) - 0.2723) < 0.0005 && Math.abs(U.fromCC(level, 96) - 0.5533) < 0.0005
      && U.toCC(level, U.fromCC(level, 96)) === 96 && U.toCC(shape, 1) === 64 && U.toCC(rate, 20) === 127,
    'a CC onto a plugin knob maps as the S-4 does', [U.fromCC(rate, 64), U.fromCC(shape, 64), U.fromCC(level, 64), U.toCC(level, U.fromCC(level, 96))]);
    // a synth in SPACE (an imported project can have one): knobs 11-16 would be CC 120-125, MIDI's channel-mode
    // messages, so nothing sends them; Build still edits all 16
    const synthCCs = U.knobs('S4T_SYNTH', 'space').map(c => U.CC0.space + c.n - 1);
    ok(synthCCs.length === 10 && Math.max(...synthCCs) === 119 && U.liveKnobs('S4T_SYNTH', 'space').length === 10 && U.allKnobs('S4T_SYNTH', 'space').length === 16,
      'a synth in SPACE: no knob on CC 120 or above', [synthCCs, U.allKnobs('S4T_SYNTH', 'space').length]);
    // each knob of a USER slot sends the slot's CC: first CC + n - 1, on the track's channel
    const sends = (t, ids, ccOf, what) => {
      take();
      const knobs = $$('.lv-insp .kgrid .knob');
      ok(knobs.length === ids.length, `${what}: a knob each`, [knobs.length, ids.length]);
      knobs.forEach((k, n) => {
        const v0 = S4.ctl.get(k.dataset.target);
        key(k, v0 >= 127 ? 'ArrowDown' : 'ArrowUp');
        const exp = hex([0xB0 | t, ccOf(n), v0 >= 127 ? 126 : v0 + 1]), got = take();
        ok(got.length === 1 && got[0] === exp, `${what} knob ${n + 1} sends CC ${ccOf(n)} on ch ${t + 1}`, { got, exp });
      });
    };
    S4.ctl.select(0, 'material');
    ok($$('.lv-insp .knob .k-label').map(x => x.textContent).join() === S4.pack.get('S4T_SYNTH').params.map(c => c.label).join(), 'Live names the synth\'s knobs');
    sends(0, S4.ctl.paramIds(0, 'material'), n => 46 + n, 'T1 S4T SYNTH');
    S4.ctl.select(0, null, 1);
    ok($('.lv-insp .insp-dev').textContent.startsWith('S4T STEPS') && $$('.lv-insp .knob .k-label')[1].textContent === 'Div', 'MOD 2 shows S4T STEPS');
    ok(S4.ctl.format('mod.0.23', 0) === '1/4' && S4.ctl.parse('mod.0.23', '1/16') === 85, 'a stepped choice: its names, evenly over the CCs', [S4.ctl.format('mod.0.23', 0), S4.ctl.parse('mod.0.23', '1/16')]);
    sends(0, S4.ctl.modIds(0, 1), n => 14 + 8 + n, 'T1 MOD 2 S4T STEPS');
    S4.ctl.select(1, 'granular');
    ok($$('.lv-insp .knob .k-label')[0].textContent === 'KNOB 1' && /doesn.t know MYTHING/.test($('.lv-insp').textContent), 'a plugin s4tools doesn\'t know: plain knobs');
    sends(1, S4.ctl.paramIds(1, 'granular'), n => 62 + n, 'T2 MYTHING');
    // without a Build project: say what's in the slot, remembered with Live's settings
    S4.follow.settings.on = false;
    S4.ctl.select(2, 'space');
    $('.lv-insp .insp-dev').click();
    ok(menuItems().some(x => x.startsWith('VAST')) && menuItems().some(x => x.startsWith('USER · S4T DELAY')) && menuItems().some(x => x.startsWith('USER · another plugin')), 'the slot\'s menu offers plugins', menuItems());
    pick('USER · S4T DELAY');
    ok(st.tracks[2].devices.space === 'USER' && st.tracks[2].plugins.space === 'S4T_DELAY' && tile(2, 4).textContent.includes('S4T DELAY'), 'S4T DELAY in T3 SPACE');
    ok(S4.ctl.format(`p.2.space.110`, S4.ctl.get('p.2.space.110')) === '120' && S4.ctl.format('p.2.space.111', S4.ctl.get('p.2.space.111')) === '1/8', 'it starts at the plugin\'s defaults', [S4.ctl.format('p.2.space.110', S4.ctl.get('p.2.space.110')), S4.ctl.format('p.2.space.111', S4.ctl.get('p.2.space.111'))]);
    sends(2, S4.ctl.paramIds(2, 'space'), n => 110 + n, 'T3 S4T DELAY');
    take();
    $$('.lv-insp .insp-tools .ib')[0].click();
    ok(S4.ctl.isBypassed(2, 'space') && take().includes(hex([0xB2, 117, 0])), 'switching it off zeroes its Mix (CC 117)');
    $$('.lv-insp .insp-tools .ib')[0].click();
    take();
    S4.ctl.select(3, 'filter');
    $('.lv-insp .insp-dev').click();
    pick('USER · another plugin');
    sends(3, S4.ctl.paramIds(3, 'filter'), n => 78 + n, 'T4 another plugin');
    S4.ctl.select(2, null, 3);
    $('.lv-insp .insp-dev').click();
    pick('USER · S4T STEPS');
    ok(st.tracks[2].modTypes[3] === 'USER' && st.tracks[2].plugins.modulator4 === 'S4T_STEPS', 'S4T STEPS in T3 MOD 4');
    sends(2, S4.ctl.modIds(2, 3), n => 14 + 24 + n, 'T3 MOD 4 S4T STEPS');
    await sleep(400);
    ok(S4.store.get('ctl').tracks[2].plugins.space === 'S4T_DELAY', 'remembered', S4.store.get('ctl').tracks[2].plugins);
    // the MIDI channel footers are gone
    const macOpen = !folded('macros');
    setPane('macros', true);
    S4.ctl.select(0, 'color');
    ok(!$$('.insp-foot').length && !/MIDI channel/i.test($('#view-live').textContent), 'no MIDI channel footers (device)');
    S4.ctl.select(0, null, 0);
    ok(!$$('.insp-foot').length && !/MIDI channel/i.test($('#view-live').textContent), 'no MIDI channel footers (modulator, macros)');
    // Black and White: the plugin's pages readable
    const th0 = S4.theme.get();
    for (const th of ['black', 'white']) {
      S4.theme.set(th);
      await sleep(250);
      S4.ctl.select(2, 'space');
      ok(audit(3).length === 0, `${th}: a plugin in Live is readable`, audit(3).slice(0, 5));
      ok(!overflow().some(x => /^\.(lv-insp|insp-head|tiles|lane|lane-head) /.test(x)), `${th}: a plugin in Live fits`, overflow());
      view('build');
      press($$('.blane')[0]);
      $('.itab[data-tab="sample"]').click();
      ok(audit(3).length === 0, `${th}: a plugin in Build is readable`, audit(3).slice(0, 5));
      ok(!overflow().some(x => /^\.(bd-insp|ibody|itabs|blane|bl-head) /.test(x)), `${th}: a plugin in Build fits`, overflow());
      view('live');
    }
    S4.theme.set(th0);
    setPane('macros', macOpen);
    // Live back to the S-4's defaults
    st.tracks.forEach((tr, t) => { S4.SLOTS.forEach(s => S4.ctl.setDevice(t, s.id, s.devices[0])); tr.modTypes = ['RANDOM', 'RANDOM', 'WAVE', 'WAVE']; tr.plugins = {}; });
    S4.follow.settings.on = true;
    S4.emit('device');
    await S4.build.importEntries(S4.s4p.entriesFromZip(await S4.zip.read(new File([zipBlob], 'v5.zip'))), { noConfirm: true, quiet: true });
    S4.ctl.launch(1);
    take();
  });

  // ---------- settings and themes ----------
  await section('settings', async () => {
    S4.settings.open();
    ok($('.modal-head .lbl').textContent === 'Settings', 'Settings open');
    ok($('.set-status').textContent.includes('Talking to MIDI function'), 'status names the S-4', $('.set-status').textContent);
    ok($$('.modal .swatch').length === S4.theme.LIST.length, 'a swatch per theme');
    ok($$('.modal select').length === 3, 'two ports and the scene channel');
    ok($$('.modal .set-tab').length === 6 && $$('.modal .set-pane:not([hidden])').length === 1, 'one category shown at a time');
    $('.modal .set-tab[data-tab="look"]').click();
    ok(!$('.modal .set-pane[data-pane="look"]').hidden && $('.modal .set-pane[data-pane="ports"]').hidden && S4.store.get('settingsTab') === 'look', 'a category opens its page and is remembered');
    const sw = $('.modal .swatch[data-pick="white"]');
    sw.click();
    ok(document.documentElement.dataset.theme === 'white' && sw.classList.contains('on') && $$('.modal .swatch.on').length === 1, 'a swatch picks its theme');
    $$('.modal .swatch')[0].click();
    ok(['white', 'black'].includes(document.documentElement.dataset.theme) && S4.theme.get() === 'system', 'System resolves to white or black', document.documentElement.dataset.theme);
    const tr = $$('.modal .seg').find(s => s.textContent.includes('MIDI start'));
    tr.children[1].click();
    ok(M.settings.transport === 'realtime', 'start / stop: MIDI start');
    take();
    S4.state.playing = false; s4playing = false;
    tap($('[data-target="btn.play"]'));
    ok(take()[0] === 'fa', 'START is a MIDI start now');
    await sleep(100);
    tap($('[data-target="btn.play"]'));
    ok(take()[0] === 'fc', 'and STOP');
    tr.children[0].click();
    $$('.modal .btn').find(b => b.textContent.startsWith('Send every value')).click();
    ok(sent.length > 200, 'Resend sends every value', sent.length);
    take();
    await sleep(80);
    ok($$('.mon-row').length > 0, 'MIDI monitor lists messages');
    key(document, 'Escape');
  });

  await section('themes', async () => {
    const res = {};
    for (const th of S4.theme.LIST.map(x => x.id).filter(x => x !== 'system')) {
      S4.theme.set(th);
      await sleep(250); // past the colour transitions
      const ink = tok('--ink'), bg = tok('--bg'), card = tok('--card'), mute = tok('--mute'), oa = tok('--on-accent'), ot = tok('--on-t');
      const c = {
        ink: ratio(ink, bg), mute: ratio(mute, card),
        // one accent per theme, and red for errors (css/themes.css): text sits on both as fills, and red is a text colour too
        accent: Math.min(...['--accent', '--learn', '--ok', '--err'].map(n => ratio(oa, tok(n)))),
        err: ratio(tok('--err'), card),
        onTrack: Math.min(...['--t1', '--t2', '--t3', '--t4'].map(n => ratio(ot, tok(n)))),
        trackOnCard: Math.min(...['--t1', '--t2', '--t3', '--t4'].map(n => ratio(tok(n), card))),
      };
      res[th] = Object.fromEntries(Object.entries(c).map(([k, v]) => [k, +v.toFixed(2)]));
      ok(c.ink >= 7, `${th}: text on the page`, c.ink);
      ok(c.mute >= 3, `${th}: muted labels`, c.mute);
      ok(c.accent >= 3, `${th}: text on accent fills`, c.accent);
      ok(c.err >= 3, `${th}: red text on panels`, c.err);
      ok(c.onTrack >= 2.4, `${th}: numbers on track colours`, c.onTrack);
      ok(c.trackOnCard >= 2.2, `${th}: track colours on panels`, c.trackOnCard);
      ok(overflow().length === 0, `${th}: nothing overflows`, overflow());
      for (const v of ['live', 'build', 'plugins']) {
        view(v);
        const low = audit(3);
        ok(low.length === 0, `${th} ${v}: every text readable`, low.slice(0, 8));
      }
      // learning bar and a dialog
      view('live');
      S4.listen.toggle(true);
      ok(audit(3).length === 0, `${th}: learn bar readable`, audit(3).slice(0, 5));
      S4.listen.toggle(false);
      S4.settings.open();
      ok(audit(3).length === 0, `${th}: settings readable`, audit(3).slice(0, 5));
      key(document, 'Escape');
    }
    T.notes.contrast = res;
    S4.theme.set('system');
  });

  await section('knob handling', async () => {
    view('live');
    S4.ctl.select(0, 'granular');
    const k = $('.lv-insp .knob'), id = k.dataset.target, r = k.getBoundingClientRect();
    const drag = (dy, shift) => {
      k.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0, pointerId: 1, clientX: r.x + 20, clientY: r.y + 30, shiftKey: !!shift }));
      k.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerId: 1, clientX: r.x + 20, clientY: r.y + 30 - dy, shiftKey: !!shift }));
      k.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, pointerId: 1 }));
    };
    S4.ctl.set(id, 64);
    drag(45);
    ok(Math.abs(S4.ctl.get(id) - 96) <= 2, 'dragging up a quarter of the way', S4.ctl.get(id));
    drag(-45);
    ok(Math.abs(S4.ctl.get(id) - 64) <= 2, 'and back down', S4.ctl.get(id));
    S4.ctl.set(id, 64);
    drag(45, true);
    ok(Math.abs(S4.ctl.get(id) - 70) <= 2, 'Shift-drag is five times finer', S4.ctl.get(id));
    S4.ctl.set(id, 64);
    k.dispatchEvent(new WheelEvent('wheel', { deltaY: -100, bubbles: true, cancelable: true }));
    ok(S4.ctl.get(id) === 65, 'wheel up');
    key(k, 'ArrowUp', { shiftKey: true });
    ok(S4.ctl.get(id) === 75, 'Shift-arrow steps by ten');
    key(k, 'End'); ok(S4.ctl.get(id) === 127, 'End');
    key(k, 'Home'); ok(S4.ctl.get(id) === 0, 'Home');
    k.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
    ok(S4.ctl.get(id) === S4.ctl.info(id).def, 'double-click resets');
    take();
    // typing a value (Build: the send to T1, in dB)
    view('build');
    const used = S4.cr.proj.scenes.findIndex(sc => sc && sc.tracks.some(t => t.sample));
    if (used >= 0) $$('.bd-pads .pad')[used].click();
    $('.itab[data-tab="sends"]').click();
    const kv = $('.bd-insp .kgrid .knob .k-val.k-edit');
    ok(!!kv, 'send values can be typed');
    if (kv) {
      kv.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0, pointerId: 1 }));
      const inp = $('.bd-insp .k-input');
      ok(!!inp && document.activeElement === inp, 'a field opens, focused');
      inp.value = '-6';
      key(inp, 'Enter');
      const tr = S4.cr.proj.scenes[S4.cr.sel.scene].tracks[S4.cr.sel.track];
      const v = S4.s4p.peek(tr, 'track_output').track_output.send1.value;
      ok(Math.abs(v + 6) < 0.6 && !$('.bd-insp .k-input'), 'typed -6 dB', v);
      const kv2 = $('.bd-insp .kgrid .knob .k-val.k-edit');
      kv2.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0, pointerId: 1 }));
      $('.bd-insp .k-input').value = 'nonsense';
      key($('.bd-insp .k-input'), 'Enter');
      ok(Math.abs(S4.s4p.peek(tr, 'track_output').track_output.send1.value + 6) < 0.6, 'nonsense is ignored');
      $$('.bd-insp .ihead .btn').find(b => b.textContent === 'Reset').click();
    }
    $('.itab[data-tab="sample"]').click();
  });

  await section('learn bar buttons', async () => {
    view('live');
    const L = S4.listen;
    L.learnOne('mix.pan.2');
    ctlSend(0xB0, 40, 10); ctlSend(0xB0, 40, 30); ctlSend(0xB0, 40, 50); ctlSend(0xB0, 40, 70);
    await sleep(700);
    $('#hdr .learn').click();
    ok(L.active && !$('#listenBar').hidden && $('#hdr .learn').classList.contains('on'), 'header Learn button');
    $('[data-target="mix.pan.2"]').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0, pointerId: 1 }));
    const bar = $('#listenBar');
    ok(bar.textContent.includes('now: CC 40'), 'the bar shows what it is learned to', bar.textContent);
    $$('#listenBar .btn').find(b => b.textContent === 'Forget').click();
    ok(!L.maps.some(m => m.target === 'mix.pan.2'), 'Forget in the bar');
    $$('#listenBar .btn').find(b => b.textContent === 'Done').click();
    ok(!L.active && bar.hidden, 'Done ends learning');
    L.learnOne('mix.pan.2');
    ok($$('#listenBar .btn').some(b => b.textContent === 'Cancel'), 'learning one control offers Cancel');
    $$('#listenBar .btn').find(b => b.textContent === 'Cancel').click();
    ok(!L.active, 'Cancel');
    view('build');
    ok(!$('#hdr .learn').offsetParent && !$('#hdr .transport').offsetParent, 'Learn and the transport are Live only');
    view('live');
  });

  await section('more Build paths', async () => {
    view('build');
    // importing an S-4 project folder (as the folder picker hands it over)
    const z = await S4.zip.read(new File([zipBlob], 'v5.zip'));
    const files = [...z.entries()].filter(([n]) => !n.endsWith('/')).map(([n, b]) => Object.assign(new File([b], n.split('/').pop()), { _rel: 'PROJECTS/' + n }));
    pickQueue.push(files);
    $$('#subbar .btn')[0].click(); pick('Import an S-4 project folder');
    for (let k = 0; k < 80 && !$('.modal-back'); k++) await sleep(100);
    ok($('.modal-head .lbl') && $('.modal-head .lbl').textContent === 'S-4 project opened', 'S-4 folder imported with a report');
    ok($$('.bd-pads .pad.used').length > 0, 'its scenes are there');
    key(document, 'Escape');
    // Play on the S-4 without an S-4 audio output: a message, no crash; then back to this computer
    const hwBtn = $$('#subbar .btn').find(b => b.classList.contains('hw'));
    hwBtn.click();
    for (let k = 0; k < 20 && !$('.menu'); k++) await sleep(25);
    pick('Its tracks');
    await sleep(800);
    ok(S4.hw.mode === 'here' && $('#toast').classList.contains('show'), 'playing on the S-4 explains why it cannot start', $('#toast').textContent);
    hwBtn.click();
    for (let k = 0; k < 20 && !$('.menu'); k++) await sleep(25);
    pick(menuItems().find(x => /default/i.test(x)) || 'The default output');
    await sleep(100);
    ok(S4.hw.mode === 'here' && !S4.hw.settings.hereId && /This computer/.test(hwBtn.textContent), 'the default output on this computer', hwBtn.textContent);
    // the pre-click click here and on an S-4 track (none there)
    const R = S4.rec;
    if (typeof MediaStreamTrackGenerator === 'function') {
      Object.assign(R.settings, { mode: 'count', target: 'pc', click: 's4' });
      S4.state.playing = false;
      await R.toggleCount();
      ok(/isn.t there/.test($('#toast').textContent), 'bypass click without the S-4 output: silent pre-click', $('#toast').textContent);
      await R.toggleCount();
      R.settings.click = 'local';
      await R.toggleCount();
      await sleep(300);
      await R.toggleCount();
      ok(!$('.rec-arm').classList.contains('armed'), 'local click pre-click started and cancelled');
      R.stop();
      Object.assign(R.settings, { mode: 'thresh', click: 'visual' });
      S4.emit('rec');
    }
    take();
    // a new project, then clearing out the samples nothing uses
    $$('#subbar .btn')[0].click(); pick('New project');
    ok(S4.cr.proj.name === 'Untitled' && !$$('.bd-pads .pad.used').length && $('.proj-name').value === 'Untitled', 'New project starts empty');
    const before = (await S4.idb.keys()).length;
    $$('#subbar .btn')[0].click(); pick('Clear out unused samples');
    for (let k = 0; k < 100 && !/^Cleared out|^No unused/.test($('#toast').textContent); k++) await sleep(100);
    ok((await S4.idb.keys()).length === 0, 'unused samples cleared', [before, (await S4.idb.keys()).length]);
    // an empty project can't be exported
    $$('#subbar .btn')[0].click(); pick('Export as a zip');
    await sleep(100);
    ok(/Nothing to export yet/.test($('#toast').textContent), 'nothing to export', $('#toast').textContent);
  });

  await section('live units', async () => {
    view('live');
    const st = S4.state, C = S4.ctl, keep = JSON.stringify(st.tracks[0]), keepSt = { exact: st.exact, exactOnly: st.exactOnly };
    ok(st.tracks.some(t => t.mat && t.mat.dev), 'following a scene keeps the material\'s modes for the units');
    // exact values: a fresh knob shows the S-4's default; once Live sent a CC, what that CC sets; after following
    // a project, the project's value while the knob is still at its CC
    st.exact = {}; st.exactOnly = false;
    ok(C.format('mix.pan.0', 64) === '0' && C.format('mix.pan.0', 65) === '+2.4', 'a fresh PAN at CC 64 shows the S-4\'s default, 0', [C.format('mix.pan.0', 64), C.format('mix.pan.0', 65)]);
    const panKnob = $('#view-live .knob[data-target="mix.pan.0"]');
    st.tracks[0].pan = 64;
    panKnob._update();
    ok(panKnob.classList.contains('exact'), 'its pointer is hollow: the S-4 has the value exactly');
    C.set('mix.pan.0', 64, { force: true });
    ok(C.format('mix.pan.0', 64) === '+0.8', 'once Live sent CC 64, it shows what that sets: +0.8', C.format('mix.pan.0', 64));
    ok(!panKnob.classList.contains('exact'), 'and its pointer is solid');
    st.tracks[0].devices.material = 'DISC'; st.tracks[0].modes = {}; delete st.tracks[0].mat;
    S4.ctl.setExact(st.tracks[0], { 'DISC.56': -6 });
    ok(C.format('p.0.material.56', 55) === '-6 dB' && C.format('p.0.material.56', 56) !== '-6 dB', 'a project\'s -6 dB shows as such at its CC', C.format('p.0.material.56', 55));
    ok(C.format('p.0.material.47', 13) === '120 BPM' && C.format('p.0.material.47', 14) !== '120 BPM', 'after a project, values it didn\'t set show their CC\'s', C.format('p.0.material.47', 14));
    // the units, on CC values
    S4.ctl.setExact(st.tracks[0], {}); S4.ctl.setExact(st, {}); S4.emit('device');
    ok(C.format('mix.lvl.0', 96) === '0 dB' && C.format('mix.lvl.0', 0) === '-INF', 'mixer level in dB', C.format('mix.lvl.0', 96));
    ok(C.format('p.0.material.47', 13) === '120 BPM' && C.format('p.0.material.56', 66) === '-0.2 dB', 'DISC TEMPO in BPM, LEVEL in dB', [C.format('p.0.material.47', 13), C.format('p.0.material.56', 66)]);
    ok(C.format('p.0.granular.63', 85) === '1/16' && /\//.test(C.format('mod.0.14', 99)), 'rates as note lengths', C.format('mod.0.14', 99));
    ok(C.parse('p.0.material.56', '0 dB') === 66 && C.parse('p.0.granular.63', '1/32') === 106 && C.parse('p.0.material.47', 'nonsense') === null, 'typed values become CCs');
    st.tracks[0].modes = { 'MOSAIC.63': 'free' };
    ok(/Hz$/.test(C.format('p.0.granular.63', 64)), 'a FREE rate from the project shows Hz', C.format('p.0.granular.63', 64));
    st.tracks[0].devices.material = 'TAPE'; st.tracks[0].mat = { dev: 'TAPE', grid: 4, steps: 11.25, lengthMode: '1/1', speedMode: '' };
    ok(C.format('p.0.material.49', 127) === '11 bars' && C.parse('p.0.material.49', '5') === 50, 'TAPE LENGTH in bars at the project tempo (90 BPM)');
    // round 6 (VERIFY.md): on 4/1 at 90 BPM the third step is cut to the 30 s (45 beats); FREE is seconds
    st.tracks[0].mat = { dev: 'TAPE', grid: 16, steps: 2.8125, lengthMode: '4/1', speedMode: '' };
    const tl = S4.ctl.spec('p.0.material.49');
    ok(tl && [0, 33, 37, 102, 107, 127].map(c => tl.curve.to(c)).join() === '16,16,32,32,45,45', 'TAPE LENGTH on 4/1 at 90 BPM: 16, 32, then the 30 s (45 beats)', tl && [0, 33, 37, 102, 107, 127].map(c => tl.curve.to(c)));
    ok(tl && [38, 39, 45, 32, 16, 24.1, 23.9].map(v => tl.curve.to(S4.params.cc(tl, v))).join() === '32,45,45,32,16,32,16', 'a typed length lands on the nearest step, the cut one too', tl && [38, 39, 45, 32, 16, 24.1, 23.9].map(v => S4.params.cc(tl, v)));
    // every grid at 90 and 120 BPM: each step comes back as itself, and a value lands on the nearest step
    const near = [];
    for (const bpm of [90, 120]) for (const g of [32, 16, 8, 4, 2, 1, 0.5, 0.25, 0.125, 0.0625]) {
      st.tracks[0].mat = { dev: 'TAPE', grid: g, steps: (30 * bpm) / 60 / g, lengthMode: 'x', speedMode: '' };
      const sp = S4.ctl.spec('p.0.material.49'), steps = [...new Set(Array.from({ length: 128 }, (_, c) => sp.curve.to(c)))];
      for (let i = 0; i < 200; i++) {
        const v = steps[0] + ((steps[steps.length - 1] - steps[0]) * i) / 199, got = sp.curve.to(S4.params.cc(sp, v));
        if (Math.abs(got - v) > Math.min(...steps.map(s => Math.abs(s - v))) + 1e-9) near.push([bpm, g, v, got]);
      }
    }
    ok(!near.length, 'TAPE LENGTH: a value lands on its nearest step on every grid at 90 and 120 BPM', near.slice(0, 4));
    st.tracks[0].mat = { dev: 'TAPE', grid: 32, steps: (30 * 60) / 60 / 32, lengthMode: '8/1', speedMode: '' };
    const low = S4.ctl.spec('p.0.material.49');
    ok([0, 64, 127].every(c => low.curve.to(c) === 30) && Number.isFinite(S4.params.cc(low, 32)), '8/1 at 60 BPM, under one step: the 30 s, no NaN', [low.curve.to(127), S4.params.cc(low, 32)]);
    st.tracks[0].mat = { dev: 'TAPE', lengthMode: 'free', speedMode: '' };
    const tf = S4.ctl.spec('p.0.material.49');
    ok(tf && tf.unit === 's' && Math.abs(tf.curve.to(0) - 1 / 48) < 1e-9 && Math.abs(tf.curve.to(6) - 1.4371719) < 1e-5 && tf.curve.to(127) === 30, 'TAPE LENGTH in FREE: 1/48 s to 30 s', tf && [0, 6, 127].map(c => tf.curve.to(c)));
    // an imported TAPE in FREE: Follow the project gets its seconds (S4-PROJECT.md's recorded tape, 8.749521 s)
    const ftr = { device: 'TAPE', sample: { id: 'st-free-tape', file: 'x.wav', dur: 8.75, bpm: null }, s4raw: { material: { selected: 1, tape: { speed: { value: 0, mode: '' }, length: { value: 8.749521, mode: 'free' } } } } };
    S4.s4p.snapshot(ftr);
    const fsv = S4.s4p.stored({ bpm: 90, key: 'NONE' }, ftr);
    st.tracks[0].mat = Object.assign({ dev: 'TAPE' }, fsv);
    const fsp = S4.ctl.spec('p.0.material.49');
    ok(fsv && fsv.length === 8.749521 && fsv.lengthMode === 'free' && fsp && fsp.unit === 's' && Math.round(fsp.curve.from(fsv.length)) === 37,
      'an imported FREE TAPE LENGTH follows in seconds (8.75 s: CC 37)', [fsv, fsp && fsp.curve.from(fsv.length)]);
    ok(S4.ctl.exact('master.main') === null && !S4.ctl.spec('master.main').def, "MAIN is never shown as exact: the S-4 keeps it outside the project");
    st.tracks[0].mat = { dev: 'TAPE', grid: 4, steps: 11.25, lengthMode: '1/1', speedMode: '' };
    // typing into a knob in the inspector
    Object.assign(st.tracks[0], JSON.parse(keep));
    st.tracks[0].devices.material = 'DISC'; S4.emit('device');
    $$('#view-live .lane')[0].querySelectorAll('.tile')[0].click();
    const k = $$('#view-live .lv-insp .knob').find(x => x.dataset.target === 'p.0.material.56'), kv = k && k.querySelector('.k-val.k-edit');
    ok(!!kv, 'Live values can be typed');
    if (kv) {
      C.set('p.0.material.56', 100, { send: false });
      take();
      kv.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0, pointerId: 1 }));
      const inp = $('#view-live .lv-insp .k-input');
      ok(!!inp, 'a field opens');
      if (inp) { inp.value = '-6 dB'; key(inp, 'Enter'); }
      ok(C.get('p.0.material.56') === 55 && take().includes(hex([0xB0, 56, 55])), 'typed -6 dB sends CC 55', C.get('p.0.material.56'));
    }
    Object.assign(st.tracks[0], JSON.parse(keep));
    Object.assign(st, keepSt);
    S4.emit('device');
    take();
  });

  await section('ghost files', async () => {
    // a DISC track with its own file loses its sample name, as on the S-4 when the sample is deleted
    const entries = S4.s4p.entriesFromZip(await S4.zip.read(new File([zipBlob], 'v5.zip')));
    const pj = [...entries.keys()].find(k => /project\.json$/.test(k)), prefix = pj.replace(/project\.json$/, '');
    const d = JSON.parse(new TextDecoder().decode(await entries.get(pj).read()));
    let target = null;
    for (const [k, sc] of Object.entries(d.data.scenes)) {
      sc.tracks.forEach((tr, t) => {
        const b = tr.material && tr.material.disc;
        if (!target && tr.material.selected === 0 && b && b.sample_title && !b.library_sample_path && b.scene_index === +k && b.track_index === t) target = { k: +k, t, b, f: `discs/scene${+k + 1}_track${t + 1}.wav` };
      });
    }
    ok(!!target && entries.has(prefix + target.f), 'a DISC track with its own file', target && target.f);
    if (!target) return;
    delete target.b.sample_title;
    const bytes = new TextEncoder().encode(JSON.stringify(d));
    const ghosty = new Map(entries);
    ghosty.set(pj, { size: bytes.length, read: async () => bytes.buffer });
    const r = await S4.build.importEntries(ghosty, { noConfirm: true, quiet: true });
    ok(r.ghosts.includes(target.f) && r.warnings.some(w => w.includes(target.f)), 'the import reports the deleted sample\'s file', r.ghosts);
    ok(!S4.cr.proj.scenes[target.k].tracks[target.t].sample, 'and leaves the track empty');
    const out = await S4.s4p.build(S4.cr.proj);
    ok(!out.files.some(f => f.name.endsWith(target.f)), 'an export doesn\'t have the file');
  });

  await section('update notice', async () => {
    const U = S4.update, bar = $('#updateBar'), realFetch = window.fetch, was = { mine: U.mine, latest: U.latest, later: U.later };
    let served = null; // the version.json the "site" has (null: none)
    window.fetch = (url, o) => (/version\.json$/.test(String(url))
      ? Promise.resolve(served ? new Response(JSON.stringify({ version: served })) : new Response('', { status: 404 })) : realFetch(url, o));
    try {
      U.mine = 'dev'; served = 'b';
      await U.check();
      ok(bar.hidden, 'a copy without a version never shows the notice');
      U.mine = 'a'; served = 'a';
      await U.check();
      ok(bar.hidden, 'the same version on the site: no notice');
      served = 'b';
      await U.check();
      ok(!bar.hidden && /Ctrl\+Shift\+R/.test(bar.textContent), 'a newer version on the site: the notice asks for Ctrl+Shift+R', bar.textContent);
      for (const th of S4.theme.LIST.map(x => x.id).filter(id => id !== 'system')) {
        S4.theme.set(th);
        ok(audit(3).length === 0, `${th}: the notice is readable`, audit(3).slice(0, 5));
      }
      S4.theme.set('system');
      bar.querySelector('.btn').click();
      ok(bar.hidden, 'Later hides it');
      await U.check();
      ok(bar.hidden, 'and it stays hidden for a while');
      U.later = 0;
      await U.check();
      ok(!bar.hidden, 'then it comes back while the page is still old');
      served = null;
      await U.check();
      ok(!bar.hidden, 'a failed check changes nothing');
    } finally {
      window.fetch = realFetch;
      Object.assign(U, was);
      bar.hidden = true;
    }
  });

  // ---------- when s4tools can't reach the S-4, links, About, a narrow screen ----------
  const THEMES = S4.theme.LIST.map(x => x.id).filter(id => id !== 'system');
  await section('connection notice', async () => {
    const bar = $('#connBar'), KEY = 's4tools.connBar', was = { status: M.status, out: M.out, init: M.init, hid: sessionStorage.getItem(KEY) };
    const set = (status, out) => { M.status = status; M.out = out; S4.emit('midi-ports'); };
    const btnIn = text => $$('.btn', bar).find(b => b.textContent === text);
    let inits = 0;
    M.init = async () => { inits++; };
    sessionStorage.removeItem(KEY);
    try {
      view('live');
      ok(bar && bar.hidden && M.connected(), 'the S-4 answering: no notice');
      set('init', null);
      ok(bar.hidden, 'while MIDI is being asked for: none');
      // no Web MIDI: Safari, Firefox without its add-on, a phone
      set('unsupported', null);
      ok(!bar.hidden && /Chrome or Edge on a computer/.test(bar.textContent) && /connected over USB/.test(bar.textContent) && /Plugins view works anyway/.test(bar.textContent) && /zip/.test(bar.textContent),
        'no Web MIDI: the notice says what s4tools needs, and that Plugins works', bar.textContent);
      const guide = $('a[href="docs/guide.html#1-getting-set-up"]', bar);
      ok(guide && guide.target === '_blank', 'and links the guide\'s setting up');
      ok(!$('.set-dot').classList.contains('ok') && /no MIDI in this browser/.test($('.gear').title), 'the dot on the gear as before', $('.gear').title);
      S4.settings.open();
      ok(/needs Chrome or Edge on a computer/.test($('.set-status').textContent) && !/Opera/.test($('.set-status').textContent), 'Settings gives the same answer', $('.set-status').textContent);
      key(document, 'Escape');
      ok(overflow().length === 0, 'the notice: nothing overflows', overflow());
      for (const th of THEMES) {
        S4.theme.set(th);
        ok(audit(3).length === 0, `${th}: the notice is readable`, audit(3).slice(0, 5));
      }
      S4.theme.set('system');
      view('build');
      ok(!bar.hidden, 'Build shows it too');
      view('plugins');
      ok(bar.hidden, 'Plugins works without MIDI: no notice there');
      view('live');
      btnIn('Plugins').click();
      ok(S4.app.view === 'plugins' && !$('#view-plugins').hidden, 'its Plugins button opens the Plugins view');
      view('live');
      // MIDI blocked for the page
      set('denied', null);
      ok(!bar.hidden && /blocked/.test(bar.textContent) && /site settings/.test(bar.textContent), 'MIDI blocked: said plainly', bar.textContent);
      ok(/In Firefox, use Chrome or Edge/.test(bar.textContent), 'and Firefox, which asks too, is named', bar.textContent);
      btnIn('Try again').click();
      ok(inits === 1, 'Try again asks for MIDI again');
      // no S-4: not for a moment's drop (a replug), and not in Build, which works without the S-4
      set('ready', fakeOut);
      ok(bar.hidden, 'the S-4 back: the notice goes');
      set('ready', null);
      ok(bar.hidden, 'the S-4 dropped off: not at once');
      await sleep(1700);
      ok(!bar.hidden && /No S-4 found/.test(bar.textContent) && !btnIn('Try again'), 'then: no S-4 found', bar.textContent);
      view('build');
      ok(bar.hidden, 'Build works without the S-4: no notice');
      view('live');
      // its X: hidden until the tab is closed
      $('.ib', bar).click();
      ok(bar.hidden && JSON.parse(sessionStorage.getItem(KEY) || '[]').includes('missing'), 'its X hides it for the visit');
      S4.emit('midi-ports'); view('plugins'); view('live');
      ok(bar.hidden, 'and it stays hidden');
      set('unsupported', null);
      ok(!bar.hidden, 'another reason still shows');
    } finally {
      Object.assign(M, { status: was.status, init: was.init });
      if (was.hid == null) sessionStorage.removeItem(KEY); else sessionStorage.setItem(KEY, was.hid);
      M.refresh();
    }
    ok(bar.hidden && M.out === fakeOut, 'the S-4 again: no notice');
  });

  await section('direct links', async () => {
    const n = history.length;
    view('plugins');
    ok(location.hash === '#plugins' && S4.store.get('view') === 'plugins', 'a view names itself in the address', location.hash);
    view('build');
    ok(location.hash === '#build', 'Build too', location.hash);
    view('live');
    ok(location.hash === '#live' && S4.store.get('view') === 'live', 'Live too, and still remembered for a visit without one', location.hash);
    history.replaceState(null, '', '#plugins');
    dispatchEvent(new HashChangeEvent('hashchange'));
    ok(S4.app.view === 'plugins' && !$('#view-plugins').hidden && $('#view-live').hidden, 'an address changed to #plugins opens Plugins');
    history.replaceState(null, '', '#nothing');
    dispatchEvent(new HashChangeEvent('hashchange'));
    ok(S4.app.view === 'plugins', 'one that names no view changes nothing');
    view('live');
    ok(history.length === n, 'no history entries: Back still leaves the page', [n, history.length]);
  });

  await section('about', async () => {
    S4.settings.open('about');
    const pane = $('.modal .set-pane[data-pane="about"]');
    ok(pane && !pane.hidden && $('.modal .set-tab.on').dataset.tab === 'about', 'Settings opens on About');
    const hrefs = $$('a', pane).map(a => a.getAttribute('href'));
    for (const [what, re] of [['the source', /^https:\/\/github\.com\/oneslywriter\/s4tools$/], ['Report a problem', /^https:\/\/github\.com\/oneslywriter\/s4tools\/issues\/new$/],
      ['the guide', /^docs\/guide\.html$/], ['the licence', /^LICENSE$/], ['Ko-fi', /^https:\/\/ko-fi\.com\/slywriter$/],
      ['the privacy notice', /^docs\/privacy\.html$/]]) ok(hrefs.some(x => re.test(x)), `About links ${what}`, hrefs);
    ok($$('a', pane).every(a => a.target === '_blank' && /noopener/.test(a.rel)), 'each in a new tab');
    ok($$('a.btn', pane).some(a => a.textContent === 'Report a problem'), 'Report a problem, by name');
    ok($$('a.btn', pane).some(a => a.textContent === 'Privacy' && a.getAttribute('href') === 'docs/privacy.html'), 'Privacy, by name, to docs/privacy.html');
    const txt = pane.textContent;
    ok(/not affiliated with or endorsed by Torso Electronics/.test(txt) && /no warranty \(MIT licence\)/.test(txt) && /experimental mode/.test(txt), 'unofficial, no warranty, and experimental mode', txt.slice(0, 300));
    ok($('.set-ver', pane).textContent === (S4.update.mine || 'dev'), 'the version this page runs', $('.set-ver', pane).textContent);
    ok((await fetch('LICENSE', { cache: 'no-store' })).ok, 'the licence is there to link to');
    ok(/<h1>Privacy<\/h1>/.test(await (await fetch('docs/privacy.html', { cache: 'no-store' })).text()), 'the privacy notice is there to link to');
    ok(/^## 1\. Getting set up$/m.test(await (await fetch('docs/GUIDE.md', { cache: 'no-store' })).text()), 'the guide has the setting-up section the notice links to');
    ok(overflow().length === 0, 'About: nothing overflows', overflow());
    for (const th of THEMES) {
      S4.theme.set(th);
      ok(audit(3).length === 0, `${th}: About readable`, audit(3).slice(0, 5));
      await sleep(150); // the buttons' colours ease in
      const card = getComputedStyle($('.modal')).backgroundColor, flat = $$('a.btn', pane).filter(a => getComputedStyle(a).backgroundColor === card);
      ok(!flat.length, `${th}: About's links are cells, not words on the dialog`, flat.map(a => a.textContent));
    }
    S4.theme.set('system');
    key(document, 'Escape');
    $('.brand').click();
    ok($('.modal .set-tab.on') && $('.modal .set-tab.on').dataset.tab === 'about', 'the s4tools mark opens About');
    key(document, 'Escape');
  });

  // MIDI feedback on the S-4, faked (fakeBridge): Settings says whether and how the S-4 answers; the recorder offers
  // threshold REC on the S-4 only once the S-4 reports it, writes its registers, and shows the run as the S-4 reports
  // it. The USB stick window keeps the backup stick only.
  await section('midi feedback', async () => {
    const R = S4.rec, times = { FB_WAIT: M.FB_WAIT, ARM_WAIT: R.ARM_WAIT, KEEP: R.KEEP, CHECK: R.CHECK, LOST: R.LOST };
    const was = { rec: Object.assign({}, R.settings), mat: S4.state.tracks[0].devices.material };
    M.FB_WAIT = 100; R.ARM_WAIT = 300; R.KEEP = 200; R.CHECK = 60000; R.LOST = 300;
    const fbText = () => ($('.modal .fb-status') || {}).textContent || '';
    const checkBtn = () => $$('.modal .btn').find(b => b.textContent === 'Check');
    const check = async (fb, ms = 250) => { fakeBridge = fb; checkBtn().click(); await sleep(ms); };
    const go = () => $('.rec-arm'), tgt = () => $('.rec-tgt').textContent, status = () => $('.rec-status').textContent;
    const ARM_T1 = ['bd 03 01', 'bd 09 01', 'bd 03 02', 'bd 09 1e', 'bd 03 03', 'bd 09 04', 'bd 03 00', 'bd 09 01'];
    const until = async (cond, ms) => { const t0 = performance.now(); while (!cond() && performance.now() - t0 < ms) await sleep(10); return cond(); };
    try {
      view('live');
      S4.settings.open('ports');
      const row = $$('.modal .set-row').find(r => $('.mo-title', r).textContent === 'MIDI feedback');
      ok(row && row.previousElementSibling && $('.mo-title', row.previousElementSibling).textContent === 'Controllers', 'Settings › MIDI ports has MIDI feedback, after Controllers');
      ok(row && /motorised faders or LED rings/.test(row.textContent) && /unofficial add-on that runs on the S-4/.test(row.textContent), 'it says what MIDI feedback is', row && row.textContent);
      ok(row && $$('a', row).some(a => a.getAttribute('href') === 'docs/guide.html#midi-feedback' && a.target === '_blank'), 'and links the guide');
      ok(/^### MIDI feedback$/m.test(await (await fetch('docs/GUIDE.md', { cache: 'no-store' })).text()), 'the guide has the MIDI feedback section Settings links to');
      // a stock S-4: no answer
      await check(null);
      ok(fbText().startsWith('No answer') && M.fb.status === 'none', 'a stock S-4: no answer', fbText());
      fakeBridge = { mem: 3, thresh: 2 };
      checkBtn().click();
      ok(fbText() === 'Asking the S-4…' && M.fb.status === 'asking', 'Check asks', fbText());
      await sleep(250);
      ok(fbText().includes('The S-4 answers with MIDI feedback') && fbText().includes('Threshold REC on the S-4 is installed'), 'MIDI feedback answers, with threshold REC', fbText());
      ok(M.fb.status === 'on' && M.fb.mem === 3 && M.fb.thresh === 2 && M.fb.version === 1, 'M.fb: on, reading, ready', M.fb);
      ok(S4.state.tracks[0].devices.material === 'TAPE', 'the answer brings T1\'s MATERIAL', S4.state.tracks[0].devices.material);
      ok(fbText().includes('(untested)') === M.FB_UNTESTED, 'untested, while it is');
      // the other states
      for (const [fb, want, what] of [
        [{ mem: 2, thresh: 2 }, /still finding its knobs/, 'looking'], [{ mem: 1, thresh: 2 }, /app isn't running/, 'no S-4 app'],
        [{ mem: 4, thresh: 2 }, /can't read the knobs/, 'couldn\'t read'], [{ mem: 0, thresh: 2 }, /reading its knobs switched off/, 'reading off'],
        [{ mem: 3, thresh: 1 }, /installed, but switched off\.$/, 'threshold REC switched off'],
      ]) {
        await check(fb);
        ok(want.test(fbText()), 'Settings: ' + what, fbText());
      }
      await check({ mem: 3, thresh: 0 });
      ok(/^The S-4 answers with MIDI feedback\. A knob turned on the S-4/.test(fbText()) && !/Threshold REC/.test(fbText()), 'Settings: threshold REC not installed', fbText());
      await check({ mem: 3, thresh: 2, hello: false });
      ok(fbText().startsWith('The S-4 answers with an older') && M.fb.status === 'old', 'Settings: an older MIDI feedback (materials, no hello)', fbText());
      // the S-4 gone: nothing known, nothing to check
      fakeOut.state = 'disconnected';
      M.refresh();
      ok(fbText().startsWith('Connect the S-4') && checkBtn().disabled, 'no S-4: Connect the S-4, and Check is off', fbText());
      fakeBridge = { mem: 3, thresh: 2 };
      fakeOut.state = 'connected';
      M.refresh();
      await sleep(50);
      ok(M.fb.status === 'on' && !checkBtn().disabled, 'back: it asks by itself', M.fb.status);
      // a hot-plugged S-4 whose output shows up before its input: nothing can be heard yet, then it asks
      fakeOut.state = fakeS4in.state = 'disconnected';
      M.refresh();
      fakeOut.state = 'connected';
      M.refresh();
      ok(M.fb.status === 'unknown' && fbText().startsWith('The S-4\'s input isn\'t found') && checkBtn().disabled, 'the output first: its input isn\'t found, and Check is off', fbText());
      fakeS4in.state = 'connected';
      M.refresh();
      await sleep(50);
      ok(M.fb.status === 'on' && !checkBtn().disabled && fbText().startsWith('The S-4 answers with MIDI feedback'), 'then its input: it asks', [M.fb.status, fbText()]);
      // a report changes only the status: Check stays where it is, with the focus
      const cb = checkBtn();
      cb.focus();
      cb.click();
      await sleep(250);
      ok(checkBtn() === cb && document.activeElement === cb && M.fb.status === 'on', 'a report changes only the status: Check keeps the focus',
        document.activeElement && document.activeElement.outerHTML.slice(0, 80));
      ok(overflow().length === 0, 'MIDI feedback: nothing overflows', overflow());
      for (const th of THEMES) {
        S4.theme.set(th);
        ok(audit(3).length === 0, `${th}: MIDI feedback readable`, audit(3).slice(0, 5));
      }
      S4.theme.set('system');
      key(document, 'Escape');
      ok(M.describe([0xBD, 3, 1]) === 'CC 3 = 1 · CH 14 · MIDI feedback' && M.describe([0xBD, 108, 2]).endsWith('· MIDI feedback') && M.describe([0xB0, 3, 1]) === 'CC 3 = 1 · CH 1',
        'the monitor names MIDI feedback\'s messages', M.describe([0xBD, 3, 1]));

      // the recorder: offered only once the S-4 reports it
      Object.assign(R.settings, { mode: 'thresh', target: 't0', listen: 'here', thresh: -30, hold: 2 });
      fakeBridge = null;
      M.requestState(true);
      await sleep(250);
      S4.emit('rec');
      $('.rec-tgt').click();
      ok(!menuItems().some(x => x.startsWith('On the S-4')) && tgt() === '→ T1', 'no MIDI feedback: the → menu doesn\'t offer the S-4', menuItems());
      S4.closeMenu();
      fakeBridge = { mem: 3, thresh: 2 };
      M.requestState(true);
      await sleep(250);
      $('.rec-tgt').click();
      const item = $$('.menu .menu-item').find(b => itemText(b).startsWith('On the S-4, at its inputs'));
      ok(item && !item.disabled && menuItems().some(x => x.startsWith('Here, on the main out')), 'with it: Listen for sound › On the S-4, at its inputs', menuItems());
      pick('On the S-4, at its inputs');
      ok(R.settings.listen === 's4' && tgt() === '→ T1 · S-4', 'picked: → T1 · S-4', tgt());
      ok(!$('.rec-mon .tb'), 'no MON button: the S-4 listens at its inputs');
      ok(status().startsWith('On the S-4') && /TRACK RECORD quantisation at NONE/.test(status()) && go().textContent === 'Arm', 'it says where it listens', status());
      R.settings.target = 'pc';
      S4.emit('rec');
      $('.rec-tgt').click();
      const pcItem = $$('.menu .menu-item').find(b => itemText(b).startsWith('On the S-4, at its inputs'));
      ok(pcItem && pcItem.disabled && tgt() === '→ PC', 'not for a take on the PC', tgt());
      S4.closeMenu();
      R.settings.target = 't0';
      S4.emit('rec');
      // arm: START (the S-4 records only while it plays), then T1, 30 dB, 2 s, arm
      s4playing = false; S4.state.playing = false;
      take();
      await R.toggleArm();
      let out = take();
      ok(out[0] === '9f 18 7f', 'arming starts the S-4 first', out.slice(0, 3));
      ok(out.filter(x => x.startsWith('bd')).join() === ARM_T1.join(), 'then writes T1, -30 dB and 2 s, and arms', out);
      ok(!R.on, 'without opening the audio input here');
      ok(go().textContent === 'Arming…' && $('.rec-tgt').disabled, 'Arming…, and the target is fixed', go().textContent);
      await sleep(50);
      ok(go().textContent === 'Armed' && go().classList.contains('armed') && status().startsWith('Armed on the S-4: waiting for sound above -30 dB at its inputs, then REC on T1'), 'the S-4 reports it armed', [go().textContent, status()]);
      await sleep(450);
      out = take();
      ok(out.join().includes('bd 03 00,bd 09 03') && fakeBridge.keeps >= 1, 'it is kept alive', out);
      // the S-4 hears the sound and presses REC itself
      say(0xBD, 0x6E, 1); say(0xBD, 0x6D, 1); say(0xBD, 0x6C, 4);
      ok(status().startsWith('The S-4 is recording T1') && go().textContent === 'Stop take' && go().classList.contains('recording'), 'the take shows', status());
      ok(S4.ctl.get('btn.trec.0') === true && $$('.lane')[0].querySelector('[data-target="btn.trec.0"]').classList.contains('on'), 'and T1\'s RECORD lights');
      ok(!take().includes('9f 25 7f'), 'without a REC from here');
      go().click();
      ok(take().join().includes('bd 03 00,bd 09 02'), 'Stop take stops it on the S-4');
      ok(go().textContent === 'Stopping…' && go().disabled && S4.ctl.get('btn.trec.0') === true, 'Stopping…: T1 records until the S-4 says the take ended', go().textContent);
      await sleep(50);
      ok(go().textContent === 'Arm' && S4.ctl.get('btn.trec.0') === false && !R.remote, 'the S-4 reports the end: Arm again, T1\'s RECORD off', [go().textContent, S4.ctl.get('btn.trec.0')]);
      // s4-thresh dies mid-take: MIDI feedback cleans up and says so
      await R.toggleArm();
      await sleep(50);
      say(0xBD, 0x6D, 1); say(0xBD, 0x6C, 4);
      ok(S4.ctl.get('btn.trec.0') === true, 'recording again');
      say(0xBD, 0x6E, 21); say(0xBD, 0x6C, 2);
      ok($('#toast').textContent.startsWith('Threshold REC on the S-4 stopped unexpectedly') && /put T1's input back and sent REC to end the take/.test($('#toast').textContent),
        'it died: the toast says MIDI feedback cleaned up', $('#toast').textContent);
      ok(!R.remote && S4.ctl.get('btn.trec.0') === false && go().textContent === 'Arm', 'and the run is over here');
      // it died, and MIDI feedback couldn't put T1's input back (or can't tell)
      await R.toggleArm();
      await sleep(50);
      say(0xBD, 0x6D, 1); say(0xBD, 0x6C, 4);
      say(0xBD, 0x6E, 22); say(0xBD, 0x6C, 2);
      ok($('#toast').textContent.startsWith('Threshold REC on the S-4 stopped unexpectedly, and MIDI feedback couldn\'t put T1\'s input back, though it sent REC to end the take: T1 may get no input')
        && /Save, then restart the S-4/.test($('#toast').textContent) && $('#toast').classList.contains('err'), 'the input not back: the toast says so, and what to do', $('#toast').textContent);
      ok(!R.remote && S4.ctl.get('btn.trec.0') === false, 'and that run is over here too');
      // MAIN holds no input back: the same event says only that it ended the take
      R.settings.target = 'main';
      S4.emit('rec');
      await R.toggleArm();
      await sleep(50);
      say(0xBD, 0x6D, 0); say(0xBD, 0x6C, 4);
      ok(S4.ctl.get('btn.rec') === true && status().startsWith('The S-4 is recording MAIN'), 'MAIN recording on the S-4', status());
      say(0xBD, 0x6E, 22); say(0xBD, 0x6C, 2);
      ok($('#toast').textContent === 'Threshold REC on the S-4 stopped unexpectedly. MIDI feedback sent REC to end the take: check the S-4.' && S4.ctl.get('btn.rec') === false,
        'MAIN: no input to put back', $('#toast').textContent);
      R.settings.target = 't0';
      S4.emit('rec');
      // a run gone with no word (MIDI feedback restarted: its hello reports no run)
      await R.toggleArm();
      await sleep(50);
      say(0xBD, 0x6D, 1); say(0xBD, 0x6C, 4);
      say(0xBD, 0x6A, 1); say(0xBD, 0x6B, 3); say(0xBD, 0x6C, 2);
      ok(!R.remote && S4.ctl.get('btn.trec.0') === false && $('#toast').textContent === 'Threshold REC on the S-4 isn\'t armed any more, and the S-4 didn\'t say why. Check the take on T1 on the S-4.',
        'a run gone with no word: the toast says so', $('#toast').textContent);
      // while a run is on it asks the S-4 every R.CHECK: one unanswered ask is let go (a look at the app's memory can
      // hold MIDI feedback up), the next is asked as Check does, and no answer to that is lost contact
      R.CHECK = 200;
      await R.toggleArm();
      await sleep(50);
      say(0xBD, 0x6D, 1); say(0xBD, 0x6C, 4);
      take();
      const asks = () => sent.filter(x => x.a[0] === 0xF6).length, seen = [], offSeen = S4.on('s4-feedback', () => seen.push(M.fb.status));
      fakeBridge.gone = true;
      ok(await until(() => asks() >= 1, 500), 'recording: it asks the S-4 where it is');
      await sleep(60);
      ok(R.remote && R.remote.state === 'recording' && M.fb.status === 'on' && !seen.includes('asking'), 'one unanswered ask: still recording', [R.remote && R.remote.state, M.fb.status, seen]);
      fakeBridge.gone = false;
      ok(await until(() => asks() >= 2, 500), 'it asks again');
      await sleep(60);
      ok(seen.includes('asking') && M.fb.status === 'on' && R.remote && R.remote.state === 'recording' && S4.ctl.get('btn.trec.0') === true,
        'as Check does, and the answer keeps the take going', [seen, M.fb.status]);
      fakeBridge.gone = true; // MIDI feedback removed mid-take: s4-thresh ends the take itself as its parent goes
      ok(await until(() => !R.remote, 2000), 'no answer twice: the run ends here');
      offSeen();
      ok($('#toast').textContent.startsWith('Lost contact with threshold REC on the S-4') && S4.ctl.get('btn.trec.0') === false && go().textContent !== 'Stop take',
        'lost contact, and T1\'s RECORD off', [$('#toast').textContent, go().textContent]);
      Object.assign(fakeBridge, { gone: false, run: 0 });
      R.CHECK = 60000;
      M.requestState(true);
      await sleep(250);
      ok(M.fb.status === 'on' && go().textContent === 'Arm', 'back: Arm again', [M.fb.status, go().textContent]);
      // a refusal ends the arming at once
      fakeBridge.answerArm = false;
      await R.toggleArm();
      say(0xBD, 0x6E, 13); say(0xBD, 0x6C, 2);
      ok(!R.remote && go().textContent === 'Arm' && $('#toast').textContent.startsWith('Threshold REC on the S-4 couldn\'t start: the S-4 app isn\'t running'), 'a refusal says why', $('#toast').textContent);
      // no answer to an arm: it stops, and says where to look
      take();
      await R.toggleArm();
      await sleep(400);
      ok(take().includes('bd 09 02') && $('#toast').textContent.startsWith('The S-4 didn\'t arm') && !R.remote, 'no answer: stop sent, and a toast', $('#toast').textContent);
      fakeBridge.answerArm = true;
      // armed from another window: shown, stoppable, not kept alive from here
      say(0xBD, 0x6D, 3); say(0xBD, 0x6C, 3);
      ok(R.remote && !R.remote.mine && status() === 'Armed on the S-4 from another window: REC on T3 when sound arrives' && tgt() === '→ T3 · S-4', 'another window\'s run shows', [status(), tgt()]);
      take();
      await sleep(450);
      ok(!take().includes('bd 09 03'), 'and isn\'t kept alive from here');
      go().click();
      await sleep(50);
      ok(!R.remote && tgt() === '→ T1 · S-4', 'but it can be stopped here');
      // another window armed at the same moment, and got there first: the S-4 refuses this arm (11) and reports its run
      Object.assign(fakeBridge, { run: 3, t: 2 });
      take();
      await R.toggleArm();
      await sleep(50);
      ok(R.remote && !R.remote.mine && status() === 'Armed on the S-4 from another window: REC on T2 when sound arrives' && go().textContent === 'Armed'
        && $('#toast').textContent.startsWith('Threshold REC on the S-4 is armed already'), 'armed already: the run shows as the other window\'s', [status(), $('#toast').textContent]);
      take();
      await sleep(450);
      ok(!take().includes('bd 09 03'), 'and this window doesn\'t keep it alive');
      go().click();
      await sleep(50);
      ok(!R.remote && fakeBridge.run === 0, 'stopped from here');
      // cancelled while arming: the S-4 took the arm before the stop and reports it first; that is this run, ending
      fakeBridge.stopAfter = 150; // s4-thresh takes a while to end
      take();
      await R.toggleArm();
      go().click();
      out = take().filter(x => x.startsWith('bd'));
      ok(out.join() === ARM_T1.concat('bd 03 00', 'bd 09 02').join(), 'Cancel: the stop goes after the arm', out);
      ok(go().textContent === 'Stopping…' && go().disabled && status() === 'Stopping threshold REC on the S-4…', 'Cancel: Stopping…', [go().textContent, status()]);
      await sleep(50);
      ok(R.remote && R.remote.mine && R.remote.state === 'armed' && go().textContent === 'Stopping…' && !/another window/.test(status()),
        'the arm the S-4 took first is this run, still stopping', [R.remote, status()]);
      await sleep(200);
      ok(!R.remote && go().textContent === 'Arm' && !go().disabled && !/another window/.test(status()), 'then the S-4 says it stopped: Arm again', [go().textContent, status()]);
      delete fakeBridge.stopAfter;
      // a stop lost on the way: after ARM_WAIT, Check asks the S-4, and the run shows as it reports it
      await R.toggleArm();
      await sleep(50);
      fakeBridge.dropStop = true;
      go().click();
      await sleep(450);
      ok(R.remote && R.remote.mine && !R.remote.ended && go().textContent === 'Armed' && !go().disabled && M.fb.status === 'on', 'a stop lost on the way: Check shows the run still armed', [go().textContent, M.fb.status]);
      delete fakeBridge.dropStop;
      go().click();
      await sleep(50);
      ok(!R.remote && go().textContent === 'Arm', 'and it can be stopped again', go().textContent);
      // the window that armed goes away: it stops the run at once, rather than leave it to the 90 s keepalive
      await R.toggleArm();
      await sleep(50);
      take();
      if (S4.hw.mode === 'here') dispatchEvent(new Event('pagehide')); // (Play on elsewhere would also mute its output)
      ok(take().filter(x => x.startsWith('bd')).join() === 'bd 03 00,bd 09 02', 'the page going stops its run on the S-4');
      await sleep(50);
      ok(!R.remote && go().textContent === 'Arm', 'and the S-4 reports the end', go().textContent);
      // its end, from the S-4
      await R.toggleArm();
      await sleep(50);
      say(0xBD, 0x6E, 4); say(0xBD, 0x6C, 2);
      ok(!R.remote && $('#toast').textContent === 'Threshold REC on the S-4 ended: s4tools went quiet for 90 s.', 'ended by the S-4: the toast says why', $('#toast').textContent);
      // the S-4's port goes for a moment (a quick replug, or Chrome's port list changing): the run stays this
      // window's, and is kept alive once the S-4 reports it again
      await R.toggleArm();
      await sleep(50);
      fakeOut.state = 'disconnected';
      M.refresh();
      ok(R.remote && R.remote.mine && R.remote.state === 'armed' && go().textContent === 'Armed', 'the S-4\'s port gone for a moment: the run stays', go().textContent);
      fakeOut.state = 'connected';
      M.refresh();
      await sleep(50);
      take();
      await sleep(450);
      ok(R.remote && R.remote.mine && R.remote.state === 'armed' && !R.remote.lost && !/another window/.test(status()), 'back: still this window\'s run', [R.remote, status()]);
      ok(take().join().includes('bd 03 00,bd 09 03'), 'and kept alive from here');
      // back, but the S-4 ended the run meanwhile (its USB connection was gone too long: event 5, unheard here)
      $('#toast').textContent = '';
      fakeOut.state = 'disconnected';
      M.refresh();
      fakeBridge.run = 0;
      fakeOut.state = 'connected';
      M.refresh();
      await sleep(50);
      ok(!R.remote && $('#toast').textContent.startsWith('Lost contact with threshold REC on the S-4'), 'back, with the run ended there: lost contact', $('#toast').textContent);
      // gone for longer than R.LOST
      await R.toggleArm();
      await sleep(50);
      $('#toast').textContent = '';
      fakeOut.state = 'disconnected';
      M.refresh();
      await sleep(R.LOST + 100);
      ok(!R.remote && $('#toast').textContent.startsWith('Lost contact with threshold REC on the S-4') && go().textContent !== 'Armed', 'the S-4 gone: lost contact', $('#toast').textContent);
      fakeBridge.run = 0; // the S-4 ended it too: the USB connection went (event 5)
      fakeOut.state = 'connected';
      M.refresh();
      await sleep(50);
      // MIDI feedback stops on the S-4 (restarted, updated or removed): event 8, then 108 = 0
      await R.toggleArm();
      await sleep(50);
      say(0xBD, 0x6D, 1); say(0xBD, 0x6C, 4);
      say(0xBD, 0x6E, 8); say(0xBD, 0x6C, 0);
      ok(!R.remote && S4.ctl.get('btn.trec.0') === false && $('#toast').textContent === 'Threshold REC on the S-4 ended: MIDI feedback stopped on the S-4 (restarted, updated or removed). It sent REC to end the take on T1.',
        'MIDI feedback stopping: the toast says so, and the run is over', $('#toast').textContent);
      ok(tgt() === '→ T1' && go().textContent === 'Arm', 'and threshold REC isn\'t offered until it is back', tgt());
      fakeBridge.run = 0;
      M.requestState(true);
      await sleep(250);
      // not installed: not offered
      fakeBridge = { mem: 3, thresh: 0 };
      M.requestState(true);
      await sleep(250);
      $('.rec-tgt').click();
      ok(!menuItems().some(x => x.startsWith('On the S-4')) && tgt() === '→ T1' && go().textContent === 'Arm', 'not installed: not offered, and → T1 again', [menuItems(), tgt()]);
      S4.closeMenu();
      // a 1.0.x: not offered
      fakeBridge = { mem: 3, thresh: 2, hello: false };
      M.requestState(true);
      await sleep(250);
      ok(M.fb.status === 'old' && tgt() === '→ T1', 'an older MIDI feedback: not offered', [M.fb.status, tgt()]);
      // with no hello on this connection, nothing goes to MIDI feedback: Arm is the one on this computer
      const startHere = R.start;
      R.start = async () => false; // the arm here stops before it opens the audio input
      try {
        ok(R.settings.listen === 's4', 'listening on the S-4 is still the setting');
        take();
        await R.toggleArm();
        let o = take();
        ok(!R.remote && !o.some(x => /^bd 0[39] /.test(x)), 'an older MIDI feedback: Arm sends it nothing', o);
        fakeBridge = null;
        M.requestState(true);
        await sleep(250);
        take();
        await R.toggleArm();
        o = take();
        ok(M.fb.status === 'none' && !R.remote && !o.some(x => /^bd 0[39] /.test(x)), 'a stock S-4: Arm sends it nothing', o);
      } finally {
        R.start = startHere;
      }
      // the USB stick window: the backup stick, and no installer
      S4.stick.open();
      const st = $('.modal').textContent;
      ok(/Automatic project backup/.test(st) && $$('.modal .btn').some(b => b.textContent === 'Set up a stick…'), 'the USB stick window keeps the backup stick');
      ok(!/s4diagnostics|Installer|root/i.test(st) && !$('.modal input[type=file]') && !S4.stick.readInstaller, 'and has no installer stick', st);
      key(document, 'Escape');
      if (S4.drive.supported) {
        view('build');
        $$('#subbar .btn')[0].click();
        const usb = menuItems().find(x => x.startsWith('USB stick for the S-4'));
        ok(usb && /auto-backup$/.test(usb) && !/root/.test(usb), 'Build\'s menu: USB stick for the S-4, auto-backup', usb);
        S4.closeMenu();
        view('live');
      }
    } finally {
      if (R.remote) M.stopOnS4();
      fakeBridge = null;
      Object.assign(M.fb, { status: 'unknown', version: 0, mem: null, thresh: null, target: null });
      S4.emit('s4-feedback');
      Object.assign(M, { FB_WAIT: times.FB_WAIT });
      Object.assign(R, { ARM_WAIT: times.ARM_WAIT, KEEP: times.KEEP, CHECK: times.CHECK, LOST: times.LOST });
      Object.assign(R.settings, was.rec, { listen: 'here', target: 'pc' });
      S4.store.set('rec', R.settings);
      S4.ctl.setDevice(0, 'material', was.mat);
      if (S4.state.playing) { tap($('[data-target="btn.play"]')); await sleep(100); }
      S4.emit('rec');
      await sleep(50);
      take();
    }
    ok(!R.remote && $('.rec-tgt').textContent === '→ PC', 'put back');
  });

  // Audio routing on the S-4 (Settings › Experimental), faked (fakeBridge with version 2): what the S-4 reports shows in
  // place, the table goes out only to a MIDI feedback that said hello with version 2, and the recorder and Play on say
  // so when a routing changes what they assume. Nothing of it has run on an S-4 (S4.midi.ROUTE_UNTESTED).
  await section('audio routing', async () => {
    const RT = S4.route, R = S4.rec, U = M.ROUTE_UNTESTED, times = { FB_WAIT: M.FB_WAIT, WAIT: RT.WAIT, HOLD: RT.HOLD }, wasRec = Object.assign({}, R.settings);
    M.FB_WAIT = 100;
    RT.WAIT = 300;
    const pane = () => $('.modal .set-pane[data-pane="experimental"]');
    const rstatus = () => ($('.modal .route-status') || {}).textContent || '';
    const sels = () => $$('.modal .route-sel');
    const values = () => sels().map(x => +x.value);
    const presetBtn = id => $(`.modal .route-presets [data-preset="${id}"]`);
    const applyBtn = () => $('.modal .route-apply'), revertBtn = () => $('.modal .route-revert');
    const controls = () => [...sels(), ...$$('.modal .route-presets .btn'), revertBtn(), applyBtn()];
    const changed = () => $$('.modal .route-ch.changed');
    const check = async (fb, ms = 250) => { fakeBridge = fb; $('.modal .route-check').click(); await sleep(ms); };
    // an unasked status from the S-4: 112, then 111
    const sayRoute = (state, missing = 0) => {
      if (fakeBridge) Object.assign(fakeBridge, { route: state, missing });
      inject(0xBD, 112, missing);
      inject(0xBD, 111, state);
    };
    const toast = () => $('#toast').textContent;
    const zeros = n => Array(n || 20).fill(0);
    // the hello the S-4 sends, as the separate MIDI messages it is (the fake sends it all at once)
    const helloParts = () => {
      const fb = fakeBridge;
      return [[0xBD, 106, 2], [0xBD, 107, fb.mem], [0xBD, 108, fb.thresh], ...(fb.routeTable || zeros()).flatMap((v, i) => [[0xBD, 113, i], [0xBD, 114, v]]),
        [0xBD, 112, fb.missing || 0], [0xBD, 111, fb.launcher ? 2 : fb.routeOff ? 1 : fb.route == null ? 3 : fb.route]];
    };
    // a couple of rendering frames (where a disabled element loses its focus)
    const frames = () => Promise.race([new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))), sleep(200)]);
    const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    const choose = (i, v) => { const x = sels()[i]; x.value = String(v); x.dispatchEvent(new Event('change')); };
    const TRACKS = [4, 5, 6, 7, 8, 9, 10, 11, 2, 3];
    // the protocol's example: Tracks first, with the ins factory
    const BURST = ('BD 03 0A, BD 09 04, BD 03 0B, BD 09 05, BD 03 0C, BD 09 06, BD 03 0D, BD 09 07, BD 03 0E, BD 09 08, BD 03 0F, BD 09 09, '
      + 'BD 03 10, BD 09 0A, BD 03 11, BD 09 0B, BD 03 12, BD 09 02, BD 03 13, BD 09 03, BD 03 14, BD 09 00, BD 03 15, BD 09 00, BD 03 16, BD 09 00, '
      + 'BD 03 17, BD 09 00, BD 03 18, BD 09 00, BD 03 19, BD 09 00, BD 03 1A, BD 09 00, BD 03 1B, BD 09 00, BD 03 1C, BD 09 00, BD 03 1D, BD 09 00, '
      + 'BD 03 04, BD 09 01').toLowerCase().split(', ');
    const WARN = 'The Launcher\'s own Audio Routing service is running on the S-4, so s4tools\' routing changes nothing there. Its routing can also change what s4tools records and where Play on the S-4 lands. To use s4tools\' routing, turn that service off: remove the Audio Routing app in the Launcher\'s menu (MOD + HEXAGON on it), or stop it over SSH with /etc/init.d/S29zaudio-routing stop (until the S-4 restarts). s4tools notices within a few seconds. Either way, the connections that service made stay until the S-4 restarts, so after removing the app, save and restart the S-4 (the guide says more).';
    try {
      S4.settings.open('experimental');
      const tabs = $$('.modal .set-tab');
      ok(tabs.length === 6 && tabs[3].dataset.tab === 'monitor' && tabs[4].dataset.tab === 'experimental' && tabs[4].textContent === 'Experimental' && tabs[5].dataset.tab === 'about',
        'Settings has Experimental, after the MIDI monitor and before About', tabs.map(t => t.dataset.tab));
      ok(pane() && !pane().hidden && $('.modal .set-tab.on').dataset.tab === 'experimental', 'it opens there');
      const titles = () => $$('.set-row .mo-title', pane()).map(x => x.textContent);
      ok(titles()[0] === 'Audio routing' && titles()[titles().length - 1] === 'Credit', 'Audio routing first, the credit last', titles());
      const credit = $$('.set-row', pane()).find(r => $('.mo-title', r).textContent === 'Credit');
      ok(credit && credit.textContent.includes('Ported from Audio Routing in s4launcher by desolationjones (MIT License).'), 'the credit names s4launcher and desolationjones', credit && credit.textContent);
      const cl = credit && $('a.btn', credit);
      ok(cl && cl.getAttribute('href') === 'https://github.com/desolationjones/s4launcher' && cl.textContent === 's4launcher' && cl.target === '_blank' && /noopener/.test(cl.rel),
        'and links s4launcher', cl && cl.outerHTML);
      ok($$('a', pane()).some(x => x.getAttribute('href') === 'docs/guide.html#audio-routing' && x.textContent === 'Guide' && x.target === '_blank'), 'Guide links the guide\'s Audio routing');
      ok($$('a', pane()).every(x => x.classList.contains('btn')), 'its links are buttons, not bare links');
      ok(/^### Audio routing$/m.test(await (await fetch('docs/GUIDE.md', { cache: 'no-store' })).text()), 'the guide has the Audio routing section Settings links to');

      // a stock S-4: it says what it needs, and nothing goes out
      await check(null);
      ok(rstatus().startsWith('No answer: the S-4 doesn\'t run MIDI feedback') && rstatus().includes('MIDI feedback 1.2.0'), 'a stock S-4: it needs MIDI feedback 1.2.0', rstatus());
      ok(!$('.route-sel', pane()) && !$('.route-apply', pane()) && !$('.route-presets', pane()) && $('.route-warn', pane()).hidden, 'and offers no table');
      take();
      ok(M.routeApply(zeros()) === false && RT.apply(zeros()) === false && !RT.applying && !take().some(x => x.startsWith('bd')), 'and sends the S-4 nothing');
      // MIDI feedback 1.1.0 (hello 1), and 1.0.x (no hello)
      await check({ mem: 3, thresh: 2, version: 1 });
      ok(M.fb.status === 'on' && M.fb.version === 1 && M.fb.route === null && rstatus().startsWith('The S-4 runs an older MIDI feedback') && rstatus().includes('MIDI feedback 1.2.0'),
        'an older MIDI feedback: it needs 1.2.0', rstatus());
      ok(!sels().length && !/Audio routing/.test($('.modal .fb-status').textContent), 'no table, and MIDI ports doesn\'t mention it');
      take();
      ok(M.routeApply(zeros()) === false && !take().some(x => x.startsWith('bd')), 'and nothing goes out');
      await check({ mem: 3, thresh: 2, hello: false });
      ok(M.fb.status === 'old' && rstatus().startsWith('The S-4 runs an older MIDI feedback') && !sels().length, 'MIDI feedback 1.0.x: the same', rstatus());

      // MIDI feedback 1.2.0, factory
      await check({ mem: 3, thresh: 2, version: 2 });
      ok(M.fb.version === 2 && M.fb.route === 3 && eq(M.fb.routeTable, zeros()), 'MIDI feedback 1.2.0 reports its routing: factory', M.fb);
      ok(sels().length === 20 && sels().every((x, i) => x.options.length === (i < 10 ? 22 : 20)), 'a picker per channel: 22 sources for a USB out, 20 destinations for a USB in',
        sels().map(x => x.options.length));
      const first = i => sels()[i].options[0].textContent;
      ok(first(0) === 'Factory: Main L' && first(2) === 'Factory: T1 L' && first(10) === 'Factory: T1 USB in L' && first(18) === 'Factory: Main mix L',
        'Factory names what the S-4 app connects there', [first(0), first(2), first(10), first(18)]);
      ok(sels()[0].options[1].textContent === 'Silent' && sels()[10].options[1].textContent === 'Nowhere' && sels()[0].options[21].textContent === 'Input R'
        && sels()[19].options[19].textContent === 'T4 input R', 'Silent, Nowhere, and the lists in order');
      const groups = i => $$('optgroup', sels()[i]).map(g => g.label);
      ok(eq(groups(0), ['Main out', 'Tracks, after the mixer', 'Tracks, before the mixer', 'S-4 input']) && eq(groups(19), ['A track\'s USB input', 'Straight into the main mix', 'A track\'s audio input']),
        'grouped', [groups(0), groups(19)]);
      ok($$('.route-ch .lbl', pane()).map(x => x.textContent).join() === [...zeros(10).map((_, i) => 'USB out ' + (i + 1)), ...zeros(10).map((_, i) => 'USB in ' + (i + 1))].join(),
        'USB out 1-10 and USB in 1-10');
      ok(rstatus().startsWith('Factory: every channel') && values().every(v => v === 0), 'status: Factory', rstatus());
      ok(applyBtn().disabled && !revertBtn().disabled && !presetBtn('tracks').disabled && sels().every(x => !x.disabled), 'nothing to apply yet; the rest is usable');
      ok(eq(titles(), ['Audio routing', 'Presets', 'Apply', 'In s4tools', 'Credit']), 'its rows', titles());
      const desc = $('.mo-desc', $$('.set-row', pane())[0]).textContent;
      ok(desc.startsWith('Untested:') === U, 'untested, while it is', desc);
      ok($('.modal .fb-status').textContent.endsWith(' Audio routing is there too' + (U ? ' (untested)' : '') + ': see Experimental.'), 'MIDI ports points to Experimental', $('.modal .fb-status').textContent);
      take();
      ok(!M.routeApply([...zeros(10), 20, ...zeros(9)]) && !M.routeApply([22, ...zeros(19)]) && !M.routeApply(zeros(19)) && !take().length,
        'a table with a value no list has isn\'t sent');
      ok(M.describe([0xBD, 111, 3]).endsWith('· MIDI feedback') && M.describe([0xBD, 115, 1]).endsWith('· MIDI feedback') && !M.describe([0xBD, 116, 1]).endsWith('· MIDI feedback'),
        'the monitor names the routing\'s messages');

      // Tracks first, applied
      presetBtn('tracks').click();
      ok(eq(values().slice(0, 10), TRACKS) && values().slice(10).every(v => v === 0), 'Tracks first: T1-T4 on USB out 1-8, the main out on 9-10; the ins left', values());
      ok(changed().length === 10 && changed().every(x => +$('.route-sel', x).dataset.ch < 10) && !applyBtn().disabled, 'the outs show as changed, and Apply is on');
      take();
      applyBtn().click();
      const burst = take().filter(x => x.startsWith('bd'));
      ok(eq(burst, BURST), 'Apply sends the whole table, then the apply (the protocol\'s example)', burst);
      ok(rstatus() === 'Applying…' && controls().every(x => x.disabled), 'Applying…, and the controls wait', rstatus());
      await sleep(80);
      ok(toast() === 'Audio routing applied on the S-4. It stays after a restart.' && !$('#toast').classList.contains('err'), 'the S-4 answers: applied', toast());
      ok(eq(M.fb.routeTable, [...TRACKS, ...zeros(10)]) && M.fb.route === 4 && fakeBridge.applies === 1, 'and reports the table', M.fb.routeTable);
      ok(rstatus() === 'Applied: the S-4 keeps this routing, also after a restart.' && !changed().length && applyBtn().disabled && !sels()[0].disabled, 'Applied: nothing left to apply', rstatus());

      // the states it reports
      sayRoute(4, 3);
      ok(rstatus().startsWith('Applied. 3 channels are waiting to connect on the S-4: ') && rstatus().endsWith(' The S-4 connects them as soon as it can.'), '3 channels waiting', rstatus());
      sayRoute(4, 1);
      ok(rstatus().startsWith('Applied. 1 channel is waiting to connect on the S-4: ') && rstatus().endsWith(' The S-4 connects it as soon as it can.'), '1 channel waiting', rstatus());
      sayRoute(5);
      ok(rstatus() === 'Starting on the S-4: the routing is put in place as soon as its audio system (JACK) answers.' && !sels()[0].disabled, 'starting, or waiting for JACK', rstatus());
      sayRoute(6);
      ok(rstatus().startsWith('Paused for 5 seconds') && !sels()[0].disabled, 'paused', rstatus());
      sayRoute(9);
      ok(rstatus() === 'The S-4 reports a routing state this page doesn\'t know (9). Reload the page.' && sels()[0].disabled, 'a state it doesn\'t know', rstatus());
      sayRoute(4, 0);

      // the Launcher's own Audio Routing service: nothing applies, and the warning says how to turn it off
      fakeBridge.launcher = true;
      sayRoute(2);
      const warn = $('.route-warn', pane());
      ok(!warn.hidden && warn.offsetParent && warn.textContent === WARN, 'the Launcher\'s service running: the warning says how to turn it off', warn.textContent);
      ok(warn.previousElementSibling === $$('.set-row', pane())[0], 'right under Audio routing');
      ok(rstatus().startsWith('Not applied: the Launcher') && controls().every(x => x.disabled), 'nothing can be applied from here', rstatus());
      ok(RT.apply(RT.preset('main', M.fb.routeTable)), 'an apply sent anyway');
      await sleep(80);
      ok(toast().startsWith('The S-4 didn\'t apply the routing: the Launcher\'s own Audio Routing service is running there.') && $('#toast').classList.contains('err')
        && M.fb.route === 2 && eq(M.fb.routeTable, [...TRACKS, ...zeros(10)]), 'is refused, and the table stays', toast());
      fakeBridge.launcher = false;
      sayRoute(4);
      ok(warn.hidden && rstatus().startsWith('Applied') && controls().filter(x => x !== applyBtn()).every(x => !x.disabled), 'the service gone: the warning goes, the controls are back', rstatus());

      // switched off on the S-4, or not running there
      fakeBridge.routeOff = true;
      sayRoute(1);
      ok(rstatus().includes('/persistent/s4-routing.off') && controls().every(x => x.disabled) && warn.hidden, 'switched off: it names the file, and the controls wait', rstatus());
      fakeBridge.routeOff = false;
      // not running with a table that has a rule: its helper stopped, and its connections may still be in place. An
      // apply starts it again at once, so Factory can put them back
      sayRoute(0);
      ok(rstatus() === 'Audio routing on the S-4 has stopped, but its last routing may still be in place. To put back the S-4 app\'s own connections, apply Factory, or create /persistent/s4-routing.off on the S-4. Its log there says why it stopped: /tmp/s4-midi-bridge.log'
        && RT.stalled() && controls().filter(x => x !== applyBtn()).every(x => !x.disabled) && applyBtn().disabled, 'stopped with a routing set: it says so, and Factory can still be applied', rstatus());
      ok($('.modal .fb-status').textContent.endsWith(': see Experimental.'), 'MIDI ports still points to Experimental', $('.modal .fb-status').textContent);
      presetBtn('factory').click();
      ok(!applyBtn().disabled, 'Factory chosen: Apply is there');
      revertBtn().click();
      // not running, factory everywhere: nothing to put back, so nothing to do here
      const sayBlock = (t, state) => {
        t.forEach((v, i) => { inject(0xBD, 113, i); inject(0xBD, 114, v); });
        sayRoute(state);
      };
      sayBlock(zeros(), 0);
      ok(rstatus().startsWith('Audio routing isn\'t running on the S-4') && rstatus().includes('/tmp/s4-midi-bridge.log') && !RT.stalled() && controls().every(x => x.disabled), 'not running: it points to the log', rstatus());
      sayBlock([...TRACKS, ...zeros(10)], 4);
      ok(eq(M.fb.routeTable, [...TRACKS, ...zeros(10)]) && rstatus().startsWith('Applied') && !changed().length, 'Tracks first again', M.fb.routeTable);

      // refused: not saved on the S-4; the choice stays, to apply again
      fakeBridge.applyCode = 13;
      choose(0, 2);
      ok(sels()[0].closest('.route-ch').classList.contains('changed') && !applyBtn().disabled, 'a pick shows as changed');
      applyBtn().click();
      await sleep(80);
      ok(toast() === 'The S-4 couldn\'t save the routing, so nothing changed. Its log there: /tmp/s4-midi-bridge.log' && $('#toast').classList.contains('err'), 'not saved: the toast says where to look', toast());
      ok(!RT.applying && values()[0] === 2 && changed().length === 1 && !applyBtn().disabled, 'and the choice stays', values());
      delete fakeBridge.applyCode;
      // no answer
      fakeBridge.applyAnswer = false;
      applyBtn().click();
      ok(RT.applying && rstatus() === 'Applying…', 'no answer yet');
      await sleep(RT.WAIT + 100);
      ok(toast() === 'The S-4 didn\'t answer, so the routing may not be applied. Check asks it.' && $('#toast').classList.contains('err') && RT.applying === null && !applyBtn().disabled,
        'no answer: the toast says so, and Apply is back', toast());
      fakeBridge.applyAnswer = true;
      // a second report of the same table doesn't touch the choice; Revert does
      sayRoute(4);
      ok(values()[0] === 2 && changed().length === 1, 'a report keeps a choice not applied yet');
      revertBtn().click();
      ok(eq(values(), M.fb.routeTable) && !changed().length && applyBtn().disabled, 'Revert: back to what the S-4 has', values());
      // the routing helper stopped on the S-4, unasked
      inject(0xBD, 115, 20);
      sayRoute(5);
      ok(toast() === 'Audio routing on the S-4 stopped unexpectedly. MIDI feedback starts it again in a moment. Its log there: /tmp/s4-midi-bridge.log' && $('#toast').classList.contains('err'),
        'the helper stopped: the toast says so', toast());
      sayRoute(4);

      // a report changes the pane in place: a picker keeps its focus, and Check keeps the pickers
      const s3 = sels()[3];
      s3.focus();
      sayRoute(4, 2);
      sayRoute(4, 0);
      ok(sels()[3] === s3 && document.activeElement === s3, 'a report keeps the focus on a picker', document.activeElement && document.activeElement.outerHTML.slice(0, 80));
      $('.modal .route-check').click();
      await sleep(250);
      ok(sels()[3] === s3 && M.fb.route === 4 && eq(values(), M.fb.routeTable), 'Check asks again, and the pickers stay', M.fb.route);
      // a hello's routing block follows its 106 as separate messages: in between the pane stays as it was, so a
      // focused picker keeps its focus, and a choice not applied yet (Factory everywhere) outlives it
      ok(eq(M.fb.routeTable, [...TRACKS, ...zeros(10)]), 'the S-4 keeps Tracks first', M.fb.routeTable);
      presetBtn('factory').click();
      ok(values().every(v => v === 0) && changed().length === 10, 'Factory chosen, not applied', values());
      s3.focus();
      let [h106, ...hrest] = helloParts();
      inject(...h106);
      ok(RT.settling() && !s3.disabled && rstatus().startsWith('Applied'), 'a hello\'s 106: the pane waits for its routing block', rstatus());
      await frames();
      hrest.forEach(m => inject(...m));
      ok(!RT.settling() && M.fb.route === 4 && document.activeElement === s3 && !s3.disabled && sels()[3] === s3, 'the focused picker keeps its focus through a hello',
        document.activeElement && document.activeElement.outerHTML.slice(0, 80));
      ok(values().every(v => v === 0) && changed().length === 10 && !applyBtn().disabled, 'and the choice of Factory stays', values());
      // a routing block that doesn't come within RT.HOLD: the pane says so; Factory everywhere still stays chosen, as
      // zeros only stand in for the table not reported
      RT.HOLD = 100;
      [h106, ...hrest] = helloParts();
      inject(...h106);
      await sleep(200);
      ok(rstatus() === 'The S-4 didn\'t report its routing in full. Check asks again.' && controls().every(x => x.disabled) && values().every(v => v === 0),
        'no routing block within RT.HOLD: the pane says the report isn\'t whole', rstatus());
      hrest.forEach(m => inject(...m));
      ok(values().every(v => v === 0) && changed().length === 10 && !applyBtn().disabled && rstatus().startsWith('Applied'), 'when it comes late, the choice of Factory stays', values());
      RT.HOLD = times.HOLD;
      revertBtn().click();
      ok(eq(values(), [...TRACKS, ...zeros(10)]) && !changed().length, 'Revert: Tracks first again', values());

      // Main first, then Factory everywhere
      presetBtn('main').click();
      ok(eq(values().slice(0, 10), [2, 3, 4, 5, 6, 7, 8, 9, 10, 11]) && values().slice(10).every(v => v === 0), 'Main first: the S-4\'s own layout, kept in place', values());
      choose(12, 4);
      presetBtn('factory').click();
      ok(values().every(v => v === 0) && !applyBtn().disabled, 'Factory: every channel, the ins too', values());
      applyBtn().click();
      await sleep(80);
      ok(M.fb.route === 3 && eq(M.fb.routeTable, zeros()) && rstatus().startsWith('Factory: every channel') && !changed().length, 'Factory applied: back to factory', rstatus());

      // the layout, and readable in every theme: with the warning, and with a changed row
      fakeBridge.launcher = true;
      sayRoute(2);
      ok(overflow().length === 0, 'Audio routing: nothing overflows', overflow());
      for (const th of THEMES) {
        S4.theme.set(th);
        ok(audit(3).length === 0, `${th}: Audio routing readable, with the warning`, audit(3).slice(0, 5));
      }
      fakeBridge.launcher = false;
      sayRoute(3);
      presetBtn('tracks').click();
      for (const th of THEMES) {
        S4.theme.set(th);
        ok(audit(3).length === 0, `${th}: Audio routing readable, with a choice`, audit(3).slice(0, 5));
      }
      S4.theme.set('system');
      revertBtn().click();
      key(document, 'Escape');
      ok(!$('.modal'), 'Settings closes');

      // the recorder names what USB 1/2 carry; Play on and the click on the S-4 warn when the USB inputs moved
      if (typeof MediaStreamTrackGenerator === 'function') {
        const gum = navigator.mediaDevices.getUserMedia, toastWas = S4.toast, toasts = [];
        let timer = 0;
        navigator.mediaDevices.getUserMedia = async () => {
          const gen = new MediaStreamTrackGenerator({ kind: 'audio' }), w = gen.writable.getWriter(), t0 = performance.now();
          let n = 0;
          clearInterval(timer);
          timer = setInterval(() => { // silent 10 ms blocks, as many as are due
            for (const due = Math.floor((performance.now() - t0) / 10); n < due; n++) {
              w.write(new AudioData({ format: 'f32-planar', sampleRate: 48000, numberOfFrames: 480, numberOfChannels: 2, timestamp: n * 10000, data: new Float32Array(960) })).catch(() => {});
            }
          }, 10);
          return new MediaStream([gen]);
        };
        S4.toast = (m, k) => { toasts.push(m); toastWas(m, k); };
        try {
          view('live');
          Object.assign(R.settings, { mode: 'thresh', target: 'pc', listen: 'here', inId: null, click: 'visual' });
          S4.emit('rec');
          ok(RT.apply([4, 5, ...zeros(18)]), 'T1 on USB 1/2');
          await sleep(80);
          ok(eq(RT.heard(), { l: 'T1 L', r: 'T1 R' }) && M.fb.route === 4, 'heard: T1 L / T1 R', RT.heard());
          ok($('.rec-status').textContent === 'Not listening. Click the meter to start.' && $('.rec-meter').title.startsWith('What the S-4 sends on USB 1/2: T1 L / T1 R'),
            'not listening yet; the meter says what it would hear', $('.rec-meter').title);
          ok(await R.start(), 'listening');
          ok(toast() === `Audio routing on the S-4${U ? ' (untested)' : ''} sends T1 L / T1 R on USB 1/2, which is what s4tools hears, not the main out.` && !$('#toast').classList.contains('err'),
            'listening says what it hears', toast());
          ok($('.rec-status').textContent === `Hearing T1 L / T1 R, not the main out (audio routing on the S-4${U ? ', untested' : ''})`, 'the bar says it too', $('.rec-status').textContent);
          ok($('.rec-meter').title.startsWith('What the S-4 sends on USB 1/2: T1 L / T1 R, set by audio routing on the S-4') && $('.rec-pc').title.includes('(T1 L / T1 R, set by audio routing on the S-4)'),
            'and the meter and Record to PC', [$('.rec-meter').title, $('.rec-pc').title]);
          const [r106, ...rrest] = helloParts();
          inject(...r106);
          ok($('.rec-status').textContent.startsWith('Hearing T1 L / T1 R') && $('.rec-meter').title.startsWith('What the S-4 sends on USB 1/2: T1 L / T1 R'),
            'a hello\'s 106 doesn\'t flicker the bar', $('.rec-status').textContent);
          rrest.forEach(m => inject(...m));
          ok($('.rec-status').textContent.startsWith('Hearing T1 L / T1 R') && M.fb.route === 4, 'nor its routing block', $('.rec-status').textContent);
          // another input than the S-4 (Listen to): the S-4's routing says nothing about what it hears
          R.stop();
          const enumWas = navigator.mediaDevices.enumerateDevices;
          navigator.mediaDevices.enumerateDevices = async () => [...(await enumWas.call(navigator.mediaDevices)), { kind: 'audioinput', deviceId: 'fake-line', label: 'Line In (fake)', groupId: '' }];
          R.settings.inId = 'fake-line';
          toasts.length = 0;
          try {
            ok(await R.start() && R.device === 'Line In (fake)' && !R.inS4, 'listening to another input', R.device);
            ok(!toasts.some(m => m.startsWith('Audio routing')) && $('.rec-status').textContent === 'Line In (fake)' && $('.rec-meter').title.startsWith('The S-4\'s main out')
              && !$('.rec-pc').title.includes('audio routing'), 'another input: no word of the S-4\'s routing', [toasts, $('.rec-status').textContent]);
          } finally {
            R.stop();
            navigator.mediaDevices.enumerateDevices = enumWas;
            R.settings.inId = null;
          }
          ok(await R.start() && R.inS4 && $('.rec-status').textContent.startsWith('Hearing T1 L / T1 R'), 'the S-4 again: it names the routing', $('.rec-status').textContent);
          await R.toggleRec();
          ok($('.rec-status').textContent.startsWith('Recording T1 L / T1 R here · '), 'a take names it', $('.rec-status').textContent);
          await sleep(150);
          await R.toggleRec();
          const d = downloads.pop();
          ok(d && /\.wav$/.test(d.name), 'and is saved as usual', d && d.name);
          ok(RT.apply([1, 3, ...zeros(18)]), 'silence and Main R on USB 1/2');
          await sleep(80);
          ok(eq(RT.heard(), { l: 'silence', r: 'Main R' }) && $('.rec-status').textContent.startsWith('Hearing silence / Main R'), 'a silent side is named so', RT.heard());
          ok(RT.apply([2, 0, ...zeros(18)]), 'the main out, named');
          await sleep(80);
          ok(RT.heard() === null && M.fb.route === 4, 'the main out on USB 1/2: nothing to say', RT.heard());
          ok(RT.apply(zeros()), 'Factory');
          await sleep(80);
          ok(RT.heard() === null && $('.rec-status').textContent === R.device && $('.rec-meter').title.startsWith('The S-4\'s main out'), 'Factory: back to the main out', $('.rec-status').textContent);
          R.stop();

          // Play on the S-4 and the pre-click's click on the S-4
          ok(!RT.inMoved(), 'Factory: the USB inputs where the S-4 app connects them');
          RT.apply([...zeros(10), 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]);
          await sleep(80);
          ok(M.fb.route === 4 && !RT.inMoved(), 'the same, set by hand: not moved');
          RT.apply([...zeros(10), 4, 3, 4, 5, 6, 7, 8, 9, 10, 11]);
          await sleep(80);
          ok(RT.inMoved(), 'USB in 1 to T2: moved');
          toasts.length = 0;
          if (S4.hw.mode === 'here') {
            await Promise.race([S4.hw.start('tracks').catch(() => {}), sleep(2000)]);
            ok(toasts.some(m => m.startsWith(`Audio routing on the S-4${U ? ' (untested)' : ''} has moved some of its USB inputs, so Play on the S-4 may not land where it expects.`)),
              'Play on the S-4 warns', toasts);
            if (S4.hw.mode !== 'here') await S4.hw.stop();
          }
          Object.assign(R.settings, { mode: 'count', target: 'pc', click: 's4' });
          S4.state.playing = false;
          toasts.length = 0;
          await R.toggleCount();
          await R.toggleCount();
          ok(toasts[0] === `Audio routing on the S-4${U ? ' (untested)' : ''} has moved some of its USB inputs, so the click on the S-4 may not reach its main out.`, 'and so does the click on the S-4', toasts);
          R.stop();
          RT.apply(zeros());
          await sleep(80);
          ok(!RT.inMoved() && M.fb.route === 3, 'Factory again');
        } finally {
          S4.toast = toastWas;
          R.stop();
          clearInterval(timer);
          navigator.mediaDevices.getUserMedia = gum;
        }
      } else T.notes['audio routing'] = 'no MediaStreamTrackGenerator: the recorder part skipped';
    } finally {
      if (RT.applying) clearTimeout(RT.applying.timer);
      RT.applying = null;
      fakeBridge = null;
      Object.assign(M.fb, { status: 'unknown', version: 0, mem: null, thresh: null, target: null, route: null, routeMissing: null, routeTable: null });
      S4.emit('s4-feedback');
      S4.emit('s4-route');
      Object.assign(M, { FB_WAIT: times.FB_WAIT });
      RT.WAIT = times.WAIT;
      RT.HOLD = times.HOLD;
      S4.theme.set('system');
      S4.closeMenu();
      for (let k = 0; k < 3 && $('.modal'); k++) key(document, 'Escape');
      S4.store.set('settingsTab', 'ports');
      Object.assign(R.settings, wasRec);
      S4.store.set('rec', R.settings);
      S4.emit('rec');
      await sleep(50);
      take();
    }
    ok(M.fb.route === null && M.fb.routeTable === null && !RT.applying && !RT.heard() && !$('.modal') && S4.store.get('settingsTab') === 'ports', 'put back');
  });

  // a phone's width, in a frame of the page (no MIDI in it): it opens on a short page about s4tools, the header
  // wraps, and no view makes the page wider than the screen
  await section('a narrow screen', async () => {
    const keepView = S4.app.view;
    const load = async (hash, W = 390) => {
      const f = document.createElement('iframe');
      f.setAttribute('allow', "midi 'none'");
      Object.assign(f.style, { position: 'fixed', left: '-2000px', top: '0', width: W + 'px', height: '844px', border: '0' });
      const loaded = new Promise(r => { f.onload = r; });
      f.src = 'index.html' + hash;
      document.body.append(f);
      await loaded;
      for (let k = 0; k < 40 && !(f.contentWindow.S4 && f.contentWindow.S4.app && f.contentDocument.getElementById('view-home')); k++) await sleep(50);
      f.contentWindow.addEventListener('error', onErr);
      return f;
    };
    const fits = (d, name, W = 390) => {
      const hdr = [...d.querySelectorAll('#hdr > *')].filter(e => e.offsetParent && !e.matches('.sp, .hdr-break')).map(e => [e, e.getBoundingClientRect()]);
      const out = hdr.filter(([, r]) => r.left < -1 || r.right > W + 1).map(([e]) => e.className);
      const hit = [];
      hdr.forEach(([a, p], i) => hdr.slice(i + 1).forEach(([b, q]) => { if (p.left < q.right - 1 && q.left < p.right - 1 && p.top < q.bottom - 1 && q.top < p.bottom - 1) hit.push(`${a.className} / ${b.className}`); }));
      ok(!out.length && !hit.length, `${name}: every header button on screen, none on another`, { out, hit });
      ok(d.documentElement.scrollWidth <= W + 1, `${name}: no sideways scroll`, d.documentElement.scrollWidth);
    };
    let f = await load('');
    try {
      const w = f.contentWindow, d = f.contentDocument;
      ok(w.S4.app.view === 'home' && !d.getElementById('view-home').hidden && d.getElementById('view-live').hidden, 'a narrow screen opens on the page about s4tools', w.S4.app.view);
      const home = d.getElementById('view-home');
      ok(/Chrome or Edge on a computer/.test(home.textContent) && /USB/.test(home.textContent) && /listen/.test(home.textContent), 'it says what s4tools needs, and what works here');
      ok($$('a', home).some(a => a.getAttribute('href') === 'docs/guide.html'), 'it links the guide');
      ok($$('a', home).some(a => a.getAttribute('href') === 'docs/privacy.html' && a.target === '_blank'), 'and the privacy notice, in a new tab');
      ok(w.location.hash === '' && $$('.vtab', d).length === 3, 'the views are still a tab away');
      // a phone's browser would ask to connect to MIDI devices over a page that says it needs a computer: Live asks
      await sleep(200);
      ok(w.S4.midi.status === 'init' && /MIDI starts in Live and Build/.test(d.querySelector('.gear').title), 'home asks for no MIDI', [w.S4.midi.status, d.querySelector('.gear').title]);
      fits(d, 'home');
      for (const v of ['live', 'build', 'plugins']) {
        d.querySelector(`.vtab[data-view=${v}]`).click();
        if (v === 'live') {
          for (let k = 0; k < 40 && w.S4.midi.status === 'init'; k++) await sleep(50);
          ok(w.S4.midi.status !== 'init', 'Live asks for it', w.S4.midi.status);
        }
        if (v === 'plugins') for (let k = 0; k < 100 && !d.querySelector('.pg-card'); k++) await sleep(50);
        await sleep(100);
        fits(d, v);
        if (v === 'build') ok(!$$('#subbar .tbar-sep', d).some(e => e.offsetParent), 'build: no dividers left at the end of a row');
      }
      d.querySelector('.vtab[data-view=live]').click();
      ok(!d.getElementById('connBar').hidden, 'Live without MIDI: the notice', w.S4.midi.status);
      fits(d, 'live with the notice');
      w.S4.settings.open('about');
      fits(d, 'About');
      ok(d.querySelector('.modal').getBoundingClientRect().right <= 391, 'About fits', d.querySelector('.modal').getBoundingClientRect().right);
      f.remove();
      f = await load('#plugins');
      ok(f.contentWindow.S4.app.view === 'plugins', 'a link to #plugins opens Plugins, on a narrow screen too', f.contentWindow.S4.app.view);
      ok(f.contentWindow.S4.midi.status === 'init', 'and asks for no MIDI', f.contentWindow.S4.midi.status);
      const b = [...f.contentDocument.querySelectorAll('#view-home .btn')].find(x => x.textContent === 'Plugins');
      f.contentWindow.S4.app.setView('home');
      ok(!f.contentDocument.getElementById('view-home').hidden && f.contentWindow.location.hash === '', 'the page about s4tools has no address of its own');
      b.click();
      ok(f.contentWindow.S4.app.view === 'plugins' && f.contentWindow.location.hash === '#plugins', 'its Plugins button opens Plugins');
      // 360 px, the narrowest common phone: the gear stays beside the views, the notice's dot beside its words
      f.remove();
      f = await load('#live', 360);
      for (let k = 0; k < 40 && f.contentWindow.S4.midi.status === 'init'; k++) await sleep(50);
      await sleep(100);
      const d360 = f.contentDocument, top = sel => Math.round(d360.querySelector(sel).getBoundingClientRect().top);
      ok(top('.gear') === top('.vtabs') && top('#hdr > a.btn') === top('.vtabs'), '360 px: the views, Guide and the gear on one row', [top('.vtabs'), top('#hdr > a.btn'), top('.gear')]);
      const dot = d360.querySelector('#connBar .dot').getBoundingClientRect(), txt = d360.querySelector('#connBar .cb-txt').getBoundingClientRect();
      ok(!d360.getElementById('connBar').hidden && dot.top >= txt.top && dot.bottom <= txt.bottom && dot.right <= txt.left, '360 px: the notice\'s dot beside its words, not on a row of its own', [dot.top, txt.top, txt.bottom]);
      fits(d360, '360 px', 360);
      // a computer: a link to #plugins (an ad for the plugins) asks for no MIDI either, until Live
      f.remove();
      f = await load('#plugins', 1440);
      await sleep(200);
      ok(f.contentWindow.S4.app.view === 'plugins' && f.contentWindow.S4.midi.status === 'init', 'a computer, linked to #plugins: no MIDI asked for', f.contentWindow.S4.midi.status);
      f.contentDocument.querySelector('.vtab[data-view=live]').click();
      for (let k = 0; k < 40 && f.contentWindow.S4.midi.status === 'init'; k++) await sleep(50);
      ok(f.contentWindow.S4.midi.status !== 'init', 'until Live', f.contentWindow.S4.midi.status);
    } finally {
      f.remove();
      S4.store.set('view', keepView); // the frame shares this page's storage
    }
  });

  await section('errors', async () => {
    ok(T.errors.length === 0, 'no console errors', T.errors.slice(0, 10));
  });

  console.error = ce;
  removeEventListener('error', onErr);
  removeEventListener('unhandledrejection', onErr);
  return T;
})();
