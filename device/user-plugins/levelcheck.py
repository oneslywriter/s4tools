#!/usr/bin/env python3
"""Level check for the plugin pack: every plugin, one at a time, through the S-4 app's own libpd (pdtest.py on the
S-4, offline: nothing plays aloud and the app keeps running), measured on this computer.

    python device/user-plugins/levelcheck.py S4_IP [--only VERB,COMB] [--plugins DIR] [--out DIR] [--start min|default]

It copies pdtest.py, a test signal and the plugins from --plugins (default: the pack in plugins/, so a changed
plugin is checked before it goes onto the S-4's drive) to /tmp/lvl on the S-4, runs each plugin in turn, brings
each output WAV back and deletes it there, so the S-4 only ever holds one (its memory is small; never run two of
these at once). --start min starts every knob at its minimum, as a plugin picked by hand is (each then keeps its
own starting values: the start hold in make_plugins.py's FX); default sends the declared defaults.

The effects get fx_in.wav: music (a kick and a bass line under a chord and hats) for 2 s, pink noise for 2.5 s,
then silence. For each it prints the output against the input: the level on the music and on the noise, the gain
in six bands from the noise, the peak and the tail. The synths and DRUM get notes (a note, a chord, a low note) on
silence, and STEPS runs with the S-4 playing; for those it prints the level and peak of each part. The numbers are
also written to levels.json in --out, with the WAVs.
"""
import argparse
import json
import os
import subprocess
import sys
import wave

import numpy as np
from scipy import signal as sps

HERE = os.path.dirname(os.path.abspath(__file__))
PACK = os.path.normpath(os.path.join(HERE, '..', '..', 'plugins'))
SR = 48000
SECONDS = 6.0
MUSIC, NOISE, TAIL = (0.5, 2.0), (2.75, 4.5), (4.7, 6.0)   # the windows measured, in seconds
BANDS = [('sub', 20, 80), ('bass', 80, 250), ('lowmid', 250, 1000), ('mid', 1000, 4000), ('high', 4000, 12000),
         ('air', 12000, 20000)]
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10']
REMOTE = '/tmp/lvl'

SYNTH_NOTES = ['48:100@0.2+1.3', '48:100@2.0+1.5', '55:100@2.0+1.5', '60:100@2.0+1.5', '64:100@2.0+1.5',
               '36:100@4.0+1.0']
SYNTH_WINDOWS = {'note': (0.3, 1.5), 'chord': (2.1, 3.5), 'low': (4.05, 5.0)}
DRUM_NOTES = (['36:100@%.3f+0.1' % (0.2 + 0.5 * k) for k in range(4)] +
              ['38:100@2.0+0.1', '38:100@2.5+0.1'] + ['42:100@%.3f+0.05' % (2.0 + 0.125 * k) for k in range(8)] +
              ['46:100@3.1+0.3'] + ['%d:100@%.1f+0.2' % (n, 4.0 + 0.3 * k) for k, n in enumerate((41, 43, 45))])
DRUM_WINDOWS = {'kick': (0.2, 2.0), 'snare+hats': (2.0, 3.0), 'toms': (4.0, 5.5)}


def test_signal():
    """2 s of music, 2.5 s of pink noise at -20 dBFS RMS, then 1.5 s of silence, the same on both sides."""
    rng = np.random.default_rng(4)
    n = int(SECONDS * SR)
    t = np.arange(n) / SR
    music = np.zeros(n)
    for k in range(4):  # a kick every half second: a sine falling from 110 to 50 Hz
        s = int((k * 0.5) * SR)
        tt = t[:int(0.45 * SR)]
        f = 50 + 60 * np.exp(-tt / 0.03)
        music[s:s + tt.size] += 0.7 * np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tt / 0.18)
    bass = np.zeros(n)  # a saw bass, A1 then F1, low-passed
    for k, f in enumerate((55.0, 55.0, 43.65, 49.0)):
        s, e = int(k * 0.5 * SR), int((k * 0.5 + 0.45) * SR)
        tt = t[s:e] - t[s]
        bass[s:e] = (2 * ((tt * f) % 1) - 1) * np.minimum(1, tt / 0.005) * np.exp(-tt / 0.6)
    b, a = sps.butter(2, 400 / (SR / 2))
    music += 0.35 * sps.lfilter(b, a, bass)
    chord = sum(np.sin(2 * np.pi * f * t) for f in (220, 277.2, 329.6, 440)) * 0.05
    music[:int(2 * SR)] += chord[:int(2 * SR)]
    hats = rng.standard_normal(n)
    b, a = sps.butter(2, 6000 / (SR / 2), 'high')
    hats = sps.lfilter(b, a, hats)
    env = np.zeros(n)
    for k in range(16):
        s = int(k * 0.125 * SR)
        tt = t[:int(0.1 * SR)]
        env[s:s + tt.size] = np.exp(-tt / 0.02)
    music += 0.12 * hats * env
    music[int(2 * SR):] = 0
    music *= 0.7 / np.max(np.abs(music))  # peaks at -3 dBFS
    white = rng.standard_normal(n)
    b = [0.049922035, -0.095993537, 0.050612699, -0.004408786]  # Paul Kellet's pink filter
    a = [1, -2.494956002, 2.017265875, -0.522189400]
    pink = sps.lfilter(b, a, white)
    seg = (t >= 2.0) & (t < 4.5)
    pink *= 0.1 / np.sqrt(np.mean(pink[seg] ** 2))
    fade = np.clip(np.minimum(t - 2.0, 4.5 - t) / 0.01, 0, 1)
    x = music + pink * seg * fade
    return np.clip(x, -1, 1)


