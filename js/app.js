'use strict';
// App shell: the header, the three views (Live: play the S-4; Build: make projects for it; Plugins: put the plugin
// pack on it), keys, theme, startup. Over the network there is a fourth, Files: the S-4's projects and samples.
(function (S4) {
  const h = S4.h;
  const VIEWS = { live: 'Live', build: 'Build', plugins: 'Plugins' };
  if (S4.net.on) VIEWS.files = 'Files';
  // A link opens a view (#live, #build, #plugins). Without one: on a narrow screen (a phone, a small tablet) a short
  // page on what s4tools is and needs ("home"), since Live and Build need a computer; otherwise the view last used.
  const NARROW = '(max-width: 900px)';
  const linked = location.hash.slice(1);
  const saved = S4.store.get('view', 'live');
  const app = S4.app = {
    view: Object.hasOwn(VIEWS, linked) ? linked : matchMedia(NARROW).matches ? 'home'
      : saved === 'creator' ? 'build' : Object.hasOwn(VIEWS, saved) ? saved : 'live',
  };
  // MIDI is asked for at start, but not by a page that opens on home or Plugins (a link to #plugins), which don't use
  // it: Chrome would ask to connect to MIDI devices for nothing. Opening Live or Build asks. A browser without Web MIDI
  // asks nothing, so it starts at once and says so (Safari, iPhones).
  app.midiLater = !!navigator.requestMIDIAccess && app.view !== 'live' && app.view !== 'build';
  const els = {};
  const GUIDE = 'docs/guide.html';

  // Colour themes (css/themes.css): Black and White, the S-4's screen, and six more. The stored choice may be
  // "system", which follows the OS: Black or White. index.html applies it before the first paint.
  const dark = matchMedia('(prefers-color-scheme: dark)');
  const OLD = { s4black: 'black', s4white: 'white' }; // the S-4 themes' earlier names
  S4.theme = {
    LIST: [
      { id: 'system', label: 'System', hint: 'Black or white, as your computer is set' },
      { id: 'black', label: 'Black' },
      { id: 'white', label: 'White' },
      { id: 'light', label: 'Paper' },
      { id: 'dark', label: 'Night' },
      { id: 'mono', label: 'Mono' },
      { id: 'chalk', label: 'Chalk' },
      { id: 'slate', label: 'Slate' },
      { id: 'meadow', label: 'Meadow' },
    ],
    get() {
      const t = S4.store.get('theme', 'system');
      return S4.theme.LIST.some(x => x.id === (OLD[t] || t)) ? OLD[t] || t : 'system';
    },
    resolve: t => (t === 'system' ? (dark.matches ? 'black' : 'white') : t),
    apply() {
      document.documentElement.dataset.theme = S4.theme.resolve(S4.theme.get());
      S4.emit('theme');
    },
    set(t) {
      S4.store.set('theme', t);
      S4.theme.apply();
    },
  };
  dark.addEventListener('change', () => { if (S4.theme.get() === 'system') S4.theme.apply(); });

  function buildHeader() {
    const hdr = document.getElementById('hdr');
    const tab = v => h('button', { class: 'vtab', 'data-view': v, onclick: () => setView(v) }, VIEWS[v]);
    els.learn = h('button', { class: 'btn learn only-live', title: 'Teach s4tools your MIDI controller: click controls here, move knobs there (L). Or right-click any control.', onclick: () => S4.listen.toggle() }, S4.icon('learn'), 'Learn');
    els.mapCount = h('span', { class: 'count' });
    els.maps = h('button', { class: 'btn only-live', title: 'Control maps: your saved sets of learned controls', onclick: e => S4.listen.presetMenu(e.currentTarget) }, 'Control maps', els.mapCount, S4.icon('chev'));
    els.play = S4.tbutton('btn.play', '', { cls: 'icon-only', title: 'Start or stop the S-4 (Space)' });
    const upd = els.play._update;
    els.play._update = () => { upd(); els.play.innerHTML = ''; els.play.append(S4.icon(S4.ctl.get('btn.play') ? 'stop' : 'play')); };
    els.play._update();
    els.rec = S4.tbutton('btn.rec', [h('i', { class: 'dot rec' }), 'Rec'], { title: "The S-4's own recording of its main out (MAIN REC)" });
    els.tempo = h('span', { class: 'tempo', title: "The S-4's tempo, read from its MIDI clock while it plays" });
    // the dot on the gear: lit with the S-4 found and answering, a ring when something in Settings wants a look
    els.conn = h('i', { class: 'dot set-dot' });
    els.gear = h('button', { class: 'btn icon-only gear', onclick: () => S4.settings.open() }, S4.icon('gear'), els.conn);
    hdr.append(
      h('button', { class: 'brand', title: 'About s4tools: the version, help and the source', onclick: () => S4.settings.open('about') }, S4.icon('logo'), h('span', { class: 'wordmark' }, 's4tools')),
      h('nav', { class: 'vtabs' }, Object.keys(VIEWS).map(tab)),
      els.liveTop = h('div', { class: 'lv-top only-live' }), // Live's scene and master (live.js)
      h('i', { class: 'hdr-break only-live' }), // on a narrow screen, Live's controls start a row of their own here
      h('span', { class: 'sp' }),
      els.learn, els.maps,
      h('div', { class: 'transport only-live' }, els.play, els.rec, els.tempo),
      h('a', { class: 'btn', href: GUIDE, target: '_blank', rel: 'noopener', title: 'Setting up, each view, recording, building projects, and what to do when something goes wrong' }, 'Guide'),
      els.gear);
  }

  // The page a narrow screen opens on: what s4tools is, what it needs, and the way to the plugins, which work anywhere
  function buildHome() {
    return h('section', { id: 'view-home', class: 'view', hidden: true }, h('div', { class: 'home' }, h('div', { class: 'home-in' },
      h('h1', { class: 'home-title' }, 's4tools'),
      h('p', { class: 'home-text' }, 'Free tools for the Torso S-4. Live plays it from your computer and records it, Build makes projects for it from your own samples, and Plugins puts synths and effects on it.'),
      h('div', { class: 'home-cell' }, h('span', { class: 'lbl' }, 'Live and Build need'),
        h('p', null, 'Chrome or Edge on a computer, with the S-4 connected over USB.')),
      h('div', { class: 'home-cell' }, h('span', { class: 'lbl' }, 'Plugins works anywhere'),
        h('p', null, 'Look through the plugins and listen to them. The pack also downloads as a zip, to copy onto the S-4 from a computer.')),
      h('div', { class: 'home-btns' },
        h('button', { class: 'btn primary', onclick: () => setView('plugins') }, 'Plugins'),
        h('a', { class: 'btn', href: GUIDE, target: '_blank', rel: 'noopener' }, 'Guide'),
        h('a', { class: 'btn', href: 'docs/privacy.html', target: '_blank', rel: 'noopener' }, 'Privacy')),
      h('p', { class: 'home-small' }, 'A free, independent project. Torso Electronics didn\'t make it and doesn\'t support it.'))));
  }

  // A bar under the header while s4tools can't reach the S-4: no Web MIDI in this browser (Safari, Firefox without
  // its add-on, phones), MIDI blocked for the page, or no S-4 found. Live and Build show it, Build only for the first
  // two: it works without the S-4, which is in USB storage mode while a project goes onto it. Plugins works without
  // MIDI. Hidden until the tab is closed once its X is pressed; the dot on the gear says the same all along.
  const NEED = {
    unsupported: ['This browser has no Web MIDI.', ' s4tools needs Chrome or Edge on a computer, with the S-4 connected over USB. The Plugins view works anyway, and its pack downloads as a zip.'],
    denied: ['MIDI is blocked for this page.', ' Allow it in the browser\'s site settings, then press Try again. In Firefox, use Chrome or Edge on a computer instead. The Plugins view works without MIDI.'],
    missing: ['No S-4 found.', ' Connect it to this computer over USB (in USB storage mode it has no MIDI), or pick its port in Settings. The Plugins view works without it.'],
  };
  if (S4.net.on) NEED.missing = ['No connection to the S-4.', ''];
  const GRACE = 1500; // a replug or a fresh MIDI access drops the S-4's port for a moment: no bar for that
  const HIDE = 's4tools.connBar';
  let had = false, lost = 0, graceTimer = 0, gone = []; // gone: what was hidden, if the browser keeps no session storage
  const dismissed = () => { try { return JSON.parse(sessionStorage.getItem(HIDE) || '[]'); } catch (e) { return gone; } };
  function renderNeed() {
    const M = S4.midi, bar = els.need, on = M.connected();
    if (had && !on) lost = Date.now();
    had = on;
    const kind = M.status === 'unsupported' || M.status === 'denied' ? M.status : M.status === 'ready' && !on ? 'missing' : '';
    const wait = kind === 'missing' ? lost + GRACE - Date.now() : 0;
    clearTimeout(graceTimer);
    if (wait > 0) graceTimer = setTimeout(renderNeed, wait);
    bar.hidden = !kind || wait > 0 || dismissed().includes(kind) || !(app.view === 'live' || (app.view === 'build' && kind !== 'missing'));
    const more = S4.net.on ? ' ' + (S4.net.why || `Looking for it at ${S4.net.host}…`) : NEED[kind] && NEED[kind][1];
    if (bar.hidden || bar.dataset.kind === kind + more) return;
    bar.dataset.kind = kind + more;
    bar.replaceChildren(...[
      h('i', { class: 'dot' }),
      h('span', { class: 'cb-txt' }, h('b', null, NEED[kind][0]), more),
      kind === 'denied' ? S4.btn('Try again', () => M.init(), 'sm') : null,
      S4.btn('Plugins', () => setView('plugins'), 'sm'),
      h('a', { class: 'btn sm', href: GUIDE + '#1-getting-set-up', target: '_blank', rel: 'noopener', title: 'The guide: what s4tools needs, and connecting the S-4' }, 'Setup guide'),
      h('button', {
        class: 'ib', title: 'Hide this until the tab is closed',
        onclick: () => { gone = dismissed().concat(kind); try { sessionStorage.setItem(HIDE, JSON.stringify(gone)); } catch (e) { /* kept in gone */ } renderNeed(); },
      }, S4.icon('x'))].filter(Boolean));
  }

  function renderConn() {
    const M = S4.midi;
    const silent = M.connected() && M.answer === 'none', ok = M.connected() && !silent;
    els.conn.classList.toggle('ok', ok);
    els.gear.title = 'Settings: ' + (silent ? "the S-4 didn't reply to the last start / stop"
      : ok ? `talking to ${M.out.name}` : M.status === 'init' ? (app.midiLater ? 'MIDI starts in Live and Build' : 'asking for MIDI') : M.status === 'ready' ? 'no S-4 found' : M.status === 'denied' ? 'MIDI is blocked for this page' : 'no MIDI in this browser');
    renderNeed();
  }
  function renderTempo(bpm) {
    // the slot keeps its width without a clock, so nothing shifts under the cursor
    els.tempo.style.visibility = bpm == null ? 'hidden' : 'visible';
    els.tempo.textContent = bpm == null ? '' : `${bpm.toFixed(1)} bpm`;
  }
  const renderMapCount = () => { els.mapCount.textContent = S4.listen.maps.length || ''; };

  // quiet: leave the address as it is (a visit without a #view keeps its plain address until the view changes)
  function setView(v, quiet) {
    if (v !== 'home' && !Object.hasOwn(VIEWS, v)) v = 'live';
    app.view = v;
    if (v !== 'home') S4.store.set('view', v);
    // the address names the view, so it can be linked to; replaced, not pushed, so Back still leaves the page
    const hash = v === 'home' ? '' : '#' + v;
    if (!quiet && location.hash !== hash) history.replaceState(history.state, '', hash || location.pathname + location.search);
    document.body.dataset.view = v;
    document.querySelectorAll('.vtab').forEach(t => t.classList.toggle('on', t.dataset.view === v));
    document.getElementById('view-home').hidden = v !== 'home';
    document.getElementById('view-live').hidden = v !== 'live';
    document.getElementById('view-build').hidden = v !== 'build';
    document.getElementById('view-plugins').hidden = v !== 'plugins';
    document.getElementById('view-files').hidden = v !== 'files';
    document.getElementById('subbar').hidden = v !== 'build';
    if (v !== 'live' && S4.listen.active) S4.listen.toggle(false);
    S4.closeMenu();
    S4.build.show(v === 'build');
    S4.plugins.show(v === 'plugins');
    if (S4.net.on) S4.files.show(v === 'files');
    if (app.midiLater && (v === 'live' || v === 'build')) { app.midiLater = false; renderConn(); S4.midi.init(); }
    renderNeed();
  }
  app.setView = setView;
  window.addEventListener('hashchange', () => {
    const v = location.hash.slice(1);
    if (Object.hasOwn(VIEWS, v) && v !== app.view) setView(v);
  });

  document.addEventListener('keydown', e => {
    const tag = document.activeElement && document.activeElement.tagName;
    if (/INPUT|TEXTAREA|SELECT/.test(tag) || document.querySelector('.modal-back') || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === ' ' && tag !== 'BUTTON' && (app.view === 'live' || app.view === 'build')) {
      e.preventDefault();
      if (app.view === 'live') { S4.ctl.press('btn.play', true); S4.ctl.press('btn.play', false); }
      else S4.build.togglePlay();
    } else if (app.view === 'live' && (e.key === 'l' || e.key === 'L')) {
      S4.listen.toggle();
    } else if (app.view === 'live' && /^[1-4]$/.test(e.key)) {
      S4.ctl.select(+e.key - 1);
    }
  });

  window.addEventListener('DOMContentLoaded', () => {
    buildHeader();
    const upd = document.getElementById('updateBar');
    els.need = h('div', { id: 'connBar', hidden: true });
    if (upd) upd.before(els.need); else document.getElementById('hdr').after(els.need);
    document.getElementById('view-plugins').after(buildHome());
    S4.live.mount(document.getElementById('view-live'), els.liveTop);
    S4.build.mount(document.getElementById('view-build'), document.getElementById('subbar'));
    S4.plugins.mount(document.getElementById('view-plugins'));
    if (S4.net.on) S4.files.mount(document.getElementById('view-files'));
    S4.on('listen', on => els.learn.classList.toggle('on', on));
    S4.on('mappings', renderMapCount);
    S4.on('midi-ports', renderConn);
    S4.on('tempo', renderTempo);
    renderMapCount();
    renderConn();
    renderTempo(null);
    setView(app.view, !location.hash);
    if (!app.midiLater) S4.midi.init();
  });
})(window.S4);
