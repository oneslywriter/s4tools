'use strict';
// The S-4 over the network, when tools/s4net.py serves this page (it adds the s4tools-net tag to index.html): a MIDI
// port like Web MIDI's (js/midi.js lists it first) and the S-4's drive as folder handles like the File System Access
// API's (js/s4drive.js). Without the tag nothing here runs, and s4tools works over USB as always.
(function (S4) {
  const tag = document.querySelector('meta[name="s4tools-net"]');
  const N = S4.net = {
    on: !!tag,
    host: tag ? tag.content : '',
    why: '', // why there is no MIDI connection
    ports: { inputs: [], outputs: [] },
  };
  // for a lookup that failed: passes on everything but "it isn't there". Over the network a lost connection is an
  // everyday error, and must never read as "nothing there, go ahead and write".
  N.onlyMissing = e => { if (N.on && !(e && (e.name === 'NotFoundError' || e.name === 'TypeMismatchError'))) throw e; };
  if (!N.on) return;

  // ---------- MIDI ----------
  const name = 'S-4 (network)';
  const port = (type, more) => Object.assign({ id: 's4net-' + type, name, type, state: 'disconnected', close: async () => {} }, more);
  let ws = null;
  const input = port('input', { onmidimessage: null });
  const output = port('output', {
    // ts: a performance.now() time, as in Web MIDI. s4net.py waits for it, since a page in the background can't.
    send(bytes, ts) {
      if (!ws || ws.readyState !== 1) return;
      const b = new Uint8Array(4 + bytes.length);
      new DataView(b.buffer).setFloat32(0, ts ? Math.max(0, ts - performance.now()) : 0, true);
      b.set(bytes, 4);
      ws.send(b);
    },
  });
  N.ports.inputs.push(input);
  N.ports.outputs.push(output);

  function state(up, why) {
    const s = up ? 'connected' : 'disconnected';
    const changed = s !== input.state || why !== N.why;
    input.state = output.state = s;
    N.why = why;
    if (changed && S4.midi) S4.midi.refresh();
  }
  function connect() {
    ws = new WebSocket(`ws://${location.host}/net/midi`);
    ws.binaryType = 'arraybuffer';
    ws.onmessage = e => {
      if (typeof e.data === 'string') {
        const m = JSON.parse(e.data);
        state(m.state === 'connected', m.text || '');
      } else if (input.onmidimessage) input.onmidimessage({ data: new Uint8Array(e.data), timeStamp: performance.now() });
    };
    ws.onclose = () => {
      state(false, 's4net.py has stopped on this computer. Start it again.');
      setTimeout(connect, 2000);
    };
  }
  // once every script is there: the first answer needs S4.midi
  window.addEventListener('DOMContentLoaded', connect);

  // ---------- the drive ----------
  const fail = (kind, text) => (kind === 'TypeError' ? new TypeError(text) : new DOMException(text, kind));
  const GONE = 's4net.py isn\'t running on this computer';
  async function ask(req, body, signal) {
    let r;
    try {
      r = await fetch('/net/files', { method: 'POST', headers: { 'X-S4tools': encodeURIComponent(JSON.stringify(req)) }, body, signal });
    } catch (e) { throw e.name === 'AbortError' ? e : fail('NetworkError', GONE); }
    if (r.ok && !/json/.test(r.headers.get('Content-Type'))) return r; // what a read asked for
    const a = await r.json().catch(e => { if (e.name === 'AbortError') throw e; return {}; });
    if (r.ok && a.ok) return a;
    throw fail(a.error || 'NetworkError', a.text || `s4net.py answered ${r.status}`);
  }
  const join = (dir, leaf) => (dir ? dir + '/' + leaf : leaf);

  // the parts of a File that s4tools uses; nothing is fetched until it is read
  function remoteFile(path, st) {
    const part = (start, end) => {
      const get = () => ask({ op: 'read', path, start, end });
      return { size: end - start, arrayBuffer: async () => (await get()).arrayBuffer(), text: async () => (await get()).text() };
    };
    return Object.assign(part(0, st.size), {
      name: st.name, lastModified: st.mtime,
      slice: (a = 0, b = st.size) => part(Math.min(a, st.size), Math.min(b, st.size)),
    });
  }
  const granted = async () => 'granted';
  function fileHandle(path, leaf) {
    return {
      kind: 'file', name: leaf, queryPermission: granted, requestPermission: granted,
      getFile: async () => remoteFile(path, await ask({ op: 'stat', path })),
      // like Chrome's: nothing changes on the drive until close()
      createWritable: async () => {
        let parts = [];
        return {
          write: async d => { parts.push(d); },
          abort: async () => { parts = []; },
          close: async () => { await ask({ op: 'write', path }, new Blob(parts)); },
        };
      },
    };
  }
  function dirHandle(path, leaf) {
    const get = async (kind, n, opts) => {
      const p = join(path, n);
      let st = null;
      try { st = await ask({ op: 'stat', path: p }); } catch (e) { if (e.name !== 'NotFoundError' || !(opts && opts.create)) throw e; }
      if (st && st.kind !== kind) throw fail('TypeMismatchError', `${n} is a ${st.kind}`);
      if (!st && kind === 'directory') await ask({ op: 'mkdir', path: p });
      return kind === 'file' ? fileHandle(p, n) : dirHandle(p, n);
    };
    async function* entries() {
      for (const e of (await ask({ op: 'list', path })).entries) {
        yield [e.name, e.kind === 'file' ? fileHandle(join(path, e.name), e.name) : dirHandle(join(path, e.name), e.name)];
      }
    }
    return {
      kind: 'directory', name: leaf, entries, queryPermission: granted, requestPermission: granted,
      async* keys() { for await (const [n] of entries()) yield n; },
      getDirectoryHandle: (n, opts) => get('directory', n, opts),
      getFileHandle: (n, opts) => get('file', n, opts),
      removeEntry: async n => { await ask({ op: 'remove', path: join(path, n) }); },
    };
  }
  // ---------- for js/files.js: whole folders, and big files with their progress ----------
  N.list = path => ask({ op: 'list', path, deep: true }); // { entries, missed, free }; a folder has files, bytes, missed
  N.tree = (path, signal) => ask({ op: 'tree', path }, undefined, signal); // { files: [{ path, size }], dirs, missed }
  N.mkdir = path => ask({ op: 'mkdir', path }).then(a => a.made); // false: it was there
  N.remove = path => ask({ op: 'remove', path }); // only a folder made since s4net.py started
  // take(bytes) gets the file as it comes
  N.read = async (path, take, signal) => {
    const r = await ask({ op: 'read', path }, undefined, signal), rd = r.body.getReader();
    try {
      for (let c = await rd.read(); !c.done; c = await rd.read()) take(c.value);
    } catch (e) { throw e.name === 'AbortError' ? e : fail('NetworkError', `the connection to the S-4 ended in the middle of ${path.split('/').pop()}`); }
  };
  // A file that wasn't there: one that is stays as it is (InvalidModificationError). sent(bytes) as they leave; fetch
  // can't tell, XMLHttpRequest can.
  N.write = (path, blob, sent, signal) => new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    let all = false; // it has the whole file: too late to stop, and the answer says whether the S-4 has it
    const stop = () => { if (!all) x.abort(); };
    const end = (f, v) => { signal.removeEventListener('abort', stop); f(v); };
    x.open('POST', '/net/files');
    x.setRequestHeader('X-S4tools', encodeURIComponent(JSON.stringify({ op: 'write', path, new: true })));
    x.upload.onprogress = e => sent(e.loaded);
    x.upload.onload = () => { all = true; };
    x.onload = () => {
      let a = {};
      try { a = JSON.parse(x.responseText); } catch (e) { /* not s4net.py's own answer */ }
      if (a.ok) end(resolve); else end(reject, fail(a.error || 'NetworkError', a.text || `s4net.py answered ${x.status}`));
    };
    x.onerror = () => end(reject, fail('NetworkError', 'the upload was cut off: is s4net.py still running on this computer?'));
    x.onabort = () => end(reject, fail('AbortError', 'stopped'));
    if (signal.aborted) return end(reject, fail('AbortError', 'stopped'));
    signal.addEventListener('abort', stop);
    x.send(blob);
  });

  // the handles js/s4drive.js would remember: 'root' (the drive itself), 'projects' or 'samples'
  N.dir = which => (which === 'root' ? dirHandle('', 'S-4') : dirHandle(which.toUpperCase(), which.toUpperCase()));
})(window.S4);
