'use strict';
// The s4tools plugin pack (plugins/ on the site; written by device/user-plugins/make_plugins.py): its manifest,
// putting plugins onto the S-4's drive (USB storage mode) with experimental mode on, the notice before that, and a
// plugin's `user` block for a project. On the S-4, plugins live in /data/PLUGINS/<ID>.torsoplugin; /data is the
// drive's top folder.
(function (S4) {
  const BASE = 'plugins/';
  const EXPERIMENTAL = '__torso_experimental_mode__';
  const FORMAT = 'v14'; // the project format S-4 OS 2.2.0 saves, where the plugins were made and tested
  const SITE = 'https://slywriter.net/s4tools/', REPO = 'https://github.com/oneslywriter/s4tools';
  // the slots a plugin of each kind goes in
  const SLOTS = { material: ['material'], effect: ['granular', 'filter', 'color', 'space'], modulator: ['mod'] };
  let manifest = null, loading = null;
  const cache = new Map(); // id -> [{ name, data: Uint8Array }]

  // Your own reverb (js/ownir.js) makes plugins outside the pack: their metadata.json names this creator, and they run
  // the compiled part of the base plugin, a copy in their folder that Install keeps up to date with the pack's.
  const OWN = { creator: 's4tools (your own reverb)', base: 'S4T_IRHALL' };
  const P = S4.pack = { BASE, EXPERIMENTAL, FORMAT, SLOTS, OWN, list: [] };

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
  // stored. values: { [label]: value } to override the defaults. A modulator has 8 knobs and 3 actions. p: the plugin,
  // if it isn't the pack's (a reverb of your own: S4.ownir.plugin).
  P.userBlock = function (id, values, p = P.get(id)) {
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
    try { return kind === 'file' ? await dir.getFileHandle(name) : await dir.getDirectoryHandle(name); } catch (e) { S4.net.onlyMissing(e); return null; }
  };

  // The reverbs of your own in a PLUGINS folder: [{ id, dir, settings (its settings.txt), current (its compiled part
  // is the pack's) }].
  async function ownIn(plugins) {
    const out = [];
    if (!plugins) return out;
    let ext = null;
    for await (const [name, d] of plugins.entries()) {
      const id = name.replace(/\.torsoplugin$/i, '');
      if (d.kind !== 'directory' || id === name || P.get(id)) continue;
      const text = n => d.getFileHandle(n).then(f => f.getFile()).then(f => f.text()).catch(() => '');
      let meta = null;
      try { meta = JSON.parse(await text('metadata.json')); } catch (e) { continue; }
      if (!meta || meta.creator !== OWN.creator) continue;
      if (!ext) ext = (await P.files(OWN.base)).find(f => /\.pd_linux$/i.test(f.name));
      const have = await child(d, ext.name, 'file');
      const bytes = have ? await have.getFile().then(f => f.arrayBuffer()).then(b => new Uint8Array(b)).catch(() => null) : null;
      // missing: no compiled part at all; current: the pack's
      out.push({ id, dir: d, ext, settings: await text('settings.txt'), missing: !have,
        current: !!bytes && bytes.length === ext.data.length && bytes.every((b, i) => b === ext.data[i]) });
    }
    return out;
  }

  // What the drive has: { experimental, plugins: { [id]: 'current' | 'changed' | 'missing' }, own: [reverbs of your
  // own: { id, settings, current }], others: [folder names of other plugins not in the pack] }. root: the drive's top
  // folder (S4.drive.root()).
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
    out.own = (await ownIn(dir)).map(o => ({ id: o.id, settings: o.settings, current: o.current, missing: o.missing }));
    if (dir) {
      for await (const [name, h] of dir.entries()) {
        const id = name.replace(/\.torsoplugin$/i, '');
        if (h.kind === 'directory' && id !== name && !P.get(id) && !out.own.some(o => o.id === id)) out.others.push(id);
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
  // The S-4 reads them after a restart. onProgress(id, i, n). Reverbs of your own on the drive get the pack's compiled
  // part, if theirs is another (only that file). Returns { written: [ids], refreshed: [ids of your own reverbs
  // updated], failed: [ids of those that couldn't be], experimental: true if the file was added }.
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
    const refreshed = [], failed = [];
    for (const o of await ownIn(dir)) {
      if (o.current) continue;
      try { await writeFile(o.dir, o.ext.name, o.ext.data); refreshed.push(o.id); } catch (e) { console.warn(o.id, e); failed.push(o.id); }
    }
    return { written, refreshed, failed, experimental };
  };

  // One plugin folder that isn't the pack's (S4.ownir: your own reverb) onto the drive: PLUGINS/<id>.torsoplugin/
  // with these files (replacing them, leaving anything else in the folder alone), and the experimental-mode file
  // unless it's there. files: [{ name, data }]. Returns { experimental: true if the file was added }.
  P.writeFolder = async function (root, id, files) {
    const dir = await (await root.getDirectoryHandle('PLUGINS', { create: true }))
      .getDirectoryHandle(`${id}.torsoplugin`, { create: true });
    for (const f of files) await writeFile(dir, f.name, f.data);
    let experimental = false;
    if (!(await child(root, EXPERIMENTAL, 'file'))) { await writeFile(root, EXPERIMENTAL, new Uint8Array(0)); experimental = true; }
    return { experimental };
  };

  // The project format of the S-4's projects, as a hint of its OS, which MIDI can't tell: the newest "version" in
  // the 4 latest PROJECTS/<NAME>.s4project/project.json ("v14"), or null when none can be read in 2 s.
  P.format = function (root) {
    const read = (async () => {
      const dir = await root.getDirectoryHandle('PROJECTS'), dirs = [];
      for await (const [name, d] of dir.entries()) {
        if (d.kind === 'directory' && /\.s4project$/i.test(name)) dirs.push(d);
        if (dirs.length >= 200) break;
      }
      // every project's date first (only a stat): a FAT drive lists them about in the order they were made
      const found = (await Promise.all(dirs.map(d => d.getFileHandle('project.json').then(f => f.getFile()).catch(() => null))))
        .filter(Boolean);
      let top = 0; // "version" comes first in the file
      for (const f of found.sort((a, b) => b.lastModified - a.lastModified).slice(0, 4)) {
        const m = /"version"\s*:\s*"v(\d+)"/.exec(await f.slice(0, 200).text());
        if (m) top = Math.max(top, +m[1]);
      }
      return top ? 'v' + top : null;
    })();
    return Promise.race([read, new Promise(r => setTimeout(r, 2000, null))]).catch(() => null);
  };

  // Before s4tools first writes plugins and experimental mode to an S-4 (Install in Plugins, Export to the S-4 in
  // Build): what that means, to go ahead or not. Asked once in a browser, and again for a drive whose projects show
  // a format other than 2.2.0's that wasn't accepted before. root: the drive's top folder; action: 'Install' or
  // 'Export'; own: the folder name of a reverb made in Your own reverb (js/ownir.js), which it writes as well.
  // Resolves true to go ahead.
  const AGREED = 'plugins.notice'; // '' once accepted, or the other format it was accepted with
  P.notice = async function (root, action, own) {
    const seen = S4.store.get(AGREED, null);
    const fmt = await P.format(root), other = fmt && fmt !== FORMAT ? fmt : '';
    if (seen !== null && (!other || other === seen)) return true;
    const h = S4.h, code = t => h('code', null, t);
    const row = (label, ...text) => h('div', { class: 'pg-nt-row' }, h('span', { class: 'lbl' }, label), h('p', null, ...text));
    return new Promise(resolve => {
      let ok = false;
      const m = S4.modal('Before writing to the S-4', h('div', { class: 'report pg-notice' },
        row('Unofficial', 's4tools is free and unofficial. It is not affiliated with or endorsed by Torso Electronics.'),
        row('Experimental mode', 'The plugins run in the S-4\'s hidden experimental mode, so s4tools turns it on: one empty file, ',
          code(EXPERIMENTAL), ', at the top of the drive. Torso doesn\'t document or support that mode.'),
        row('Tested on', 'S-4 OS 2.2.0, where the plugins were made.', other ? h('span', { class: 'pg-nt-warn' },
          ` This S-4's projects are in format ${other}, and 2.2.0 saves ${FORMAT}: it may run another OS, where the plugins are untested.`) : null),
        row('What it writes', action === 'Export' ? ['The project in ', code('PROJECTS'), ', its plugins in '] : 'Only the plugins in ',
          code('PLUGINS'), ' (', code('S4T_*'), ' folders', own ? [', and ', code(own + '.torsoplugin'), ', your own reverb'] : '',
          ') and that file; in a reverb of your own already on the drive, only its compiled part, the pack\'s. Nothing else.'),
        row('To undo it', 'Delete that file and the ', code('S4T_*'), ' folders', own ? [' and ', code(own + '.torsoplugin')] : '', ' in ', code('PLUGINS'), ', then restart the S-4.'),
        row('No warranty', 'MIT licence: s4tools comes as it is, with no warranty of any kind.'),
        h('div', { class: 'pg-nt-btns' },
          h('a', { class: 'btn sm', href: 'LICENSE', target: '_blank', rel: 'noopener' }, 'Licence'),
          h('span', { class: 'sp' }),
          h('button', { class: 'btn', onclick: () => m.close() }, 'Cancel'),
          h('button', { class: 'btn primary', onclick: () => { ok = true; S4.store.set(AGREED, other); m.close(); } }, action))),
      { onClose: () => resolve(ok) });
    });
  };

  // README.txt for the zip: what the pack is, putting it on by hand, and taking it off again
  function readme(ids) {
    return [
      's4tools plugin pack for the Torso S-4',
      '',
      ids.length === 1
        ? '1 plugin for the S-4 (a Pure Data patch), which it runs as a USER device in its hidden experimental mode.'
        : `${ids.length} plugins for the S-4 (Pure Data patches), which it runs as USER devices in its hidden experimental mode.`,
      `Made and tested on S-4 OS 2.2.0; another OS may change or break ${ids.length === 1 ? 'it' : 'them'}.`,
      '',
      's4tools is free and unofficial. It is not affiliated with or endorsed by Torso Electronics, and Torso',
      'doesn\'t document or support experimental mode. MIT licence, with no warranty: see LICENSE.txt.',
      '',
      'Installing by hand',
      '1. Put the S-4 in USB storage mode and connect it to the computer.',
      `2. Copy the PLUGINS folder and the empty file ${EXPERIMENTAL} from this zip to the top`,
      '   of the S-4\'s drive, next to PROJECTS and SAMPLES. If the drive has a PLUGINS folder already, copy',
      `   only the S4T_* folders into it, and still put ${EXPERIMENTAL} at the top.`,
      '3. Eject the drive, leave USB storage mode, and switch the S-4 off and on.',
      '',
      'Turning it off',
      `In USB storage mode, delete ${EXPERIMENTAL} from the top of the drive and the S4T_* folders`,
      'from PLUGINS, then restart the S-4. Projects that use the plugins then play those slots dry.',
      '',
      `s4tools: ${SITE}`,
      `Source and problems: ${REPO}`,
      '',
    ].join('\r\n');
  }
  let licence = null;
  async function licenceText() {
    if (licence) return licence;
    const r = await fetch('LICENSE', { cache: 'no-cache' });
    if (!r.ok) throw new Error(`LICENSE: ${r.status}`);
    return (licence = new Uint8Array(await r.arrayBuffer()));
  }

  // The pack (or some of it) as a zip to unpack by hand: README.txt and LICENSE.txt, then the experimental-mode file
  // and PLUGINS/<ID>.torsoplugin/..., laid out as they go at the top of the drive.
  P.zip = async function (ids) {
    await P.load();
    ids = ids || P.list.map(p => p.id);
    const files = [{ name: 'README.txt', data: readme(ids) }, { name: 'LICENSE.txt', data: await licenceText() },
      { name: EXPERIMENTAL, data: new Uint8Array(0) }];
    for (const id of ids) {
      for (const f of await P.files(id)) files.push({ name: `PLUGINS/${id}.torsoplugin/${f.name}`, data: f.data });
    }
    return S4.zip.write(files); // a Blob
  };
})(window.S4);
