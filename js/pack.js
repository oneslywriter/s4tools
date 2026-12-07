'use strict';
// The s4tools plugin pack (plugins/ on the site; written by device/user-plugins/make_plugins.py): its manifest,
// putting plugins onto the S-4's drive (USB storage mode) with experimental mode on, and a plugin's `user` block
// for a project. On the S-4, plugins live in /data/PLUGINS/<ID>.torsoplugin; /data is the drive's top folder.
(function (S4) {
  const BASE = 'plugins/';
  const EXPERIMENTAL = '__torso_experimental_mode__';
  // the slots a plugin of each kind goes in
  const SLOTS = { material: ['material'], effect: ['granular', 'filter', 'color', 'space'], modulator: ['mod'] };
  let manifest = null, loading = null;
  const cache = new Map(); // id -> [{ name, data: Uint8Array }]

  const P = S4.pack = { BASE, EXPERIMENTAL, SLOTS, list: [] };

  // The manifest: { name, plugins: [{ id, name, kind, about, description, files, params, actions, hash }] }.
  // Each param: { label, index, min, max, default, unit?, step?, states? } (a stepped choice has states and no
  // min / max; its value is the position, 0 for the first name).
  P.load = function () {
    if (manifest) return Promise.resolve(manifest);
    if (!loading) {
      loading = fetch(BASE + 'pack.json', { cache: 'no-cache' })
        .then(r => { if (!r.ok) throw new Error(`plugins/pack.json: ${r.status}`); return r.json(); })
        .then(m => { manifest = m; P.list = m.plugins; S4.emit('pack'); return m; })
        .catch(e => { loading = null; throw e; });
    }
    return loading;
  };
  P.get = id => P.list.find(p => p.id === id) || null;
  // the pack's plugins for a slot: material, granular, filter, color, space or mod
  P.forSlot = slot => P.list.filter(p => SLOTS[p.kind].includes(slot));

  // A plugin's folder as a project names it, and back (either of the two forms the S-4 accepts).
  P.path = id => `/data/PLUGINS/${id}.torsoplugin`;
  P.idFromPath = path => {
    const m = String(path || '').match(/(?:^\/data\/PLUGINS|\/PLUGINS\/USER)\/([^/]+)\.torsoplugin\/?$/i);
    return m ? m[1] : null;
  };

  // A knob's range: [min, max] (a stepped choice: 0 to its last position).
  P.range = c => (c.states ? [0, c.states.length - 1] : [c.min != null ? c.min : 0, c.max != null ? c.max : 1]);
  P.defaultOf = c => (c.default != null ? c.default : P.range(c)[0]);

  // The slot's `user` block for a project: the plugin's folder and every knob's value in its own units. The S-4
  // starts a knob with no stored value at its minimum, not at the default the plugin declares, so every knob is
  // stored. values: { [label]: value } to override the defaults. A modulator has 8 knobs and 3 actions.
  P.userBlock = function (id, values) {
    const p = P.get(id);
    const nParams = p && p.kind === 'modulator' ? 8 : 16, nActions = p && p.kind === 'modulator' ? 3 : 8;
    const out = { plugin_path: P.path(id) };
    const params = p ? p.params : [], actions = p ? p.actions : [];
    for (let i = 0; i < nParams; i++) {
      const c = params.find(x => x.index === i);
      if (!c) continue;
      const v = values && values[c.label] != null ? values[c.label] : P.defaultOf(c);
      out[`param${i + 1}`] = { value: v, mode: '' };
    }
    for (let i = 0; i < nActions; i++) {
      const a = actions.find(x => x.index === i);
      if (a) out[`action${i + 1}`] = { value: values && values[a.label] != null ? values[a.label] : P.defaultOf(a) };
    }
    out.array_data = [];
    return out;
  };

  // A plugin's files, as on the site: [{ name, data: Uint8Array }].
  P.files = async function (id) {
    if (cache.has(id)) return cache.get(id);
    const p = P.get(id);
    if (!p) throw new Error(`${id} isn't in the pack`);
    const files = await Promise.all(p.files.map(async name => {
      const r = await fetch(`${BASE}${id}.torsoplugin/${name}`, { cache: 'no-cache' });
      if (!r.ok) throw new Error(`${id}/${name}: ${r.status}`);
      return { name, data: new Uint8Array(await r.arrayBuffer()) };
    }));
    cache.set(id, files);
    return files;
  };

  // The same hash make_plugins.py puts in pack.json: sha256 over each file's name, a 0 byte and its bytes; 16 hex.
  async function hashOf(files) {
    const enc = new TextEncoder(), parts = [];
    for (const f of files) parts.push(enc.encode(f.name), new Uint8Array([0]), f.data);
    const buf = new Uint8Array(parts.reduce((n, a) => n + a.length, 0));
    let o = 0;
    for (const a of parts) { buf.set(a, o); o += a.length; }
    const d = new Uint8Array(await crypto.subtle.digest('SHA-256', buf));
    return Array.from(d.slice(0, 8), b => b.toString(16).padStart(2, '0')).join('');
  }

  const child = async (dir, name, kind) => {
    try { return kind === 'file' ? await dir.getFileHandle(name) : await dir.getDirectoryHandle(name); } catch (e) { return null; }
  };

  // What the drive has: { experimental, plugins: { [id]: 'current' | 'changed' | 'missing' }, others: [folder
  // names of plugins not in the pack] }. root: the drive's top folder (S4.drive.root()).
  P.status = async function (root) {
    await P.load();
    const out = { experimental: !!(await child(root, EXPERIMENTAL, 'file')), plugins: {}, others: [] };
    const dir = await child(root, 'PLUGINS', 'dir');
    for (const p of P.list) {
      const d = dir && await child(dir, `${p.id}.torsoplugin`, 'dir');
      if (!d) { out.plugins[p.id] = 'missing'; continue; }
      try {
        const files = [];
        for (const name of p.files) files.push({ name, data: new Uint8Array(await (await d.getFileHandle(name)).getFile().then(f => f.arrayBuffer())) });
        out.plugins[p.id] = (await hashOf(files)) === p.hash ? 'current' : 'changed';
      } catch (e) { out.plugins[p.id] = 'changed'; }
    }
    if (dir) {
      for await (const [name, h] of dir.entries()) {
        const id = name.replace(/\.torsoplugin$/i, '');
        if (h.kind === 'directory' && id !== name && !P.get(id)) out.others.push(id);
      }
    }
    return out;
  };

  async function writeFile(dir, name, data) {
    const w = await (await dir.getFileHandle(name, { create: true })).createWritable();
    try { await w.write(data); await w.close(); } catch (e) { try { await w.abort(); } catch (e2) { /* closed */ } throw e; }
  }

  // Put plugins onto the drive: PLUGINS/<ID>.torsoplugin/ with the pack's files (replacing those files, leaving
  // anything else in the folder alone), and the empty experimental-mode file at the top unless it's there.
  // The S-4 reads them after a restart. onProgress(id, i, n). Returns { written: [ids], experimental: true if
  // the file was added }.
  P.install = async function (root, ids, onProgress) {
    await P.load();
    const dir = await root.getDirectoryHandle('PLUGINS', { create: true });
    const written = [];
    for (let i = 0; i < ids.length; i++) {
      const id = ids[i];
      if (onProgress) onProgress(id, i, ids.length);
      const files = await P.files(id);
      const d = await dir.getDirectoryHandle(`${id}.torsoplugin`, { create: true });
      for (const f of files) await writeFile(d, f.name, f.data);
      written.push(id);
    }
    let experimental = false;
    if (!(await child(root, EXPERIMENTAL, 'file'))) { await writeFile(root, EXPERIMENTAL, new Uint8Array(0)); experimental = true; }
    return { written, experimental };
  };

  // The pack (or some of it) as a zip to unpack onto the drive by hand: PLUGINS/<ID>.torsoplugin/... and the
  // experimental-mode file, so the zip's contents go to the drive's top folder as they are.
  P.zip = async function (ids) {
    await P.load();
    const files = [{ name: EXPERIMENTAL, data: new Uint8Array(0) }];
    for (const id of ids || P.list.map(p => p.id)) {
      for (const f of await P.files(id)) files.push({ name: `PLUGINS/${id}.torsoplugin/${f.name}`, data: f.data });
    }
    return S4.zip.write(files); // a Blob
  };
})(window.S4);
