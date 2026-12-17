#!/usr/bin/env python3
"""MAIN on the S-4 (VERIFY.md, 2026-12-16): MAIN (CC 61, channel 16) against the main_level the app keeps in
/data/settings.json, for every CC 0-127. MAIN isn't in a project, so this is the only place to read it.

The app writes settings.json a little after each change. Each step sends one CC and waits up to 6 s for the
file's contents to change (the 'saved' flag; the files' times can't show it, since /data keeps a 1980 mtime while
the S-4's clock is in 1970), then reads the level, retrying a read that meets the file mid-write. A step that sees
no change in 6 s reads the file as it is.

Leaves people alone and puts the owner's level back:
- It starts only once nobody has touched the S-4 for 3 minutes and PLAY wasn't pressed since the app started (a
  MIDI start from a computer leaves no trace there: make sure nothing plays the S-4 over MIDI), then copies
  settings.json to /data/main_sweep_backup.json itself (on /data, so a power cut or a reboot mid-sweep keeps it)
  and prints the owner's level. It refuses to run while that file exists: an earlier run that didn't finish left
  the only copy of the owner's settings there (put it back as /data/settings.json by hand first).
- A press or knob turn the app logs stops the sweep (it logs none for the four shape buttons).
- At the end, or on a kill (SIGTERM, SIGHUP; ignored once the ending has begun), it sends the CC nearest the
  owner's level, waits for that save, puts the backup back byte for byte and deletes it. The app still holds the nearest CC's level: restart it (with
  device/panel-shim: shimctl.sh stop) so it reads the file.

On the S-4, beside device/user-plugins/appbench.py and jackrec.py:
  nohup python3 main_sweep.py > main_sweep.log 2>&1 &      (the sweep lands in mainsweep.json)
"""
import json
import os
import shutil
import signal
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.argv = sys.argv[:1]
import appbench as ab  # noqa: E402
import jackrec as jr  # noqa: E402

SETTINGS = '/data/settings.json'
BACKUP = '/data/main_sweep_backup.json'
APPLOG = os.path.join(ab.TORSO, 'latest', 'torso.log')


class Quiet:
    quiet_s, wait_max_s = 180, 600


def level():
    for _ in range(40):
        try:
            return json.load(open(SETTINGS))['data']['main_level']
        except (ValueError, KeyError, OSError):
            time.sleep(0.05)
    raise RuntimeError('settings.json could not be read')


def send_and_wait(seq, cc):
    before = open(SETTINGS, 'rb').read()
    seq.cc(16, 61, cc)
    t = time.time()
    saved = False
    while time.time() - t < 6:
        time.sleep(0.05)
        try:
            if open(SETTINGS, 'rb').read() != before:
                saved = True
                break
        except OSError:
            pass
    time.sleep(0.15)
    return saved


def ending(*_):
    sys.exit(143)


if os.path.exists(BACKUP):
    raise SystemExit(f'{BACKUP} is there from a run that did not finish: put it back as {SETTINGS} first. Nothing done')
signal.signal(signal.SIGTERM, ending)
signal.signal(signal.SIGHUP, ending)
if not ab.wait_quiet(Quiet, None):
    raise SystemExit('someone is using the S-4: nothing sent')
if 'Button pressed: playButton' in ab.read(APPLOG):
    raise SystemExit('PLAY was pressed since the app started: it may be playing, nothing sent')
shutil.copyfile(SETTINGS, BACKUP + '.tmp')
os.replace(BACKUP + '.tmp', BACKUP)
os.sync()
original = json.load(open(BACKUP))['data']['main_level']
print(f'the owner\'s main_level: {original} (backed up in {BACKUP})', flush=True)
start = ab.sod()
seq = jr.Seq()
out, stopped = [], None
try:
    for cc in range(128):
        now = ab.sod()
        if (now - start) % 86400 < 43200 and ab.touches(APPLOG, start, now):
            stopped = f'someone touched the S-4 at CC {cc}'
            break
        saved = send_and_wait(seq, cc)
        out.append((cc, level(), saved))
finally:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    near = min(out, key=lambda x: abs(x[1] - original))[0] if out else None
    if near is not None:
        send_and_wait(seq, near)
        time.sleep(1.0)
    shutil.copyfile(BACKUP, SETTINGS + '.tmp')
    os.replace(SETTINGS + '.tmp', SETTINGS)
    os.sync()
    same = open(SETTINGS, 'rb').read() == open(BACKUP, 'rb').read()
    if same:
        os.remove(BACKUP)
    with open(os.path.join(HERE, 'mainsweep.json'), 'w') as f:
        json.dump({'original': original, 'nearest_cc': near, 'sweep': out, 'stopped': stopped}, f)
    print('original', original, 'nearest CC', near, 'points', len(out), 'stopped', stopped,
          'settings.json put back' if same else f'settings.json NOT put back: the backup stays in {BACKUP}')
