"""The S4T IR* convolution reverbs: what each one is, its knobs, its patch and its settings.txt.

Each reverb is a Pd patch that declares 13 knobs and passes their values to a compiled Pd external,
s4t_<slug>~.pd_linux (clap/s4t_conv_pd.c around the engine in clap/conv_engine.h), which does the work. They are in
the pack (plugins/): make_plugins.py writes each one's patch, settings.txt, metadata and picture and lists it in
pack.json; clap/build_clap.py compiles the externals into the same folders (and then runs make_plugins.py's pack
writer, so pack.json's hashes cover them). build_clap.py --clap-reverbs also writes the CLAP form, for comparing.
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))

# (tag, what it is, settings, longest Decay on the knob, partitions, a line for the site)
CONV = [
    ('IRROOM', 'A small, bright room, 0.7 s.',
     dict(decay=0.7, bright=10000, dark=3000, size=14, early=10, attack=0.012,
          mix=0.3, predelay=2, lowcut=150, highcut=14000, width=1.0), 3, '64 512 4096',
     'A convolution reverb: a small, bright room, for drums and voices that should sit in a space.'),
    ('IRHALL', 'A large hall, 2.8 s.',
     dict(decay=2.8, bright=8000, dark=1200, size=35, early=12, attack=0.06,
          mix=0.35, predelay=18, lowcut=100, highcut=10000, width=1.2), 6, '64 512 4096',
     'A convolution reverb: a large, dark hall, its space made from the knobs.'),
    ('IRPLATE', 'A dense, bright plate, 1.9 s.',
     dict(decay=1.9, bright=14000, dark=5000, size=0, early=0, attack=0.003,
          mix=0.3, predelay=8, lowcut=200, highcut=16000, width=1.0), 5, '64 512 4096',
     'A convolution reverb: a dense, bright plate with no early reflections.'),
    ('IRSWELL', 'A reversed reverb: each sound swells up over 1.4 s, then stops.',
     dict(decay=1.4, reverse='on', bright=9000, dark=2500, size=0, early=0, attack=0,
          mix=0.5, predelay=0, lowcut=150, highcut=12000, width=1.0), 4, '64 512 4096',
     'A reversed reverb: every sound swells up out of nowhere and stops.'),
    ('IRVAST', 'A vast space, 9 s. The heaviest of the five.',
     dict(decay=9, bright=6000, dark=800, size=60, early=16, attack=0.25,
          mix=0.4, predelay=30, lowcut=80, highcut=8000, width=1.4), 12, '128 1024 8192',
     'A convolution reverb: a vast, slow space, up to 12 s long.'),
]
NAMES = [f'S4T_{c[0]}' for c in CONV]


def external(tag):
    """The external's file name: each reverb has its own class name (two plugins with an external of the same name
    would share the one loaded first)."""
    return f's4t_{tag.lower()}~.pd_linux'


def conv_knobs(vals, decay_max):
    """The knobs, in s4t_conv_pd.c's order (its KN): (label, settings key, _torso_param fields). The curves spread
    the frequencies and times about evenly in ratio over the knob: e**curve about max/min. They stay a little under
    ln(max/min) where min isn't 0: the S-4 draws a knob it has no value for from 0, through the curve's inverse, and
    past ln(max/min) that is the log of a number below 0, which it draws as a full bar (Dark and HiCut were 5.3 and 3).

    The S-4 shows a fresh pick's knobs at their minimum (device/user-plugins/README.md), so a reverb that starts
    reversed (SWELL) has its Reverse run ON, OFF: its first position is then the sound it starts with. The patch makes
    that reverb's external with argument 1 (conv_patch), so the external reads the position that way: it gets the
    positions the S-4 sends, which its start hold needs to tell a fresh pick from a project's values."""
    k = [('Mix', 'mix', dict(min=0, max=1)),
         ('Decay', 'decay', dict(min=0.1, max=decay_max, unit='s', curve=3)),
         ('Pre', 'predelay', dict(min=0, max=250, unit='ms', curve=2)),
         ('Size', 'size', dict(min=0, max=200, unit='ms')),
         ('Bright', 'bright', dict(min=200, max=20000, unit='Hz', curve=4.6)),
         ('Dark', 'dark', dict(min=100, max=20000, unit='Hz', curve=5.29)),
         ('LoCut', 'lowcut', dict(min=20, max=1000, unit='Hz', curve=3.9)),
         ('HiCut', 'highcut', dict(min=1000, max=20000, unit='Hz', curve=2.99)),
         ('Width', 'width', dict(min=0, max=2)),
         ('Level', 'level', dict(min=-24, max=12, unit='dB')),
         ('Attack', 'attack', dict(min=0, max=2, unit='s', curve=3)),
         ('Early', 'early', dict(min=0, max=64, step=1)),
         ('Reverse', 'reverse', dict(states=['ON', 'OFF'] if reversed_first(vals) else ['OFF', 'ON']))]
    out = []
    for i, (label, key, f) in enumerate(k):
        v = vals.get(key, 0)
        v = 1 if v == 'on' else 0 if v == 'off' else v
        if key == 'reverse' and reversed_first(vals):
            v = 1 - v   # the knob's position: 0 is ON
        out.append((label, key, dict(index=i, **f, default=v)))
    return out


