'use strict';
// USB sticks for the S-4, prepared from the browser (File System Access, Chrome / Edge):
//  - an auto-backup stick: an S4-BACKUP folder that the s4tools auto-backup service on the S-4 copies projects to
//    (device/autobackup)
//  - an installer stick: the contents of a release zip whose root has an s4diagnostics script (e.g. the Launcher's
//    USB installer), which the S-4 runs as root, unchecked, when the stick is plugged in
(function (S4) {
  const K = S4.stick = { supported: typeof window.showDirectoryPicker === 'function' };

  async function pickStick(why) {
    S4.toast(why);
    return window.showDirectoryPicker({ id: 's4-stick', mode: 'readwrite' });
  }

  async function writeFile(dir, path, data) {
    const parts = path.split('/').filter(Boolean);
    for (const p of parts.slice(0, -1)) dir = await dir.getDirectoryHandle(p, { create: true });
    const w = await (await dir.getFileHandle(parts[parts.length - 1], { create: true })).createWritable();
    await w.write(data);
    await w.close();
  }

  async function readText(dir, path) {
    try {
      const parts = path.split('/');
      for (const p of parts.slice(0, -1)) dir = await dir.getDirectoryHandle(p);
      return await (await (await dir.getFileHandle(parts[parts.length - 1])).getFile()).text();
    } catch (e) { return null; }
  }

  // An S4-BACKUP folder on the stick (options.txt with "samples" when asked). Says when it was last backed up.
  async function setupBackup(samples) {
    const root = await pickStick('Choose the USB stick (its top folder)');
    const dst = await root.getDirectoryHandle('S4-BACKUP', { create: true });
    const log = await readText(dst, 'backup.log');
    await writeFile(dst, 'options.txt', samples ? 'samples\n' : '# put a line "samples" here to back up SAMPLES too\n');
    await writeFile(dst, 'README.txt',
      'Plug this stick into an S-4 that has the s4tools auto-backup installed, and it copies the projects here.\r\n' +
      'PROJECTS: the latest copy. REPLACED/<n>: files that backup <n> replaced. backup.log: what each backup did.\r\n' +
      'The S-4 never deletes anything here.\r\n');
    const last = log && log.trim().split('\n').filter(l => l.startsWith('===')).pop();
    S4.toast(`"${root.name}" is ready for S-4 backups${samples ? ', with samples' : ''}.${last ? ' Last: ' + last.replace(/^=+ /, '') : ''}`);
  }

  // The installer files of a release zip: the folder that holds s4diagnostics becomes the stick's root (so the zip
  // may wrap everything in a folder of its own).
  const readInstaller = K.readInstaller = async function (zipFile) {
    const files = await S4.zip.read(zipFile);
    const names = [...files.keys()].filter(n => !/(^|\/)(__MACOSX|\.DS_Store)(\/|$)/.test(n));
    const diag = names.find(n => /(^|\/)s4diagnostics$/.test(n));
    if (!diag) throw new Error(`${zipFile.name} has no s4diagnostics file, so it isn't an S-4 USB installer`);
    const prefix = diag.slice(0, -'s4diagnostics'.length);
    return names.filter(n => n.startsWith(prefix)).map(n => ({ path: n.slice(prefix.length), data: files.get(n) }));
  };

  // s4diagnostics gets Unix line endings: the S-4 can't run it with Windows (CRLF) ones, which an editor may add
  // when Wi-Fi details are filled in. Every other file is written byte for byte (installers check their checksums).
  async function writeInstaller(files) {
    const root = await pickStick('Choose the USB stick (its top folder). It should be FAT32');
    if (await readText(root, 's4diagnostics') !== null &&
      !confirm(`"${root.name}" already has an S-4 installer (s4diagnostics). Replace it?`)) return;
    const dec = new TextDecoder(), enc = new TextEncoder();
    for (const f of files) {
      let data = f.data;
      if (f.path === 's4diagnostics') {
        const text = dec.decode(data);
        if (text.includes('\r\n')) data = enc.encode(text.replace(/\r\n/g, '\n'));
      }
      await writeFile(root, f.path, data);
    }
    S4.toast(`Wrote ${files.length} files to "${root.name}". Eject it, then plug it into the S-4 while the S-4 is on.`);
  }

  function failed(e, what) {
    if (e && e.name === 'AbortError') return S4.toast(`${what}: the window was closed`, 'err');
    S4.toast(`${what}: ${e && e.message || e}`, 'err');
  }

  // The "USB stick for the S-4" window. Each step is its own click: Chrome only opens a folder picker right after one.
  // An installer comes only from a zip chosen here, and is written only once the box saying it is trusted is ticked.
  K.open = function () {
    const h = S4.h;
    let installer = null;
    const samples = h('input', { type: 'checkbox' });
    const zipName = h('span', { class: 'note' }, '');
    const write = h('button', { class: 'btn', disabled: true, onclick: () => writeInstaller(installer).catch(e => failed(e, 'Not written')) }, '3. Write it to a stick…');
    const trust = h('input', { type: 'checkbox', disabled: true, onchange: () => { write.disabled = !installer || !trust.checked; } });
    const zipInput = h('input', {
      type: 'file', accept: '.zip', hidden: true,
      onchange: async () => {
        const f = zipInput.files[0];
        zipInput.value = '';
        if (!f) return;
        installer = null;
        trust.checked = false;
        write.disabled = trust.disabled = true;
        zipName.textContent = '';
        try {
          if (!/\.zip$/i.test(f.name)) throw new Error(`${f.name} isn't a zip`);
          installer = await readInstaller(f);
          zipName.textContent = `${f.name}: ${installer.length} files`;
          trust.disabled = false;
        } catch (e) { installer = null; failed(e, 'Can\'t use that zip'); }
      },
    });
    S4.modal('USB stick for the S-4', h('div', { class: 'set-body' },
      h('h4', {}, 'Automatic project backup'),
      h('div', { class: 'note' }, 'Gets a stick ready for the s4tools auto-backup on the S-4 (device/autobackup): plugged into the S-4, it receives a copy of every project, keeping older versions.'),
      h('label', {}, samples, ' Samples too'),
      h('div', {}, h('button', { class: 'btn', onclick: () => setupBackup(samples.checked).catch(e => failed(e, 'Stick not set up')) }, 'Set up a stick…')),
      h('h4', {}, 'Installer stick: runs as root'),
      h('div', { class: 'note' }, 'Puts an S-4 USB installer (a release zip with an s4diagnostics file, such as the Launcher\'s) onto a FAT32 stick, with the right folder layout and line endings. When the stick is plugged in, the S-4 runs that s4diagnostics as root.'),
      h('div', { class: 'note stk-warn' }, h('span', { class: 'lbl bright' }, 'Warning'), ' Neither the S-4 nor s4tools checks what it runs, and it can change or break the S-4\'s system. Only use release zips you trust, such as the Launcher\'s.'),
      h('div', {}, h('button', { class: 'btn', onclick: () => zipInput.click() }, '1. Choose the release zip…'), ' ', zipName),
      h('label', { class: 'stk-trust' }, trust, ' 2. I trust this zip and where it came from'),
      h('div', {}, write),
      zipInput));
  };
})(window.S4);
