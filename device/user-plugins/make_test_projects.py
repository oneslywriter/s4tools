#!/usr/bin/env python3
"""Make the two test projects for USER plugins and the S-4's hidden devices (README.md).

    python make_test_projects.py BASE_PROJECT_FOLDER OUT_FOLDER

BASE_PROJECT_FOLDER is a copy of a small project with a DISC sample on track 1 (S4T TIMING is used). Its
sample is copied to all four tracks, so each track can be heard on its own. Writes:

  S4T PLUGIN.s4project  COLOR is USER on every track, with the test plugin given four ways:
                        T1 the plugin folder, T2 the same through the browser path, T3 its main file, T4 the
                        folder's bare name. The app's log says which ones load.
  S4T HIDDEN.s4project  T1 FILTER is MODES (filter slot device 1), T2 MODULATOR 1 is BLEND (type 3),
                        T3 MOSAIC has the four experimental_* values.
"""
import copy
import json
import os
import shutil
import sys

PLUGIN = 'S4T_TREMOLO.torsoplugin'
PLUGIN_PATHS = [
    f'/data/PLUGINS/{PLUGIN}',
    f'/tmp/S-4/browser/PLUGINS/USER/{PLUGIN}',
    f'/data/PLUGINS/{PLUGIN}/main.pd',
    PLUGIN,
]
COLOR_USER, FILTER_MODES, MOD_BLEND = 1, 1, 3
P = lambda v: {'value': v, 'mode': ''}


def base(src):
    with open(os.path.join(src, 'project.json'), encoding='utf-8') as f:
        p = json.load(f)
    assert p['version'] == 'v14', p['version']
    return p


def write(out, name, p, src):
    d = os.path.join(out, name + '.s4project')
    if os.path.exists(d):
        shutil.rmtree(d)
    os.makedirs(os.path.join(d, 'discs'))
    for sub in ('tapes', 'granular_buffers'):
        os.makedirs(os.path.join(d, sub))
    wav = os.path.join(src, 'discs', 'scene1_track1.wav')
    for t in range(4):
        shutil.copyfile(wav, os.path.join(d, 'discs', f'scene1_track{t + 1}.wav'))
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
    print(write(out, 'S4T PLUGIN', p, src))

    p = base(src)
    tracks = every_track_plays_t1(p)
    tracks[0]['filter']['selected'] = FILTER_MODES
    tracks[0]['filter']['modes'] = {}
    tracks[1]['modulator1']['selected'] = MOD_BLEND
    tracks[1]['modulator1']['blend'] = {}
    m = tracks[2]['granular']['mosaic']
    for k in ('experimental_pattern', 'experimental_spray', 'experimental_stretch', 'experimental_accent'):
        m[k] = P(0.5)
    print(write(out, 'S4T HIDDEN', p, src))


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