def reversed_first(vals):
    """Whether a reverb starts reversed, so that its Reverse knob runs ON, OFF."""
    return vals.get('reverse') == 'on'


def conv_patch(tag, about, knobs):
    """The patch (a pdpatch.Patch): the knobs declared to the S-4, each one's value sent to the external as "knob
    INDEX VALUE", and the external between adc~ and dac~ (with argument 1 when Reverse runs ON, OFF)."""
    from pdpatch import Patch
    p = Patch()
    p.text(f'S4T {tag}: {about} The reverb runs in s4t_{tag.lower()}~ (device/user-plugins/clap/s4t_conv_pd.c).')
    lb = p.obj('loadbang')
    p.declare('_torso_param', sum((p.control('param', label, **f) for label, _, f in knobs), []), lb)
    rev_first = any(f.get('states') == ['ON', 'OFF'] for _, _, f in knobs)
    adc, fx, dac = p.obj('adc~ 1 2'), p.obj(f's4t_{tag.lower()}~' + (' 1' if rev_first else '')), p.obj('dac~ 1 2')
    for ch in (0, 1):
        p.connect(adc, ch, fx, ch)
        p.connect(fx, ch, dac, ch)
    for label, _, f in knobs:
        r = p.obj(f'r {label}')
        p.connect(r, 0, p.msg(f'knob {f["index"]} $1'), 0)
        p.connect(len(p.items) - 1, 0, fx, 0)
    return p


def description(tag, about, knobs):
    """metadata.json's description, as the pack lists it."""
    return f'Convolution reverb. {about} ' + ', '.join(f'{i + 1} {k[0]}' for i, k in enumerate(knobs)) + '.'


