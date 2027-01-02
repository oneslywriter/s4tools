'use strict';
// Files: the S-4's projects and samples over the network (js/net.js, tools/s4net.py). Looks through PROJECTS and
// SAMPLES, saves what is ticked on this computer (one file as it is, anything more as a zip) and puts projects and WAV
// files on the S-4. Nothing on the S-4 is replaced or deleted: a sample that is there already stays, and a project whose
// name is taken goes on under another or not at all. The view isn't there over USB.
(function (S4) {
  const h = S4.h, N = S4.net;
  const TOPS = { PROJECTS: 'Projects', SAMPLES: 'Samples' };
  const PROJECT = /\.s4project$/i;
  const WAV = /\.wav$/i;
  const SUBS = ['discs', 'tapes', 'granular_buffers']; // every project has them; a folder picker leaves empty ones out
  const ZIP_MAX = 0xFFFFFFFF - 64e6; // what js/zip.js can write, with room for its lists
  const ZIP_READ_MAX = 1.9e9;        // what the browser can hold at once
  const PIECE = 8e6;

  const els = {};
  let path = 'PROJECTS', rows = [], free = null, sort = { by: 'name', up: true };
  const ticked = new Set();
  let loading = null, again = false, problem = '', missed = 0;
  let job = null;  // what is under way: { text, done, total, ctrl }
  let result = null; // what the last one did: { text, more: [lines], err }

  S4.files = {
    mount(el) {
      path = S4.store.get('files.samples', false) ? 'SAMPLES' : 'PROJECTS';
      el.append(h('div', { class: 'pg' }, els.in = h('div', { class: 'pg-in fl' }, top(), els.status = h('div', { class: 'fl-status', role: 'status' }), els.list = h('div', { class: 'fl-list' }))));
      el.addEventListener('dragover', e => {
        if (![...e.dataTransfer.types].includes('Files')) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = canUpload() ? 'copy' : 'none';
        els.in.classList.toggle('drop', canUpload());
      });
      el.addEventListener('dragleave', e => { if (!el.contains(e.relatedTarget)) els.in.classList.remove('drop'); });
      el.addEventListener('drop', e => {
        e.preventDefault();
        els.in.classList.remove('drop');
        if (canUpload()) upload(dropped(e.dataTransfer));
      });
      window.addEventListener('beforeunload', e => { if (job) e.preventDefault(); });
    },
    show(on) { if (on && !job) load(); },
  };

  // ---------- the page ----------
  function top() {
    els.tops = h('div', { class: 'seg' }, Object.entries(TOPS).map(([k, label]) => h('button', { 'data-top': k, onclick: () => go(k) }, label)));
    els.crumbs = h('div', { class: 'fl-crumbs' });
    els.free = h('span', { class: 'fl-free' });
    els.refresh = h('button', { class: 'btn icon-only', title: 'Look at the S-4 again', 'aria-label': 'Look at the S-4 again', onclick: () => load() }, S4.icon('reset'));
    els.upFiles = h('button', { class: 'btn', onclick: () => pick(false) }, S4.icon('up'), els.upFilesLbl = h('span'));
    els.upFolder = h('button', { class: 'btn', onclick: () => pick(true) }, S4.icon('folder'), els.upFolderLbl = h('span'));
    els.down = h('button', { class: 'btn primary', onclick: () => download(rows.filter(r => ticked.has(r.name))) }, S4.icon('export'), els.downLbl = h('span'));
    return h('section', { class: 'pg-top' },
      h('div', { class: 'pg-lead' }, h('h1', { class: 'pg-title' }, 'Files on the S-4'), els.lead = h('p', { class: 'pg-text' })),
      h('div', { class: 'pg-bar' }, els.tops, els.crumbs, els.free, els.refresh, els.upFiles, els.upFolder, els.down));
  }
  const inProjects = () => path.split('/')[0] === 'PROJECTS';
  const canUpload = () => !job && !loading && !problem && (path === 'PROJECTS' || !inProjects());

  function go(p) {
    if (job) return;
    path = p;
    rows = [];
    result = null;
    ticked.clear();
    S4.store.set('files.samples', !inProjects());
    load();
  }

  // One listing at a time: the S-4 goes through every folder for it. A newer wish waits for the one under way.
  function load() {
    again = true;
    if (!loading) loading = (async () => { while (again) { again = false; await look(); } })();
    render();
    return loading;
  }
  async function look() {
    const at = path;
    let a = null, why = '', went = '';
    try { a = await N.list(at); } catch (e) {
      if (e.name === 'NotFoundError' && at.includes('/') && at === path) {
        went = `${at.split('/').pop().replace(PROJECT, '')} isn't on the S-4 any more.`;
        path = at.split('/')[0];
        ticked.clear();
        rows = [];
        result = result ? Object.assign(result, { more: result.more.concat(went) }) : { text: went, more: [] };
        again = true;
      }
      why = e.name === 'NotFoundError' ? `The S-4 has no ${at} folder.` : sentence(e);
    }
    if (again || at !== path) return;
    loading = null;
    problem = why;
    rows = a ? a.entries.filter(e => !e.name.startsWith('.')) : [];
    missed = a ? a.missed : 0;
    free = a ? a.free : null;
    for (const n of [...ticked]) if (!rows.some(r => r.name === n)) ticked.delete(n);
    render();
  }

  const sizeOf = r => (r.kind === 'directory' ? r.bytes || 0 : r.size);
  function bytes(n) {
    if (n < 1000) return `${n} B`;
    for (const [u, k] of [['kB', 1e3], ['MB', 1e6], ['GB', 1e9]]) if (n < 999.5 * k || u === 'GB') return `${(n / k).toFixed(n < 9.95 * k ? 1 : 0)} ${u}`;
  }
  const count = (n, one, many) => `${n.toLocaleString('en')} ${n === 1 ? one : many || one + 's'}`;
  const sentence = e => { const t = String((e && e.message) || e); return t[0].toUpperCase() + t.slice(1) + (/[.!?]$/.test(t) ? '' : '.'); };
  const label = r => (r.kind === 'directory' ? r.name.replace(PROJECT, '') : r.name);
  // a file's own time; the S-4's clock starts at 1980 when it has no network
  const day = t => (t > 4e11 ? new Date(t).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }) : '');

  function sorted() {
    const names = (a, b) => label(a).localeCompare(label(b), undefined, { numeric: true, sensitivity: 'base' });
    const by = { name: names, size: (a, b) => sizeOf(a) - sizeOf(b) || names(a, b), date: (a, b) => a.mtime - b.mtime || names(a, b) }[sort.by];
    return rows.slice().sort((a, b) => (a.kind !== b.kind ? (a.kind === 'directory' ? -1 : 1) : sort.up ? by(a, b) : by(b, a)));
  }

  function render() {
    const parts = path.split('/'), proj = inProjects(), busy = !!job;
    els.tops.querySelectorAll('button').forEach(b => { b.classList.toggle('on', b.dataset.top === parts[0]); b.disabled = busy; });
    els.lead.textContent = proj ? 'Save projects on this computer, and put them back. Build opens and edits them.'
      : 'Save samples and recordings on this computer, and add WAV files. The S-4 shows them under 02_USER.';
    els.crumbs.replaceChildren(...parts.slice(1).flatMap((p, i) => {
      const to = parts.slice(0, i + 2).join('/');
      return [S4.icon('next'), h('button', { class: 'fl-crumb', disabled: busy || to === path, onclick: () => go(to) }, p.replace(PROJECT, ''))];
    }));
    els.free.textContent = free == null ? '' : `${bytes(free)} free`;
    els.refresh.disabled = busy || loading;
    const up = canUpload(), inside = proj && path !== 'PROJECTS';
    els.upFilesLbl.textContent = proj ? 'Upload a zip' : 'Upload files';
    els.upFolderLbl.textContent = proj ? 'Upload a project' : 'Upload a folder';
    els.upFiles.title = proj ? 'Projects in a zip, as Download makes them' : 'WAV files, or a zip of them, into this folder';
    els.upFolder.title = proj ? 'A NAME.s4project folder, or a folder with several in it' : 'A folder of WAV files, with its folders, into this one';
    els.upFiles.hidden = els.upFolder.hidden = inside; // a project that is there stays as it is
    els.upFiles.disabled = els.upFolder.disabled = !up;
    const on = rows.filter(r => ticked.has(r.name));
    els.downLbl.textContent = on.length ? `Download ${on.length} (${bytes(on.reduce((s, r) => s + sizeOf(r), 0))})` : 'Download';
    els.down.disabled = busy || loading || !on.length;
    renderStatus();
    renderList(busy);
  }

  function renderStatus() {
    const s = els.status;
    s.className = 'fl-status' + (!job && (problem || (result && result.err)) ? ' err' : '');
    if (job) {
      if (!s.querySelector('.fl-bar')) {
        s.replaceChildren(h('div', { class: 'fl-job' }, els.jobText = h('span', { class: 'fl-job-t' }), h('button', { class: 'btn sm', onclick: () => job && job.ctrl.abort() }, 'Stop')),
          h('div', { class: 'fl-bar' }, els.jobBar = h('i')));
      }
      els.jobText.textContent = job.text + (job.total ? ` · ${bytes(job.done)} of ${bytes(job.total)}` : '');
      els.jobBar.style.transform = `scaleX(${job.total ? Math.min(1, job.done / job.total) : 0})`;
      return;
    }
    s.replaceChildren(...[
      problem ? h('p', null, problem) : null,
      result ? h('p', null, result.text) : null,
      result && result.more.length ? h('ul', null, result.more.map(t => h('li', null, t))) : null,
      missed ? h('p', null, `${count(missed, 'item')} here ${missed === 1 ? 'has a name' : 'have names'} the S-4 can't read, so ${missed === 1 ? 'it isn\'t' : 'they aren\'t'} listed. USB storage mode shows ${missed === 1 ? 'it' : 'them'}.`) : null,
    ].filter(Boolean));
  }
  let drawn = 0; // the progress, at most once a frame
  const tick = () => { if (!drawn) drawn = requestAnimationFrame(() => { drawn = 0; renderStatus(); }); };

  function renderList(busy) {
    if (!rows.length) {
      const text = loading ? 'Reading the S-4…' : problem ? '' : path === 'PROJECTS' ? 'No projects on the S-4. Drop a project folder or a zip here to add one.'
        : inProjects() ? 'Nothing in this folder.' : 'Nothing in this folder. Drop WAV files or a folder of them here to add them.';
      els.list.replaceChildren(h('p', { class: 'pg-wait' }, text));
      return;
    }
    const all = h('input', { type: 'checkbox', class: 'pg-tick', 'aria-label': 'Tick everything here', onchange: e => { ticked.clear(); if (e.target.checked) rows.forEach(r => ticked.add(r.name)); render(); } });
    all.checked = rows.every(r => ticked.has(r.name));
    all.indeterminate = !all.checked && ticked.size > 0;
    all.disabled = busy;
    const th = (by, text) => h('button', {
      class: 'fl-th fl-' + by + (sort.by === by ? ' on' : ''), title: `Sort by ${text.toLowerCase()}`,
      onclick: () => { sort = { by, up: sort.by === by ? !sort.up : by === 'name' }; render(); },
    }, text, sort.by === by ? S4.icon(sort.up ? 'up' : 'down') : null);
    els.list.replaceChildren(
      h('div', { class: 'fl-row fl-head' }, all, th('name', 'Name'), th('size', 'Size'), th('date', 'Changed'), h('span')),
      ...sorted().map(r => {
        const dir = r.kind === 'directory';
        const box = h('input', { type: 'checkbox', class: 'pg-tick', 'aria-label': `Tick ${label(r)}`, disabled: busy, onchange: () => { if (box.checked) ticked.add(r.name); else ticked.delete(r.name); render(); } });
        box.checked = ticked.has(r.name);
        return h('div', { class: 'fl-row' + (box.checked ? ' ticked' : ''), 'data-name': r.name },
          box,
          dir ? h('button', { class: 'fl-name', disabled: busy, title: `Look in ${label(r)}`, onclick: () => go(`${path}/${r.name}`) }, S4.icon('folder'), h('span', null, label(r)))
            : h('span', { class: 'fl-name' }, S4.icon(WAV.test(r.name) ? 'wave' : 'fold'), h('span', null, label(r))),
          h('span', { class: 'fl-size', title: dir ? count(r.files || 0, 'file') : '' }, bytes(sizeOf(r))),
          h('span', { class: 'fl-date' }, day(r.mtime)),
          h('button', { class: 'ib', disabled: busy || loading, title: `Download ${label(r)}`, 'aria-label': `Download ${label(r)}`, onclick: () => download([r]) }, S4.icon('export')));
      }));
  }

  // One thing at a time. work(job) gives the result to show; stopped(job) what to say when Stop ended it.
  async function run(text, work) {
    if (job) return;
    const j = job = { text, done: 0, total: 0, ctrl: new AbortController() };
    result = null;
    render();
    let r;
    try { r = await work(j); } catch (e) {
      r = e.name === 'AbortError' ? { text: 'Stopped.' } : { text: sentence(e), err: true };
      if (e.name !== 'AbortError') console.error(e);
    }
    job = null;
    result = r && Object.assign({ more: [] }, r);
    await load();
  }

  // ---------- from the S-4 ----------
  function download(picked) {
    if (!picked.length) return;
    const from = path;
    run('Reading the S-4…', async j => {
      const signal = j.ctrl.signal, one = picked.length === 1 && picked[0].kind === 'file';
      const files = [], dirs = []; // by their paths from here
      let lost = 0;
      for (const r of picked) {
        if (r.kind === 'file') { files.push({ path: r.name, size: r.size }); continue; }
        const t = await N.tree(`${from}/${r.name}`, signal);
        files.push(...t.files.map(f => ({ path: `${r.name}/${f.path}`, size: f.size })));
        dirs.push(r.name, ...t.dirs.map(d => `${r.name}/${d}`));
        lost += t.missed;
      }
      j.total = files.reduce((s, f) => s + f.size, 0);
      if (!one && (j.total > ZIP_MAX || files.length + dirs.length > 65000)) throw new Error('That is too much for one zip. Tick less, and download it in parts.');
      // pieces become Blobs as they come: the browser keeps those on its disk when they are big
      const out = dirs.map(d => ({ name: d + '/', data: new Uint8Array(0) }));
      let before = 0;
      for (const [i, f] of files.entries()) {
        j.text = `Downloading ${files.length > 1 ? `${i + 1} of ${files.length}: ` : ''}${f.path.split('/').pop()}`;
        let parts = [], blobs = [], held = 0, got = 0, crc = 0;
        const pack = () => { blobs.push(new Blob(parts)); parts = []; held = 0; };
        await N.read(`${from}/${f.path}`, b => {
          parts.push(b);
          held += b.length;
          got += b.length;
          if (!one) crc = S4.zip.crc32(b, crc);
          if (held >= PIECE) pack();
          j.done = before + got;
          tick();
        }, signal);
        pack();
        before += got;
        out.push({ name: f.path, data: new Blob(blobs), crc });
      }
      const what = picked.length === 1 ? picked[0].name : `S-4 ${from.split('/').pop().replace(PROJECT, '').toLowerCase()} ${new Date().toLocaleDateString('sv')}`;
      const name = one ? what : what + '.zip';
      S4.download(one ? out[0].data : S4.zip.write(out), name);
      ticked.clear();
      return {
        text: `Downloaded ${name}${one ? '' : ` with ${count(files.length, 'file')}`} (${bytes(before)}).`,
        more: lost ? [`${count(lost, 'item')} left out: the S-4 can't read ${lost === 1 ? 'its name' : 'their names'}. USB storage mode shows ${lost === 1 ? 'it' : 'them'}.`] : [],
        err: !!lost,
      };
    });
  }

  // ---------- onto the S-4 ----------
  async function pick(directory) {
    const files = await S4.pickFiles(directory ? { directory: true } : { accept: inProjects() ? '.zip' : '.wav,.zip', multiple: true });
    if (files.length && canUpload()) upload(Promise.resolve(files.map(f => ({ path: f.webkitRelativePath || f.name, data: f }))));
  }

  // what was dropped, as [{ path, data }]. The entries have to be taken before the drop event ends.
  async function dropped(dt) {
    const entries = [...dt.items].map(it => (it.webkitGetAsEntry ? it.webkitGetAsEntry() : null)).filter(Boolean);
    if (!entries.length) return [...dt.files].map(f => ({ path: f.name, data: f }));
    const out = [];
    const walk = async en => {
      if (en.isFile) out.push({ path: en.fullPath.slice(1), data: await new Promise((res, rej) => en.file(res, rej)) });
      else {
        const r = en.createReader();
        for (let kids; (kids = await new Promise((res, rej) => r.readEntries(res, rej))).length;) for (const k of kids) await walk(k);
      }
    };
    for (const en of entries) await walk(en);
    return out;
  }

  // zips opened, and what computers leave in folders taken out
  async function unpack(items, signal) {
    const out = [];
    for (const [i, it] of items.entries()) {
      signal.throwIfAborted();
      if (!/\.zip$/i.test(it.path)) { out.push(Object.assign({ from: '' }, it)); continue; }
      if (it.data.size > ZIP_READ_MAX) throw new Error(`${it.path} is too big to open here. Unzip it, and upload the folder.`);
      let z;
      try { z = await S4.zip.read(it.data); } catch (e) { throw new Error(`${it.path} can't be opened: ${e.message}`); }
      for (const [name, data] of z) out.push({ path: name.replace(/\\/g, '/'), data: new Blob([data]), from: `${i}:` }); // two zips may hold the same paths
    }
    return out.filter(it => !it.path.split('/').some(p => p.startsWith('.') || p === '__MACOSX' || /^(thumbs\.db|desktop\.ini)$/i.test(p)));
  }

  // The S-4's drive takes plain letters only, and none of Windows' forbidden ones
  const plain = s => s.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').replace(/[^\x20-\x7e]|[<>:"|?*\\/]/g, '_').replace(/[. ]+$/, '') || '_';

  function upload(coming) {
    const to = path;
    run('Looking through the files…', async j => {
      const items = await unpack(await coming, j.ctrl.signal);
      j.ctrl.signal.throwIfAborted();
      return to === 'PROJECTS' ? putProjects(j, items) : putSamples(j, to, items);
    });
  }
  function room(j, files, left) {
    // each file takes whole 32 kB blocks
    j.total = files.reduce((s, f) => s + f.data.size, 0);
    const need = files.reduce((s, f) => s + Math.ceil(f.data.size / 32768) * 32768, 0);
    if (need > left) throw new Error(`That needs ${bytes(need)}, and the S-4 has ${bytes(left)} free.`);
  }
  async function put(j, p, data) {
    const before = j.done;
    await N.write(p, data, n => { j.done = before + Math.min(n, data.size); tick(); }, j.ctrl.signal);
    j.done = before + data.size;
    tick();
  }
  const some = list => list.slice(0, 5).join(', ') + (list.length > 5 ? ` and ${list.length - 5} more` : '');

  async function putProjects(j, items) {
    // a project is a NAME.s4project folder with a project.json in it, however deep
    const found = new Map();
    for (const it of items) {
      const parts = it.path.split('/');
      if (parts.length > 1 && parts[parts.length - 1] === 'project.json' && PROJECT.test(parts[parts.length - 2])) found.set(it.from + parts.slice(0, -1).join('/') + '/', []);
    }
    // a project inside another goes along with it, as the folder it is there
    for (const r of [...found.keys()]) if ([...found.keys()].some(q => q !== r && r.startsWith(q))) found.delete(r);
    if (!found.size) throw new Error('There is no NAME.s4project folder with a project.json in what you chose.');
    const empty = new Set(), loose = [];
    for (const it of items) {
      const key = it.from + it.path, root = [...found.keys()].find(r => key.startsWith(r));
      if (root) { found.get(root).push({ rel: key.slice(root.length), data: it.data }); continue; }
      const dir = it.path.split('/').slice(0, -1).find(p => PROJECT.test(p));
      if (dir) empty.add(dir.replace(PROJECT, '')); else loose.push(it.path.split('/').pop());
    }
    const a = await N.list('PROJECTS');
    j.ctrl.signal.throwIfAborted();
    const taken = new Set(a.entries.map(e => e.name.toLowerCase()));
    const key = n => `${n}.s4project`.toLowerCase();
    const bad = [];
    let list = [];
    for (const [root, files] of found) {
      const was = root.split('/').slice(-2)[0].replace(/^\d+:/, '').replace(PROJECT, ''), name = plain(was);
      try {
        if (!JSON.parse(await files.find(f => f.rel === 'project.json').data.text()).data.scenes) throw new Error();
        list.push({ name, was, files });
      } catch (e) { bad.push(was); }
    }
    const own = new Set();
    const clash = p => taken.has(key(p.name)) || own.size === own.add(key(p.name)).size;
    const clashes = list.filter(clash);
    if (clashes.length) {
      const how = await askClash(clashes.map(p => p.name), clashes.every(p => taken.has(key(p.name))), j.ctrl.signal);
      if (!how) return { text: 'Nothing was uploaded.' };
      if (how === 'skip') list = list.filter(p => !clashes.includes(p));
      else {
        for (const p of list) taken.add(key(p.name));
        for (const p of clashes) { p.name = nextName(p.name, n => taken.has(key(n))); taken.add(key(p.name)); }
      }
    }
    room(j, list.flatMap(p => p.files), a.free);
    const done = [], more = [];
    let err = '';
    for (const p of list) {
      const root = `PROJECTS/${p.name}.s4project`;
      let made = false;
      try {
        j.ctrl.signal.throwIfAborted();
        made = await N.mkdir(root).catch(e => { if (e.name === 'NetworkError') more.push(`An empty ${p.name} may be left on the S-4.`); throw e; });
        if (!made) throw new Error('the S-4 has just got a project with that name');
        const dirs = new Set(SUBS);
        for (const f of p.files) { const q = f.rel.split('/').slice(0, -1); q.forEach((_, i) => dirs.add(q.slice(0, i + 1).join('/'))); }
        for (const d of dirs) await N.mkdir(`${root}/${d}`);
        // project.json last: until then the S-4 has no project to open
        const files = p.files.slice().sort((x, y) => (x.rel === 'project.json') - (y.rel === 'project.json'));
        for (const [i, f] of files.entries()) {
          j.text = `Uploading ${p.name}${list.length > 1 ? ` (${done.length + 1} of ${list.length})` : ''}, file ${i + 1} of ${files.length}`;
          await put(j, `${root}/${f.rel}`, f.data);
        }
        done.push(p.name);
        if (p.was !== p.name) more.push(`${p.was} is there as ${p.name}.`);
      } catch (e) {
        err = e.name === 'AbortError' ? 'Stopped.' : `${p.name}: ${sentence(e)}`;
        if (made) await N.remove(root).catch(() => { err += ` Part of ${p.name} may be left on the S-4.`; });
        break;
      }
    }
    const n = done.length, not = list.slice(n).map(p => p.name);
    if (not.length) more.push(`Not uploaded: ${some(not)}.`);
    if (bad.length) more.push(`Not uploaded, because the project.json isn't an S-4 project's: ${some(bad)}.`);
    if (empty.size) more.push(`Not uploaded, because there is no project.json in the folder: ${some([...empty])}.`);
    if (loose.length) more.push(`Not part of a project, so left out: ${some(loose)}.`);
    return { text: [err, n ? `Uploaded ${n === 1 ? done[0] : count(n, 'project')}.` : 'Nothing was uploaded.'].filter(Boolean).join(' '), more, err: !!err || !!bad.length || !!empty.size };
  }

  const nextName = (name, used) => {
    const base = name.replace(/\s*\d+$/, '') || name;
    for (let k = 2; ; k++) {
      const n = `${base.slice(0, Math.max(1, 11 - String(k).length)).trim()} ${k}`; // the S-4's names have 12 letters
      if (!used(n)) return n;
    }
  };

  // there: the S-4 has them all (or else two in the upload have one name)
  function askClash(names, there, signal) {
    return new Promise(resolve => {
      if (signal.aborted) return resolve(null);
      let how = null;
      const one = names.length === 1, pickHow = v => () => { how = v; m.close(); };
      const m = S4.modal(one ? 'This name is taken' : 'These names are taken', h('div', { class: 'report' },
        h('p', null, there ? `The S-4 already has ${one ? 'a project called ' : ''}${some(names)}. ${one ? 'It stays' : 'They stay'} as ${one ? 'it is' : 'they are'}.`
          : `On the S-4, or more than once in what you chose: ${some(names)}. What is on the S-4 stays as it is.`),
        h('div', { class: 'pg-nt-btns' },
          h('button', { class: 'btn primary', onclick: pickHow('skip') }, one ? 'Leave it out' : 'Leave them out'),
          h('button', { class: 'btn', onclick: pickHow('copy') }, one ? 'Add it with a new name' : 'Add them with new names'))),
      { onClose: () => { signal.removeEventListener('abort', m.close); resolve(how); } });
      signal.addEventListener('abort', m.close);
    });
  }

  async function putSamples(j, to, items) {
    const wavs = items.filter(it => WAV.test(it.path)), others = items.filter(it => !WAV.test(it.path));
    if (!wavs.length) throw new Error('There are no WAV files in what you chose. The S-4 plays WAV files.');
    const [t, a] = await Promise.all([N.tree(to, j.ctrl.signal), N.list(to)]);
    j.ctrl.signal.throwIfAborted();
    const taken = new Set(t.files.map(f => f.path.toLowerCase())), ours = new Set(), dirs = new Set(t.dirs.map(d => d.toLowerCase()));
    const list = [], there = [], renamed = [];
    for (const it of wavs) {
      let rel = it.path.split('/').map(plain).join('/');
      if (taken.has(rel.toLowerCase())) { there.push(it.path.split('/').pop()); continue; }
      // two in this upload with one name on the S-4 (drums from two zips, or names it can't write)
      for (let k = 2, all = rel; ours.has(rel.toLowerCase()) || taken.has(rel.toLowerCase()); k++) rel = all.replace(WAV, ` ${k}$&`);
      ours.add(rel.toLowerCase());
      if (rel !== it.path) renamed.push(`${it.path.split('/').pop()} as ${rel.split('/').pop()}`);
      list.push({ rel, data: it.data });
    }
    room(j, list, a.free);
    let n = 0, err = '';
    try {
      for (const f of list) {
        j.ctrl.signal.throwIfAborted();
        const q = f.rel.split('/').slice(0, -1);
        for (let i = 1; i <= q.length; i++) {
          const d = q.slice(0, i).join('/');
          if (!dirs.has(d.toLowerCase())) { await N.mkdir(`${to}/${d}`); dirs.add(d.toLowerCase()); }
        }
        j.text = `Uploading ${list.length > 1 ? `${n + 1} of ${list.length}: ` : ''}${f.rel.split('/').pop()}`;
        try { await put(j, `${to}/${f.rel}`, f.data); n++; } catch (e) {
          if (e.name !== 'InvalidModificationError') throw e;
          there.push(f.rel.split('/').pop()); // it came meanwhile, say from the S-4's own recorder
        }
      }
    } catch (e) { err = e.name === 'AbortError' ? 'Stopped.' : sentence(e); }
    const more = [];
    if (there.length) more.push(`Already on the S-4, and left as ${there.length === 1 ? 'it was' : 'they were'}: ${some(there)}.`);
    if (renamed.length) more.push(`With new names, because the S-4 takes plain letters only and each name once: ${some(renamed)}.`);
    if (others.length) more.push(`Not WAV files, so left out: ${some(others.map(it => it.path.split('/').pop()))}.`);
    return { text: [err, n ? `Uploaded ${count(n, 'sample')}${err ? ` of ${list.length}` : ''}.` : 'Nothing was uploaded.'].filter(Boolean).join(' '), more, err: !!err };
  }
})(window.S4);
