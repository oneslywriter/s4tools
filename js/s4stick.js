'use strict';
// A USB stick for the S-4, prepared from the browser (File System Access, Chrome / Edge): an auto-backup stick, with
// an S4-BACKUP folder that the s4tools auto-backup service on the S-4 copies projects to (device/autobackup).
(function (S4) {
  const K = S4.stick = { supported: typeof window.showDirectoryPicker === 'function' };
  const README = 'https://github.com/oneslywriter/s4tools/blob/main/device/autobackup/README.md';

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

  function failed(e, what) {
    if (e && e.name === 'AbortError') return S4.toast(`${what}: the window was closed`, 'err');
    S4.toast(`${what}: ${e && e.message || e}`, 'err');
  }

  // The "USB stick for the S-4" window. Setting up is its own click: Chrome only opens a folder picker right after one.
  K.open = function () {
    const h = S4.h;
    const samples = h('input', { type: 'checkbox' });
    S4.modal('USB stick for the S-4', h('div', { class: 'set-body' },
      h('h4', {}, 'Automatic project backup'),
      h('div', { class: 'note' }, 'Gets a stick ready for the s4tools auto-backup on the S-4 (device/autobackup): plugged into the S-4, it receives a copy of every project, keeping older versions.'),
      h('div', { class: 'note' }, 'This works only on an S-4 that has the auto-backup installed, an unofficial add-on that needs the Launcher, a third-party loader. A stock S-4 copies nothing to the stick.'),
      h('label', {}, samples, ' Samples too'),
      h('div', {}, h('button', { class: 'btn', onclick: () => setupBackup(samples.checked).catch(e => failed(e, 'Stick not set up')) }, 'Set up a stick…'), ' ',
        h('a', { class: 'btn', href: README, target: '_blank', rel: 'noopener' }, 'About the auto-backup'))));
  };
})(window.S4);
