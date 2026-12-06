#!/usr/bin/env python3
"""Make the test projects for USER plugins and the S-4's hidden devices (README.md).

    python make_test_projects.py BASE_PROJECT_FOLDER OUT_FOLDER

BASE_PROJECT_FOLDER is a copy of a small project with a DISC sample on track 1 (S4T TIMING is used). Its
sample is copied to all four tracks, so each track can be heard on its own. Writes:

  S4T PLUGIN.s4project  COLOR is USER on every track with the test plugin (its folder, under /data/PLUGINS on
                        T1 and T3, the browser path on T2 and T4), and a sustained chord in place of the click
                        so the tremolo can be heard. Needs experimental mode (README.md).
  S4T HIDDEN.s4project  T1 FILTER is MODES (filter slot device 1), T2 MODULATOR 1 is BLEND (type 3).
                        No experimental_* MOSAIC values: OS 2.2.0 rejects the whole project for them
                        ("unknown_key", 2026-12-05).
  S4T PROBE.s4project   The probe plugin (make_plugins.py) three ways: T1 MATERIAL is USER (a sound source,
                        played by MIDI notes on channel 1), T2 COLOR is USER (on the chord), T3 MODULATOR 1 is
                        USER. T4 plays the chord as it is.
  S4T FX.s4project      The effects pack (make_plugins.py) on the chord, in COLOR: T1 TREMOLO, T2 CRUSH, T3 COMB
                        (MIDI notes on channel 3 tune it), T4 TAPE, with FREEZE in T4's SPACE (the triangle
                        button freezes).
"""
import copy
import json
import math
import os
import shutil
import sys
import wave

PLUGIN = 'S4T_TREMOLO.torsoplugin'
# The two forms the app finds (2026-12-05). A path to the .pd itself, or the bare folder name, is "not found".
PLUGIN_PATHS = [
    f'/data/PLUGINS/{PLUGIN}',
    f'/tmp/S-4/browser/PLUGINS/USER/{PLUGIN}',
    f'/data/PLUGINS/{PLUGIN}',
    f'/tmp/S-4/browser/PLUGINS/USER/{PLUGIN}',
]
COLOR_USER, SPACE_USER, FILTER_MODES, MOD_BLEND, MATERIAL_USER, MOD_USER = 1, 1, 1, 3, 3, 5
P = lambda v: {'value': v, 'mode': ''}


def base(src):
    with open(os.path.join(src, 'project.json'), encoding='utf-8') as f:
        p = json.load(f)
    assert p['version'] == 'v14', p['version']
    return p


def pad_wav(path, frames=96000, sr=48000):
    """A sustained chord, 24-bit stereo, as long as the base click (2 s). Every frequency is a multiple of
    0.5 Hz, so it loops without a click; a tremolo is easy to hear on it."""
    notes = [(110.0, 110.0), (220.0, 220.5), (261.5, 261.0), (329.5, 330.0)]
    data = bytearray()
    for n in range(frames):
        t = n / sr
        frame = []
        for ch in (0, 1):
            v = sum(math.sin(2 * math.pi * f[ch] * h * t) / (h * h) for f in notes for h in (1, 2, 3))
            frame.append(int(max(-1, min(1, v * 0.14)) * 8388607))
        for s in frame:
            data += s.to_bytes(3, 'little', signed=True)
    with wave.open(path, 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(3)
        w.setframerate(sr)
        w.writeframes(bytes(data))


def write(out, name, p, src, pad=False):
    d = os.path.join(out, name + '.s4project')
    if os.path.exists(d):
        shutil.rmtree(d)
    os.makedirs(os.path.join(d, 'discs'))
    for sub in ('tapes', 'granular_buffers'):
        os.makedirs(os.path.join(d, sub))
    wav = os.path.join(src, 'discs', 'scene1_track1.wav')
    for t in range(4):
        dst = os.path.join(d, 'discs', f'scene1_track{t + 1}.wav')
        if pad:
            pad_wav(dst)
        else:
            shutil.copyfile(wav, dst)
    with open(os.path.join(d, 'project.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(p, f, separators=(',', ':'))
    return d


def every_track_plays_t1(p):
    tracks = p['data']['scenes']['0']['tracks']
    for t in range(1, 4):
        tracks[t]['material'] = copy.deepcopy(tracks[0]['material'])
    return tracks


def main(src, out):
    p = base(src)
    tracks = every_track_plays_t1(p)
    for t, path in enumerate(PLUGIN_PATHS):
        c = tracks[t]['color']
        c['selected'] = COLOR_USER
        c['user'] = {'plugin_path': path, 'param1': P(0.25)}
    print(write(out, 'S4T PLUGIN', p, src, pad=True))

    p = base(src)
    tracks = every_track_plays_t1(p)
    tracks[0]['filter']['selected'] = FILTER_MODES
    tracks[0]['filter']['modes'] = {}
    tracks[1]['modulator1']['selected'] = MOD_BLEND
    tracks[1]['modulator1']['blend'] = {}
    print(write(out, 'S4T HIDDEN', p, src))

    p = base(src)
    tracks = every_track_plays_t1(p)
    probe = {'plugin_path': '/data/PLUGINS/S4T_PROBE.torsoplugin'}
    tracks[0]['material']['selected'] = MATERIAL_USER
    tracks[0]['material']['user'] = dict(probe)
    tracks[1]['color']['selected'] = COLOR_USER
    tracks[1]['color']['user'] = dict(probe)
    tracks[2]['modulator1']['selected'] = MOD_USER
    tracks[2]['modulator1']['user'] = dict(probe)
    print(write(out, 'S4T PROBE', p, src, pad=True))

    p = base(src)
    tracks = every_track_plays_t1(p)
    fx = lambda name: {'plugin_path': f'/data/PLUGINS/{name}.torsoplugin'}
    for t, name in enumerate(['S4T_TREMOLO', 'S4T_CRUSH', 'S4T_COMB', 'S4T_TAPE']):
        tracks[t]['color']['selected'] = COLOR_USER
        tracks[t]['color']['user'] = fx(name)
    tracks[3]['space']['selected'] = SPACE_USER
    tracks[3]['space']['user'] = fx('S4T_FREEZE')
    print(write(out, 'S4T FX', p, src, pad=True))


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
