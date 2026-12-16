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
                        button freezes). Every knob has a stored value: without one the S-4 starts a knob at its
                        minimum, which leaves Depth and Mix at 0 and every effect dry (2026-12-05).
  S4T LAB.s4project     One load for the next tests (make_plugins.py): T1 MATERIAL is S4T SYNTH (MIDI channel 1),
                        T2 COLOR is S4T LAB (prints the clock, MIDI and knob tests), T3 MODULATOR 1 is S4T LFO
                        mapped to T3's DISC level, T4 has TREMOLO (stereo, stored values) and FREEZE.
  S4T LAB2.s4project    T1 MATERIAL S4T WAVE into CHORUS and VERB (MIDI channel 1). T2 the chord into SHIFT (+12,
                        feedback: a shimmer) and VERB. T3 the chord into RING, its Note sequenced by S4T STEPS
                        (modulator 1); modulator 2 is S4T MODPROBE (does a modulator get the clock?). T4 MATERIAL
                        S4T SYNTH into VERB (MIDI channel 4).
  S4T CLAP.s4project    The first CLAP plugin, S4T CLAPPROBE (a tremolo that logs what the host does to
                        /tmp/s4t_clapprobe.log), in COLOR on the chord: T1 free at 4 Hz, T2 synced to 1/8 notes, T3 at
                        no depth with S4T LFO (modulator 1) mapped to its Depth (do modulators reach a CLAP plugin?). T4 has
                        it as MATERIAL, to see whether a CLAP material gets notes.
  S4T LAB3.s4project    T1 MATERIAL S4T DRUM (MIDI channel 1: C kick, D snare, F# and A# hats, others toms) into a
                        small VERB. T2 MATERIAL S4T FM (MIDI channel 2) into a 3/16 ping-pong DELAY. T3 the chord
                        into CLOUD, an octave up. T4 the chord into a driven DELAY, then a slow CLOUD an octave down.
  S4T PICS1.s4project   Every plugin picture (pictures.py), to look at: T1-T4 MATERIAL SYNTH, WAVE, FM, DRUM, and
                        COLOR TREMOLO, CRUSH, COMB, FREEZE.
  S4T PICS2.s4project   COLOR TAPE, RING, CHORUS, SHIFT and SPACE VERB, DELAY, CLOUD, on the chord.
  S4T PICS3.s4project   The convolution reverbs' pictures, every knob at its starting value as s4tools' Build stores
                        them: T1-T4 SPACE IRROOM, IRHALL, IRPLATE, IRVAST and T4 COLOR IRSWELL, on the chord.
  S4T IR PD.s4project   The pack's convolution reverbs (S4T_IR*) in SPACE, on the click: T1 IRROOM, T2 IRHALL,
                        T3 IRPLATE, T4 IRVAST, with IRSWELL in T4's COLOR before it (the heaviest track).
  S4T IR CLAP.s4project The same with the reverbs' CLAP form (S4T_IR*_CLAP, from build_clap.py --clap-reverbs): the
                        two projects differ only in the plugin paths, to compare the forms (appbench.py).
  S4T IR NONE.s4project The same without them: the base's DEFORM and VAST in those slots.
"""
import copy
import json
import math
import os
import shutil
import sys
import wave

from make_plugins import DRUM_KNOBS, FM_KNOBS, SYNTH_KNOBS, WAVE_KNOBS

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

# Stored knob values, in each control's own units, knob 1 first.
FX_VALUES = {
    'S4T_TREMOLO': [4, 1, 0, 0.25],         # Rate Hz, Depth, Shape SINE, Phase
    'S4T_CRUSH': [6, 4, 6, 1],              # Bits, Down, Drive dB, Mix
    'S4T_COMB': [48, 0.9, 0.3, 0.6],        # Note, Feedback, Damp, Mix
    'S4T_TAPE': [0.4, 0.3, 0.4, 0.6, 1],    # Wow, Flutter, Drive, Tone, Mix
    'S4T_FREEZE': [250, 1, 1],              # Length ms, Decay, Mix
    'S4T_RING': [60, 0, 0, 1],              # Note, Fine, Shape SINE, Mix
    'S4T_CHORUS': [0.6, 0.5, 0.25, 0.5],    # Rate Hz, Depth, Width, Mix
    'S4T_SYNTH': [v for _, v, _ in SYNTH_KNOBS],
    'S4T_WAVE': [v for _, v, _ in WAVE_KNOBS],
    'S4T_VERB': [0.6, 0.5, 1, 0.3, 10],     # Size, Damp, Width, Mix, Pre-delay ms
    'S4T_SHIFT': [12, 0, 60, 0, 0.5],       # Pitch st, Fine, Window ms, Feedback, Mix
    'S4T_DELAY': [120, 3, 0.45, 1, 0.6, 0.2, 0.15, 0.35],  # BPM, Div 1/8, Feedback, Ping, Tone, Drive, Wobble, Mix
    'S4T_CLOUD': [0.2, 120, 12, 0, 0.2, 0, 0.7, 0, 0.5],   # Position, Size ms, Density, Pitch, Spray, Wander, Width, Fb, Mix
    'S4T_FM': [v for _, v, _ in FM_KNOBS],
    'S4T_DRUM': [v for _, v, _ in DRUM_KNOBS],
    'S4T_STEPS': [120, 2, 8, 0, 0, 1, 1, 0],  # BPM, Div 1/16, Length, Change, Smooth, Seed, Amount, Offset
}


def ir_values(tag):
    """A convolution reverb's knobs at their starting values (reverbs.py), knob 1 first, as Build stores them."""
    import reverbs
    for t, _, vals, decay_max, *_ in reverbs.CONV:
        if t == tag:
            return [f['default'] for _, _, f in reverbs.conv_knobs(vals, decay_max)]
    raise KeyError(tag)


def user(name, values=None):
    """A slot's `user` block: the plugin's folder and its knob values."""
    vals = FX_VALUES.get(name, []) if values is None else values
    return dict({'plugin_path': f'/data/PLUGINS/{name}.torsoplugin'}, **{f'param{i + 1}': P(v) for i, v in enumerate(vals)})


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
    for t, name in enumerate(['S4T_TREMOLO', 'S4T_CRUSH', 'S4T_COMB', 'S4T_TAPE']):
        tracks[t]['color']['selected'] = COLOR_USER
        tracks[t]['color']['user'] = user(name)
    tracks[3]['space']['selected'] = SPACE_USER
    tracks[3]['space']['user'] = user('S4T_FREEZE')
    print(write(out, 'S4T FX', p, src, pad=True))

    p = base(src)
    tracks = every_track_plays_t1(p)
    tracks[0]['material']['selected'] = MATERIAL_USER
    tracks[0]['material']['user'] = user('S4T_SYNTH')
    tracks[1]['color']['selected'] = COLOR_USER
    tracks[1]['color']['user'] = user('S4T_LAB', [None, None, 0.8])  # only Pos2 (knob 3) stored
    for k in ('param1', 'param2'):
        del tracks[1]['color']['user'][k]
    tracks[2]['modulator1']['selected'] = MOD_USER
    tracks[2]['modulator1']['user'] = user('S4T_LFO', [1, 1])
    tracks[2]['modulator_mappings'] = {'material': {'disc': {'level': {'0': {'value': 0.5, 'mode': 0}}}}}
    tracks[3]['color']['selected'] = COLOR_USER
    tracks[3]['color']['user'] = user('S4T_TREMOLO', [3, 1, 1, 0.5])  # TRI, right channel half a cycle on
    tracks[3]['space']['selected'] = SPACE_USER
    tracks[3]['space']['user'] = user('S4T_FREEZE')
    print(write(out, 'S4T LAB', p, src, pad=True))

    p = base(src)
    tracks = every_track_plays_t1(p)
    tracks[0]['material']['selected'] = MATERIAL_USER
    tracks[0]['material']['user'] = user('S4T_WAVE')
    tracks[0]['color']['selected'] = COLOR_USER
    tracks[0]['color']['user'] = user('S4T_CHORUS', [0.6, 0.5, 0.25, 0.4])
    tracks[0]['space']['selected'] = SPACE_USER
    tracks[0]['space']['user'] = user('S4T_VERB', [0.7, 0.5, 1, 0.3, 20])
    tracks[1]['color']['selected'] = COLOR_USER
    tracks[1]['color']['user'] = user('S4T_SHIFT', [12, 0, 80, 0.6, 0.4])
    tracks[1]['space']['selected'] = SPACE_USER
    tracks[1]['space']['user'] = user('S4T_VERB', [0.85, 0.4, 1, 0.5, 30])
    tracks[2]['color']['selected'] = COLOR_USER
    tracks[2]['color']['user'] = user('S4T_RING', [60, 0, 0, 0.7])
    tracks[2]['modulator1']['selected'] = MOD_USER
    tracks[2]['modulator1']['user'] = user('S4T_STEPS', [120, 2, 8, 0, 0.1, 7, 1, 0])
    tracks[2]['modulator2']['selected'] = MOD_USER
    tracks[2]['modulator2']['user'] = user('S4T_MODPROBE', [])
    tracks[2]['modulator_mappings'] = {'color': {'user': {'param1': {'0': {'value': 0.15, 'mode': 0}}}}}
    tracks[3]['material']['selected'] = MATERIAL_USER
    tracks[3]['material']['user'] = user('S4T_SYNTH')
    tracks[3]['space']['selected'] = SPACE_USER
    tracks[3]['space']['user'] = user('S4T_VERB')
    print(write(out, 'S4T LAB2', p, src, pad=True))

    p = base(src)
    tracks = every_track_plays_t1(p)
    for t, vals in enumerate(([4, 1, 0, 1], [4, 1, 2, 1], [4, 0, 0, 1])):
        tracks[t]['color']['selected'] = COLOR_USER
        tracks[t]['color']['user'] = user('S4T_CLAPPROBE', vals)
    tracks[2]['modulator1']['selected'] = MOD_USER
    tracks[2]['modulator1']['user'] = user('S4T_LFO', [1, 1])
    tracks[2]['modulator_mappings'] = {'color': {'user': {'param2': {'0': {'value': 0.8, 'mode': 0}}}}}
    tracks[3]['material']['selected'] = MATERIAL_USER
    tracks[3]['material']['user'] = user('S4T_CLAPPROBE', [4, 1, 0, 1])
    print(write(out, 'S4T CLAP', p, src, pad=True))

    p = base(src)
    tracks = every_track_plays_t1(p)
    tracks[0]['material']['selected'] = MATERIAL_USER
    tracks[0]['material']['user'] = user('S4T_DRUM')
    tracks[0]['space']['selected'] = SPACE_USER
    tracks[0]['space']['user'] = user('S4T_VERB', [0.45, 0.5, 1, 0.12, 5])
    tracks[1]['material']['selected'] = MATERIAL_USER
    tracks[1]['material']['user'] = user('S4T_FM')
    tracks[1]['color']['selected'] = COLOR_USER
    tracks[1]['color']['user'] = user('S4T_DELAY', [120, 2, 0.5, 1, 0.55, 0.3, 0.2, 0.35])  # 3/16 ping-pong
    tracks[2]['color']['selected'] = COLOR_USER
    tracks[2]['color']['user'] = user('S4T_CLOUD', [0.3, 150, 18, 12, 0.3, 0.2, 0.8, 0.3, 0.7])
    tracks[3]['color']['selected'] = COLOR_USER
    tracks[3]['color']['user'] = user('S4T_DELAY', [120, 3, 0.6, 0.5, 0.45, 0.6, 0.5, 0.5])
    tracks[3]['space']['selected'] = SPACE_USER
    tracks[3]['space']['user'] = user('S4T_CLOUD', [0.6, 300, 6, -12, 0.5, 0, 1, 0, 0.4])
    print(write(out, 'S4T LAB3', p, src, pad=True))

    # every plugin's picture (pictures.py), to look at each page: the instruments and four effects ...
    p = base(src)
    tracks = every_track_plays_t1(p)
    for t, (mat, col) in enumerate(zip(['S4T_SYNTH', 'S4T_WAVE', 'S4T_FM', 'S4T_DRUM'],
                                       ['S4T_TREMOLO', 'S4T_CRUSH', 'S4T_COMB', 'S4T_FREEZE'])):
        tracks[t]['material']['selected'] = MATERIAL_USER
        tracks[t]['material']['user'] = user(mat)
        tracks[t]['color']['selected'] = COLOR_USER
        tracks[t]['color']['user'] = user(col)
    print(write(out, 'S4T PICS1', p, src, pad=True))

    # ... and the other effects, on the chord
    p = base(src)
    tracks = every_track_plays_t1(p)
    for t, name in enumerate(['S4T_TAPE', 'S4T_RING', 'S4T_CHORUS', 'S4T_SHIFT']):
        tracks[t]['color']['selected'] = COLOR_USER
        tracks[t]['color']['user'] = user(name)
    for t, name in enumerate(['S4T_VERB', 'S4T_DELAY', 'S4T_CLOUD']):
        tracks[t]['space']['selected'] = SPACE_USER
        tracks[t]['space']['user'] = user(name)
    print(write(out, 'S4T PICS2', p, src, pad=True))

    # ... and the convolution reverbs, their knobs at their starting values (a pick from s4tools' Build)
    p = base(src)
    tracks = every_track_plays_t1(p)
    for t, tag in enumerate(['IRROOM', 'IRHALL', 'IRPLATE', 'IRVAST']):
        tracks[t]['space']['selected'] = SPACE_USER
        tracks[t]['space']['user'] = user('S4T_' + tag, ir_values(tag))
    tracks[3]['color']['selected'] = COLOR_USER
    tracks[3]['color']['user'] = user('S4T_IRSWELL', ir_values('IRSWELL'))
    print(write(out, 'S4T PICS3', p, src, pad=True))

    # the convolution reverbs, in three projects that differ only there: the Pd form, the CLAP form (built beside it
    # by build_clap.py --clap-reverbs), and none (the base's own DEFORM and VAST at their settings, wet 0). No knob
    # values stored, so the reverbs start from their settings.txt.
    for label, suffix in (('PD', ''), ('CLAP', '_CLAP'), ('NONE', None)):
        p = base(src)
        tracks = every_track_plays_t1(p)
        if suffix is not None:
            for t, name in enumerate(['S4T_IRROOM', 'S4T_IRHALL', 'S4T_IRPLATE', 'S4T_IRVAST']):
                tracks[t]['space']['selected'] = SPACE_USER
                tracks[t]['space']['user'] = user(name + suffix)
            tracks[3]['color']['selected'] = COLOR_USER
            tracks[3]['color']['user'] = user('S4T_IRSWELL' + suffix)
        print(write(out, f'S4T IR {label}', p, src))


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