def write_wav(path, x):
    x = np.atleast_2d(x)
    if x.shape[0] == 1:
        x = np.vstack([x, x])
    pcm = (np.clip(x.T, -1, 1) * 32767).astype('<i2')
    with wave.open(path, 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def read_wav(path):
    with wave.open(path, 'rb') as w:
        ch, data = w.getnchannels(), w.readframes(w.getnframes())
    return (np.frombuffer(data, '<i2').astype(float) / 32768).reshape(-1, ch).T


def db(x):
    return 20 * np.log10(max(x, 1e-9))


def rms(x, win):
    a, b = (int(v * SR) for v in win)
    seg = x[..., a:b]
    return float(np.sqrt(np.mean(seg ** 2))) if seg.size else 0.0


def band_gains(x_in, y, win):
    """Out over in, in dB, per band, from Welch spectra of the noise (the mean power of both sides)."""
    a, b = (int(v * SR) for v in win)
    f, pin = sps.welch(x_in[a:b], SR, nperseg=8192)
    pout = np.mean([sps.welch(y[c, a:b], SR, nperseg=8192)[1] for c in range(y.shape[0])], axis=0)
    out = {}
    for name, lo, hi in BANDS:
        m = (f >= lo) & (f < hi)
        out[name] = round(10 * np.log10(max(pout[m].sum(), 1e-20) / max(pin[m].sum(), 1e-20)), 1)
    return out


def analyse_effect(x_in, y):
    r = {}
    for name, win in (('music', MUSIC), ('noise', NOISE)):
        r[name] = round(db(rms(y, win)) - db(rms(x_in, win)), 1)
        r[name + '_L'] = round(db(rms(y[0], win)) - db(rms(x_in, win)), 1)
        r[name + '_R'] = round(db(rms(y[1], win)) - db(rms(x_in, win)), 1)
    r['bands'] = band_gains(x_in, y, NOISE)
    r['music_bands'] = band_gains(x_in, y, MUSIC)
    r['peak'] = round(db(float(np.max(np.abs(y)))), 1)
    r['clipped'] = int(np.sum(np.abs(y) >= 0.999))
    r['tail'] = round(db(rms(y, TAIL)), 1)
    return r


def analyse_source(y, windows):
    r = {}
    for name, win in windows.items():
        a, b = (int(v * SR) for v in win)
        r[name] = {'rms': round(db(rms(y, win)), 1), 'peak': round(db(float(np.max(np.abs(y[:, a:b])))), 1)}
    r['peak'] = round(db(float(np.max(np.abs(y)))), 1)
    r['clipped'] = int(np.sum(np.abs(y) >= 0.999))
    return r


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('host')
    ap.add_argument('--only', default='', help='comma-separated names, e.g. VERB,COMB')
    ap.add_argument('--plugins', default=PACK)
    ap.add_argument('--out', default=os.path.join(os.getcwd(), 'levels'))
    ap.add_argument('--start', default='min', choices=['min', 'default'])
    ap.add_argument('--set', action='append', default=[], help='NAME:Label=v, passed on to pdtest for that plugin')
    ap.add_argument('--wet', action='store_true', help='Mix=1 (at 0.1 s, after the start hold) where a plugin has one')
    o = ap.parse_args()
    host = f'root@{o.host}'
    pack = json.load(open(os.path.join(o.plugins, 'pack.json')))
    only = {s.strip().upper().removeprefix('S4T_') for s in o.only.split(',') if s.strip()}
    plugins = [p for p in pack['plugins'] if not only or p['id'].removeprefix('S4T_') in only]
    os.makedirs(o.out, exist_ok=True)
    x = test_signal()
    write_wav(os.path.join(o.out, 'fx_in.wav'), x)

    run(SSH + [host, f'rm -rf {REMOTE} && mkdir -p {REMOTE}'])
    run(['scp', '-q', os.path.join(HERE, 'pdtest.py'), os.path.join(o.out, 'fx_in.wav'), f'{host}:{REMOTE}/'])
    results = {}
    for p in plugins:
        name = p['id']
        folder = f'{name}.torsoplugin'
        run(['scp', '-q', '-r', os.path.join(o.plugins, folder), f'{host}:{REMOTE}/'])
        args = ['python3', 'pdtest.py', folder, '--seconds', str(SECONDS), '--start', o.start, '--out', 'o.wav']
        if any(f.endswith('.pd_linux') for f in p['files']):
            args.append('--realtime')  # the IR reverbs build their IR on a thread of their own
        for s in o.set:
            who, _, what = s.partition(':')
            if who.upper().removeprefix('S4T_') == name.removeprefix('S4T_'):
                args += ['--set', what]
        if o.wet and any(q['label'] == 'Mix' for q in p['params']):
            args += ['--set', 'Mix=1@0.1']
        if p['kind'] == 'effect':
            args += ['--in-wav', 'fx_in.wav']
        elif name == 'S4T_DRUM':
            args += ['--input', 'silence'] + [a for n in DRUM_NOTES for a in ('--note', n)]
        elif p['kind'] == 'material':
            args += ['--input', 'silence'] + [a for n in SYNTH_NOTES for a in ('--note', n)]
        else:  # STEPS: a modulator, its output is its value
            args += ['--input', 'silence', '--playing', '1@0.1', '--set', 'Change=0.5@0.2']
        cmd = f'cd {REMOTE} && ' + ' '.join(args) + ' > log.txt 2>&1; echo $?; tail -3 log.txt'
        res = run(SSH + [host, cmd])
        status = res.stdout.split('\n', 1)[0].strip()
        tag = '_wet' if o.wet else ''
        local = os.path.join(o.out, f'{name}{tag}.wav')
        run(['scp', '-q', f'{host}:{REMOTE}/o.wav', local])
        run(['scp', '-q', f'{host}:{REMOTE}/log.txt', os.path.join(o.out, f'{name}{tag}.log')])
        run(SSH + [host, f'rm -rf {REMOTE}/o.wav {REMOTE}/{folder}'])
        y = read_wav(local)
        if p['kind'] == 'effect':
            r = analyse_effect(x, y)
        elif name == 'S4T_DRUM':
            r = analyse_source(y, DRUM_WINDOWS)
        elif p['kind'] == 'material':
            r = analyse_source(y, SYNTH_WINDOWS)
        else:
            r = {'min': round(float(y.min()), 3), 'max': round(float(y.max()), 3)}
        r['pdtest_exit'] = status
        results[name] = r
        print(name, json.dumps(r), flush=True)
    run(SSH + [host, f'rm -rf {REMOTE}'])
    path = os.path.join(o.out, 'levels_wet.json' if o.wet else 'levels.json')
    old = json.load(open(path)) if os.path.exists(path) else {}
    old.update(results)
    json.dump(old, open(path, 'w'), indent=1)

    print(f'\nEffects: out against in, dB; peak in dBFS. Start: {o.start}{", Mix 1" if o.wet else ""}.')
    for key, what in (('bands', 'bands from the noise'), ('music_bands', 'bands from the music')):
        print(f'{what:14}{"music":>7}{"noise":>7}' + ''.join(f'{b[0]:>8}' for b in BANDS) + f'{"peak":>7}{"tail":>7}')
        for name, r in results.items():
            if 'bands' in r:
                print(f'{name:14}{r["music"]:7.1f}{r["noise"]:7.1f}' + ''.join(f'{r[key][b[0]]:8.1f}' for b in BANDS)
                      + f'{r["peak"]:7.1f}{r["tail"]:7.1f}')
    print('\nSources: RMS / peak, dBFS.')
    for name, r in results.items():
        if 'bands' not in r and 'min' not in r:
            print(f'{name:14}' + '  '.join(f'{k} {v["rms"]:.1f}/{v["peak"]:.1f}' for k, v in r.items() if isinstance(v, dict))
                  + f'  clipped {r["clipped"]}')
        elif 'min' in r:
            print(f'{name:14}range {r["min"]} .. {r["max"]}')
    in_music, in_noise = db(rms(x, MUSIC)), db(rms(x, NOISE))
    print(f'\nThe input: music {in_music:.1f} dBFS RMS, noise {in_noise:.1f} dBFS RMS, peak {db(float(np.max(np.abs(x)))):.1f} dBFS.')


if __name__ == '__main__':
    main()