def settings_doc(pd):
    """settings.txt's explanation, for the Pd form (pd) or the CLAP form."""
    knobs_line = '' if pd else (
        '#   knobs       auto: keep these values until a knob sends something other than 0 (S-4 OS 2.2.0 sends 0\n'
        '#               for every knob of a CLAP plugin), then follow the knobs; on: always; off: never\n')
    timing_tail = ('' if pd else '\n#               (this CLAP form then writes the log from the audio thread)')
    return f"""\
# Settings for this reverb. Edit them, then load the project again (or pick the plugin in a new slot) to hear the
# change. Lines are "key = value"; # starts a comment. The S-4 reads this file when it loads the plugin.
#
# The impulse response (IR), made when the plugin loads:
#   ir          synth, or a WAV file in this folder (16/24/32-bit or float, mono or stereo, up to 12 s)
#   decay       seconds for a made IR to fall 60 dB (0.05-12)
#   bright      Hz: how bright a made IR starts (200-20000)
#   dark        Hz: how bright it ends (100-20000)
#   size        ms over which the early reflections arrive (0-200)
#   early       how many early reflections (0-64)
#   attack      seconds for a made IR to swell in (0-6)
#   length      seconds of IR to keep; 0 keeps decay + attack (up to 12)
#   reverse     on: play a made IR backwards (a swell that stops)
#   seed        another number gives another IR of the same kind
#   normalize   on: set the IR's level so the wet signal is about as loud as the dry, 200 Hz-4 kHz
#   gain        dB on top of that (-40 to 24)
#
# The effect:
#   mix         0 dry, 0.5 dry and wet both at full level, 1 wet only
#   predelay    ms before the reverb starts (0-250)
#   lowcut      Hz, on the wet signal (20-1000)
#   highcut     Hz, on the wet signal (1000-20000)
#   width       0 mono, 1 as made, 2 wider
#   level       dB on the wet signal (-60 to 24), after the IR's own level
#
# The engine:
#   partitions  block sizes of the IR's stages, smallest first. The first is the delay the reverb adds (64 samples,
#               1.3 ms, taken out of the pre-delay). Bigger last blocks are lighter on a long IR. A single number
#               makes a plain uniform convolver: far heavier (a 2.8 s hall took 125% of an S-4 core that way).
#   input       mono: the reverb takes the sum of both sides (its output is still stereo), for about a fifth less
#               CPU; stereo: each side goes through its own IR
#   half        on: keep the spectra (the IR's and the input's) after the first stage as 16-bit floats: less memory
#               and CPU, with an error at least 56 dB under the wet signal; off: 32-bit
{knobs_line}#   log         on: write /tmp/<NAME>.log with the settings, what was built and how long it took, and the
#               knob values as they change (up to 1 MB)
#   timing      on: also time every audio call and log it every 10 s, then every minute (it costs a little CPU);
#               off: don't{timing_tail}
"""


PD_DOC = """\
#
# The knobs. The S-4 shows them: turn them on the S-4, move them with its modulators or with MIDI CCs (s4tools'
# Live page names them and sends them), and a project saves them. A fresh pick starts from the values in this file;
# a project that has stored other values starts from those.
#    1 Mix      mix                  8 HiCut    highcut
#    2 Decay    decay (a new IR)     9 Width    width
#    3 Pre      predelay            10 Level    level
#    4 Size     size (a new IR)     11 Attack   attack (a new IR)
#    5 Bright   bright (a new IR)   12 Early    early (a new IR)
#    6 Dark     dark (a new IR)     13 Reverse  reverse (a new IR)
#    7 LoCut    lowcut
# In the SPACE slot a MIDI CC reaches knobs 1-10 (CC 110-119 on the track's channel).
# "A new IR": turning the knob makes a new impulse response in the background (25-400 ms on the S-4), and the old one
# rings out what it holds while the new one takes over. A knob turned slowly gives a new IR about three times a
# second. These knobs change a made IR only: with ir = FILE.wav they do nothing.
#
# Your own IR or settings: s4tools' Install and the pack's updates replace this file. Copy the plugin's folder under
# a new name first (MY_HALL.torsoplugin, with its .pd and .glsl renamed to match: MY_HALL.pd, MY_HALL.glsl), put
# your WAV there and edit that folder's settings.txt. Your copy runs the same compiled part, and the S-4 loads it
# once for both: after an update of the pack, copy its new .pd_linux into your folder too.
"""


def conv_settings(tag, about, vals, parts, pd):
    """settings.txt for one reverb, in the Pd form (pd) or the CLAP form."""
    swell = ('# Here Reverse runs ON, OFF: this reverb starts reversed, and the S-4 shows a knob it has no stored value\n'
             '# for at its first position.\n') if pd and reversed_first(vals) else ''
    return (f'# S4T {tag}: {about}\n#\n' + settings_doc(pd) + (PD_DOC + swell if pd else '') + '\nir = synth\n' +
            ''.join(f'{k} = {v}\n' for k, v in vals.items()) +
            f'level = 0\npartitions = {parts}\ninput = mono\nhalf = on\n' + ('' if pd else 'knobs = auto\n') +
            ('log = off\n' if pd else 'log = on\n') + 'timing = off\n')
