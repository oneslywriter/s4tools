#!/usr/bin/env python3
"""Write the s4tools Pd plugins (each a <NAME>.torsoplugin folder) from Python, with pdpatch.py.

    python make_plugins.py [OUT_FOLDER]

writes the pack (the plugins below, and pack.json listing their knobs for s4tools) into plugins/ at the top of the
repository, and the test plugins into this folder; or all of them into OUT_FOLDER.

The effects (knob numbers as on the S-4; a knob from FX.param reads <Label>_values, left and right, and follows the
S-4's stereo modulation on each side, except VERB's Size and Damp and CLOUD's Feedback, which use only the left
value, as every knob of SYNTH, WAVE and FM does; one from FX.scalar reads <Label>, one value for both sides):

S4T_TREMOLO  1 Rate 1-20 Hz, 2 Depth, 3 Shape SINE/TRI/SQUARE, 4 Phase (the right channel's offset). A MIDI note
             on the track's channel restarts the cycle.
S4T_CRUSH    1 Bits 1-16, 2 Down (sample-rate divider 1-32), 3 Drive 0-24 dB, 4 Mix.
S4T_COMB     a tuned comb resonator. 1 Note 24-84, 2 Feedback, 3 Damp, 4 Mix. MIDI notes on the track's channel
             set the note, so it can be played.
S4T_FREEZE   repeats the last moment. 1 Length 20-1000 ms, 2 Decay, 3 Mix; action 1 (triangle) Freeze OFF/ON,
             and a held MIDI note freezes too.
S4T_TAPE     wow, flutter and saturation. 1 Wow, 2 Flutter, 3 Drive, 4 Tone, 5 Mix.
S4T_RING     a ring modulator. 1 Note 24-96, 2 Fine +-1 semitone, 3 Shape SINE/SQUARE, 4 Mix. MIDI notes set the note.
S4T_CHORUS   two swept delay voices per channel. 1 Rate, 2 Depth, 3 Width (the right channel's offset), 4 Mix.
S4T_SYNTH    for MATERIAL: a six-voice synth played from MIDI, 16 knobs (synth()).
S4T_IR*      the five convolution reverbs (ROOM, HALL, PLATE, SWELL, VAST): their patches and settings.txt come from
             reverbs.py, and their compiled part (s4t_<name>~.pd_linux) must already be in plugins/: build it
             with clap/build_clap.py, which then calls write_pack.

S4T_PROBE    tries the parts of the plugin format not tried yet (README.md): a stepped control with named states,
             step and curve, a "modes" list, two actions, two arrays in two forms, the transport (_playhead,
             playing), MIDI in, and a picture of its own (S4T_PROBE.glsl). It prints everything it gets to the
             app's log ("Pd: ..."). Sound: the input passes through; a MIDI note (or the Hit action) plays a sine.

Check one offline on the S-4 with pdtest.py (same libpd as the app) before loading it in the app.
"""
import hashlib
import json
import math
import os
import shutil
import sys

from pdpatch import Patch
from pictures import PICTURES, glsl as picture
import reverbs

HERE = os.path.dirname(os.path.abspath(__file__))

PROBE_GLSL = """uniform vec2 resolution;
uniform float amplitude;
uniform float energy;
uniform float time;

uniform float param1;
uniform float param2;
uniform float param3;
uniform float param4;
uniform float param5;
uniform float param6;
uniform float param7;
uniform float param8;
uniform float param9;
uniform float param10;
uniform float param11;
uniform float param12;
uniform float param13;
uniform float param14;
uniform float param15;
uniform float param16;

in vec2 uv;
out vec4 color;

// S4T PROBE: one bar per knob (param1-16), a line that moves with time, the background lit by amplitude.
void main() {
  float ps[16] = float[16](param1, param2, param3, param4, param5, param6, param7, param8,
                           param9, param10, param11, param12, param13, param14, param15, param16);
  int i = int(clamp(floor(uv.x * 16.0), 0.0, 15.0));
  float fx = fract(uv.x * 16.0);
  float y = 1.0 - uv.y;
  float bar = step(0.15, fx) * step(fx, 0.85) * step(y, clamp(ps[i], 0.02, 1.0));
  float scan = step(0.985, fract(y * 4.0 - time * 0.5));
  vec3 c = vec3(0.08 + 0.35 * clamp(amplitude, 0.0, 1.0));
  c = mix(c, vec3(1.0), bar);
  c = mix(c, vec3(0.6), scan * (1.0 - bar));
  color = vec4(c, 1.0);
}
"""


def printer(p, receiver, label=None):
    r = p.obj(f'r {receiver}')
    pr = p.obj(f'print {label or receiver}')
    p.connect(r, 0, pr, 0)
    return r


def probe():
    p = Patch()
    p.text('S4T PROBE: tries the rest of the S-4 plugin format and prints what it gets. device/user-plugins/README.md')
    lb = p.obj('loadbang')
    hello = p.msg('s4tools probe loaded')
    p.chain(lb, hello, p.obj('print S4TOOLS'))

    # Sound: the input passes through; a sine voice for MIDI notes and the Hit action.
    adc, dac = p.obj('adc~ 1 2'), p.obj('dac~ 1 2')
    p.connect(adc, 0, dac, 0)
    p.connect(adc, 1, dac, 1)
    osc, env, vca, gain = p.obj('osc~ 440'), p.obj('vline~'), p.obj('*~'), p.obj('*~ 0.3')
    p.connect(osc, 0, vca, 0)
    p.connect(env, 0, vca, 1)
    p.connect(vca, 0, gain, 0)
    p.connect(gain, 0, dac, 0)
    p.connect(gain, 0, dac, 1)

    # MIDI in: notes play the voice; notes, CCs and bends are printed.
    notein, mtof, vel = p.obj('notein'), p.obj('mtof'), p.obj('/ 127')
    ramp = p.msg('$1 15')
    p.connect(notein, 0, mtof, 0)
    p.connect(mtof, 0, osc, 0)
    p.connect(notein, 1, vel, 0)
    p.chain(vel, ramp, env)
    npk = p.obj('pack f f f')
    for i in range(3):
        p.connect(notein, i, npk, i)
    p.connect(npk, 0, p.obj('print note'), 0)
    ctl, cpk = p.obj('ctlin'), p.obj('pack f f f')
    for i in range(3):
        p.connect(ctl, i, cpk, i)
    p.connect(cpk, 0, p.obj('print cc'), 0)
    bend = p.obj('bendin')
    p.connect(bend, 0, p.obj('print bend'), 0)

    # Controls: three knobs. Rate as before plus a "modes" list; Shape with named states; Level with step and
    # curve. Level sets the voice's volume.
    params = (p.control('param', 'Rate', index=0, min=1, max=20, default=6, unit='Hz', modes=['SYNC', 'FREE'])
              + p.control('param', 'Shape', index=1, states=['SINE', 'SQUARE', 'SAW'], default='SAW')
              + p.control('param', 'Level', index=2, min=0, max=1, default=0.5, step=0.1, curve=2))
    p.declare('_torso_param', params, lb)
    for name in ('Rate', 'Shape', 'Level', 'Rate_mode', 'Rate_values', 'Shape_values', 'Shape_mode'):
        r = printer(p, name)
        if name == 'Level':
            p.connect(r, 0, gain, 1)

    # Actions: Freeze with two states, Hit with none. Hit plays a short blip.
    actions = (p.control('action', 'Freeze', index=0, states=['OFF', 'ON'], default=0)
               + p.control('action', 'Hit', index=1))
    p.declare('_torso_action', actions, lb)
    printer(p, 'Freeze')
    hit = printer(p, 'Hit')
    blip_f, blip_e = p.msg('880'), p.msg('1 5, 0 300 5')
    p.connect(hit, 0, blip_f, 0)
    p.connect(hit, 0, blip_e, 0)
    p.connect(blip_f, 0, osc, 0)
    p.connect(blip_e, 0, env, 0)

    # Arrays: two tables, offered to the app in two forms. s4t_steps is filled at load, so a save shows whether
    # the app keeps it (array_data).
    p.obj('table s4t_steps 16')
    p.obj('table s4t_wave 64')
    fill = p.msg('0 0.1 0.2 0.3 0.4 0.5 0.6 0.7 0.8 0.9 1 0.9 0.8 0.7 0.6 0.5')
    p.chain(lb, fill, p.obj('array set s4t_steps'))
    a1, a2 = p.msg('list s4t_steps'), p.msg('symbol s4t_wave')
    s_arr = p.obj('s _torso_array')
    for m in (a1, a2):
        p.connect(lb, 0, m, 0)
        p.connect(m, 0, s_arr, 0)

    # What the app sends: the track, the transport, the GUI. _playhead may come every audio block, so only one
    # message in 300 is printed.
    printer(p, '_torso_track', 'track')
    printer(p, 'playing')
    printer(p, '_torso_gui', 'gui')
    ph, tab = p.obj('r _playhead'), p.obj('t a b')
    cnt, inc, mod, sel = p.obj('f'), p.obj('+ 1'), p.obj('mod 300'), p.obj('sel 0')
    keep, pr = p.obj('list'), p.obj('print playhead')
    p.connect(ph, 0, tab, 0)
    p.connect(tab, 1, cnt, 0)
    p.connect(cnt, 0, inc, 0)
    p.connect(inc, 0, cnt, 1)
    p.chain(cnt, mod, sel, keep, pr)
    p.connect(tab, 0, keep, 1)
    return p


# ---------------------------------------------------------------- the effects
class FX:
    """Scaffolding for a stereo effect: loadbang, adc~/dac~, controls declared to the S-4 and given a starting
    value, MIDI in. param() returns an [unpack f f] whose outlets 0 and 1 give the left and right values.

    A plugin picked from the S-4's PATCH BROWSER gets every knob at its minimum (2026-12-06: FM came up with
    Level 0, silent), not the defaults it declares. So every knob passes through a gate: the values that arrive in
    the first 50 ms after the first one are held, and if every one of them is at its knob's minimum or 0 (a fresh
    pick, a pick saved untouched and loaded again, or a swap: each sends every knob its minimum, or 0 where the
    range crosses 0, measured 2026-12-16) they are dropped and the plugin keeps its own starting values; otherwise
    (a project's stored values) they are applied. After that, values pass straight through. The S-4's screen still
    shows the minimum until a knob is turned. The cost: stored values that are all at their minimum or 0 are
    dropped too (plugins/README.md, known issues). The patch reads a knob from $0-k-<receiver> (inner()), so its
    own sends (a MIDI note setting Note, say) skip the gate."""

    def __init__(self, title):
        self.p = Patch()
        self.p.text(title)
        self.lb = self.p.obj('loadbang')
        self.adc = self.p.obj('adc~ 1 2')
        self.dac = self.p.obj('dac~ 1 2')
        self.params, self.actions = [], []
        self._notein = None
        self._gate_built = False

    @staticmethod
    def inner(receiver):
        """Where the patch reads a knob's values (after the gate): send here to set a knob from inside."""
        return f'$0-k-{receiver}'

    def _gate(self):
        """The shared part of the knob gate (see the class): a 50 ms window from the first value the S-4 sends,
        a flag set by any value above its knob's minimum and not 0 (the test in _gated), then: stop holding, apply
        the held values if the flag is set, let values through."""
        if self._gate_built:
            return
        self._gate_built = True
        p = self.p
        once, close = p.obj('spigot 1'), p.msg('0')
        p.connect(p.obj('r $0-any'), 0, once, 0)
        tb = chainobj(p, once, 0, 't b b')
        p.connect(tb, 1, close, 0)
        p.connect(close, 0, once, 1)
        dl = p.obj('delay 50')
        p.connect(tb, 0, dl, 0)
        flag, one = p.obj('f 0'), p.msg('1')
        p.connect(p.obj('r $0-above'), 0, one, 0)
        p.connect(one, 0, flag, 1)
        dec = chainobj(p, dl, 0, 't b b b')
        stop, go = p.msg('0'), p.msg('1')
        p.connect(stop, 0, p.obj('s $0-hold'), 0)
        p.connect(go, 0, p.obj('s $0-pass'), 0)
        p.connect(dec, 2, stop, 0)
        p.connect(dec, 1, flag, 0)
        p.connect(chainobj(p, flag, 0, 'sel 1'), 0, p.obj('s $0-release'), 0)
        p.connect(dec, 0, go, 0)

    @staticmethod
    def _snap(fields):
        """An [expr] that rounds a stepped knob to its steps, a stepped choice to one of its states; None for a
        smooth knob. A CC or one of the S-4's modulators gives a plugin any value in between: CC 64 on a choice of
        three arrived as 1.00787, CC 6 on a 0-1 knob with step 0.1 as 0.047 (measured 2026-12-07). A choice is
        rounded down, as the S-4's screen shows it (CC 64 on a choice of twelve, 5.54, shows state 5: 2026-12-20),
        with 0.001 to spare for a value a hair under its state; until 2026-12-20 it went to the nearest state, so
        the upper half of each step played the state above the one on the screen. A `step` knob goes to the nearest
        step: the screen shows one only as a bar, drawn at the value itself (2026-12-21)."""
        if 'states' in fields:
            e = f'min(max(floor($f1 + 0.001), 0), {len(fields["states"]) - 1})'
        elif fields.get('step'):
            lo, hi, st = fields.get('min', 0), fields.get('max', 1), fields['step']
            e = f'min(max({lo:g} + floor(($f1 - {lo:g}) / {st:g} + 0.5) * {st:g}, {lo:g}), {hi:g})'
        else:
            return None
        return 'expr ' + e.replace(',', ' \\,')

    def _gated(self, receiver, init, minimum, maximum, stereo, fields=None):
        """The S-4's messages to `receiver` (rounded to the knob's steps, if it has any) through the gate to
        inner(receiver); returns [r inner(receiver)]. A value counts as set only if it is above the minimum and
        not 0: a pick saved untouched stores every knob as 0, Octave (minimum -2) included (2026-12-06). A value at
        the knob's default counts: no pick sends one (2026-12-16), so a project that stores Mix 0 and every other
        knob at its default (as Build does) plays as stored."""
        p = self.p
        init_text = f'{init} {init}' if stereo else str(init)
        self._gate()
        inner = self.inner(receiver)
        eps = (maximum - minimum) * 1e-4 if maximum > minimum else 1e-4
        src = p.obj(f'r {receiver}')
        snap = self._snap(fields or {})
        if snap and stereo:  # "left right": each side rounded, then the pair again
            u0, pk = p.obj('unpack f f'), p.obj('pack f f')
            p.connect(src, 0, u0, 0)
            p.connect(chainobj(p, u0, 1, snap), 0, pk, 1)
            p.connect(chainobj(p, u0, 0, snap), 0, pk, 0)
            src = pk
        elif snap:
            src = chainobj(p, src, 0, snap)
        t = chainobj(p, src, 0, 't a a a b')
        p.connect(t, 3, p.obj('s $0-any'), 0)
        u = p.obj('unpack f f')
        p.connect(t, 2, u, 0)
        for side in (0, 1) if stereo else (0,):
            test = f'expr $f1 > {minimum + eps:g} && abs($f1) > {eps:g}'
            p.connect(chainobj(p, u, side, test, 'sel 1'), 0, p.obj('s $0-above'), 0)
        hold, held = p.obj('spigot 1'), p.msg(init_text)
        p.connect(p.obj('r $0-hold'), 0, hold, 1)
        p.connect(t, 1, hold, 0)
        setm = p.msg('set $1 $2' if stereo else 'set $1')
        p.connect(hold, 0, setm, 0)
        p.connect(setm, 0, held, 0)
        p.connect(p.obj('r $0-release'), 0, held, 0)
        out = p.obj(f's {inner}')
        p.connect(held, 0, out, 0)
        through = p.obj('spigot 0')
        p.connect(p.obj('r $0-pass'), 0, through, 1)
        p.connect(t, 0, through, 0)
        p.connect(through, 0, out, 0)
        start = p.msg(init_text)
        p.connect(self.lb, 0, start, 0)
        p.connect(start, 0, out, 0)
        return p.obj(f'r {inner}')

    @staticmethod
    def _range(fields):
        if 'states' in fields:
            return 0, len(fields['states']) - 1
        return fields.get('min', 0), fields.get('max', 1)

    def param(self, label, init, **fields):
        self.params += self.p.control('param', label, **fields)
        r, u = self._gated(f'{label}_values', init, *self._range(fields), True, fields), self.p.obj('unpack f f')
        self.p.connect(r, 0, u, 0)
        return u

    def scalar(self, label, init, **fields):
        """A control used as one value for both channels (a stepped choice, a phase): its [r] (after the gate)."""
        self.params += self.p.control('param', label, **fields)
        return self._gated(label, init, *self._range(fields), False, fields)

    def action(self, label, **fields):
        self.actions += self.p.control('action', label, **fields)
        return self.p.obj(f'r {label}')

    def notein(self):
        if self._notein is None:
            self._notein = self.p.obj('notein')
        return self._notein

    def smooth(self, src, outlet, ms=20):
        """A control value as a signal, ramped over ms."""
        m, line = self.p.msg(f'$1 {ms}'), self.p.obj('line~')
        self.p.connect(src, outlet, m, 0)
        self.p.connect(m, 0, line, 0)
        return line

    def inverse(self, sig):
        """1 - sig, as a signal."""
        a, b = self.p.obj('*~ -1'), self.p.obj('+~ 1')
        self.p.chain(sig, a, b)
        return b

    MIX_LAWS = {  # (wet gain, dry gain) for a Mix of $f1, 0 to 1
        'linear': None,  # wet * mix + dry * (1 - mix): for a wet sound that is the dry one changed (CRUSH, TAPE)
        # the dry sound stays whole up to Mix 0.5 while the wet comes up to full, then the dry fades: for a wet
        # sound added to the dry one (a reverb, a delay: VERB, DELAY), so Mix never makes the track quieter. The
        # same law as the IR reverbs (cfx_set_mix in clap/conv_engine.h).
        'dryfull': ('min(1, 2 * $f1)', 'min(1, 2 - 2 * $f1)'),
        # equal power: sin and cos of Mix x 90 degrees, for a wet sound uncorrelated with the dry (CHORUS's
        # voices, SHIFT's other pitch, CLOUD's grains). Not a ring modulator: its wet is the dry times the carrier,
        # so their peaks add (ring() has a law of its own, as COMB and FREEZE do). The effects on 'dryfull' or
        # 'power' write the mix out themselves with these expressions, to put a soft limit on the sum.
        'power': ('sin($f1 * 1.570796)', 'cos($f1 * 1.570796)'),
    }

    def mix_out(self, c, dry_src, dry_outlet, wet, mix, law='linear'):
        """dry and wet into dac~ channel c by Mix, with one of MIX_LAWS. mix is an [unpack f f]."""
        p = self.p
        if self.MIX_LAWS[law] is None:  # objects and wires in the same order as before the laws: the same patch
            g = self.smooth(mix, c)
            w, d, s = p.obj('*~'), p.obj('*~'), p.obj('+~')
            p.connect(wet, 0, w, 0)
            p.connect(g, 0, w, 1)
            p.connect(dry_src, dry_outlet, d, 0)
            p.connect(self.inverse(g), 0, d, 1)
        else:
            gw_e, gd_e = self.MIX_LAWS[law]
            t = chainobj(p, mix, c, 't f f')
            g = self.smooth(chainobj(p, t, 1, 'expr ' + gw_e.replace(',', ' \\,')), 0)
            gd = self.smooth(chainobj(p, t, 0, 'expr ' + gd_e.replace(',', ' \\,')), 0)
            w, d, s = p.obj('*~'), p.obj('*~'), p.obj('+~')
            p.connect(wet, 0, w, 0)
            p.connect(g, 0, w, 1)
            p.connect(dry_src, dry_outlet, d, 0)
            p.connect(gd, 0, d, 1)
        p.connect(w, 0, s, 0)
        p.connect(d, 0, s, 1)
        p.connect(s, 0, self.dac, c)

    def finish(self):
        if self.params:
            self.p.declare('_torso_param', self.params, self.lb)
        if self.actions:
            self.p.declare('_torso_action', self.actions, self.lb)
        return self.p


def chainobj(p, src, outlet, *texts):
    """Objects in a line after src's outlet; returns the last."""
    prev, out = src, outlet
    for t in texts:
        o = p.obj(t)
        p.connect(prev, out, o, 0)
        prev, out = o, 0
    return prev


class Voice:
    """A part of a patch that computes only while it sounds: a subpatch [pd name] with [switch~], which starts off.
    on(obj, outlet) takes a bang that switches it on (and cancels a pending off); off_in(obj, outlet) takes a time
    in ms after which it switches off, so send it the length of the sound. Pd skips a switched-off subpatch, so an
    idle voice costs nothing (2026-12-05: in LAB3 the idle voices of DRUM and FM took 3-4% of a core each).

    Inside, .q is the subpatch. ctl(obj) and sig(obj) bring a parent object's control or signal output in: one
    [s]/[s~] in the parent per source (shared by every voice, through `bus`), one [r]/[r~] in each voice. out(sig)
    sends the sound to [throw~ $0-L] and [throw~ $0-R] (or one side); the parent has the [catch~]es."""

    def __init__(self, p, name, bus):
        self.p, self.bus, self.got = p, bus, {}
        self.q = q = p.sub(name)
        sw, off = q.obj('switch~'), q.msg('0')
        q.connect(q.obj('loadbang'), 0, off, 0)
        q.connect(off, 0, sw, 0)
        self.dl = q.obj('delay')
        q.connect(self.dl, 0, off, 0)
        self.on_t = q.obj('t b b')
        on, stop = q.msg('1'), q.msg('stop')
        q.connect(self.on_t, 1, stop, 0)  # first: cancel a pending off
        q.connect(stop, 0, self.dl, 0)
        q.connect(self.on_t, 0, on, 0)
        q.connect(on, 0, sw, 0)

    def on(self, obj, outlet=0):
        self.q.connect(obj, outlet, self.on_t, 0)

    def off_in(self, obj, outlet=0):
        self.q.connect(obj, outlet, self.dl, 0)  # a float sets the delay's time and starts it

    def _get(self, kind, obj, outlet):
        key = (kind, obj, outlet)
        if key not in self.bus:
            name = f'$0-{kind}{obj}-{outlet}'
            self.p.connect(obj, outlet, self.p.obj(f'{"s" if kind == "c" else "s~"} {name}'), 0)
            self.bus[key] = name
        if key not in self.got:
            self.got[key] = self.q.obj(f'{"r" if kind == "c" else "r~"} {self.bus[key]}')
        return self.got[key]

    def ctl(self, obj, outlet=0):
        return self._get('c', obj, outlet)

    def sig(self, obj, outlet=0):
        return self._get('s', obj, outlet)

    def out(self, sig, outlet=0, sides='LR'):
        for side in sides:
            self.q.connect(sig, outlet, self.q.obj(f'throw~ $0-{side}'), 0)


def catch_lr(p):
    """The [catch~ $0-L] and [catch~ $0-R] that Voice.out() throws to."""
    return p.obj('catch~ $0-L'), p.obj('catch~ $0-R')


def tremolo():
    fx = FX('S4T TREMOLO: 1 Rate, 2 Depth, 3 Shape, 4 Phase (right channel). A MIDI note restarts the cycle.')
    p = fx.p
    rate = fx.param('Rate', 6, index=0, min=1, max=20, default=6, unit='Hz')
    depth = fx.param('Depth', 1, index=1, min=0, max=1, default=1)
    shape = fx.scalar('Shape', 0, index=2, states=['SINE', 'TRI', 'SQUARE'], default=0)
    phase = fx.scalar('Phase', 0, index=3, min=0, max=1, default=0)
    t = p.obj('t f f f')
    p.connect(shape, 0, t, 0)
    eqs = [p.obj(f'== {k}') for k in range(3)]
    for k in range(3):
        p.connect(t, k, eqs[k], 0)
    restart = chainobj(p, fx.notein(), 0, 'stripnote')
    p.connect(fx.notein(), 1, restart, 1)
    zero = p.msg('0')
    p.connect(restart, 0, zero, 0)
    for c in (0, 1):
        ph = p.obj('phasor~')
        p.connect(rate, c, ph, 0)
        p.connect(zero, 0, ph, 1)
        pos = ph
        if c == 1:
            off = p.obj('+~')
            p.connect(ph, 0, off, 0)
            p.connect(fx.smooth(phase, 0), 0, off, 1)
            pos = chainobj(p, off, 0, 'wrap~')
        cos = chainobj(p, pos, 0, 'cos~')
        sine = chainobj(p, cos, 0, '*~ -0.5', '+~ 0.5')
        # each shape is the cut, 0 (full volume) at phase 0 and on a note's restart, 1 half a cycle on
        tri = chainobj(p, pos, 0, '-~ 0.5', 'abs~', '*~ -2', '+~ 1')
        # edges 1% of a cycle (1.8 ms at 6 Hz): a steeper square clicks on every edge
        sq = chainobj(p, cos, 0, '*~ -30', 'clip~ -1 1', '*~ 0.5', '+~ 0.5')
        gains = []
        for k, src in enumerate((sine, tri, sq)):
            g = p.obj('*~ 0')
            p.connect(src, 0, g, 0)
            p.connect(eqs[k], 0, g, 1)
            gains.append(g)
        s1, s2 = p.obj('+~'), p.obj('+~')
        p.connect(gains[0], 0, s1, 0)
        p.connect(gains[1], 0, s1, 1)
        p.connect(s1, 0, s2, 0)
        p.connect(gains[2], 0, s2, 1)
        dep = p.obj('*~')
        p.connect(s2, 0, dep, 0)
        p.connect(fx.smooth(depth, c), 0, dep, 1)
        vca = p.obj('*~')
        p.connect(fx.adc, c, vca, 0)
        p.connect(fx.inverse(dep), 0, vca, 1)
        p.connect(vca, 0, fx.dac, c)
    return fx.finish()




def crush():
    fx = FX('S4T CRUSH: 1 Bits, 2 Down (sample-rate divider), 3 Drive, 4 Mix.')
    p = fx.p
    bits = fx.param('Bits', 8, index=0, min=1, max=16, default=8, step=1)
    down = fx.param('Down', 1, index=1, min=1, max=32, default=1, step=1, unit='x')
    drive = fx.param('Drive', 0, index=2, min=0, max=24, default=0, unit='dB')
    mix = fx.param('Mix', 1, index=3, min=0, max=1, default=1)
    for c in (0, 1):
        dg = p.obj('*~ 0')
        p.connect(fx.adc, c, dg, 0)
        p.connect(chainobj(p, drive, c, '* 0.115129', 'exp'), 0, dg, 1)  # dB to gain
        d = chainobj(p, dg, 0, 'clip~ -1 1')
        # the step: 2^(1-bits) (2^(bits-1) levels each side), but never coarser than 1.5 times the sound's mean
        # level (nor finer than 2^-10), so few bits crush a quiet sound instead of rounding all of it to silence.
        # Not 2: a square's mean is its level, so at 2 it would sit on the rounding edge and drop out as it decays
        step = chainobj(p, d, 0, 'abs~', 'lop~ 20', '*~ 1.5', 'clip~ 0.000977 1')
        tb = chainobj(p, bits, c, '- 1', '* -0.693147', 'exp', 't f f')
        p.connect(tb, 0, step, 2)
        p.connect(chainobj(p, tb, 1, 'min 0.000977'), 0, step, 1)  # from 11 bits, just 2^(1-bits)
        q, iq = p.obj('/~'), p.obj('*~')
        p.connect(d, 0, q, 0)
        p.connect(step, 0, q, 1)
        half = chainobj(p, q, 0, '+~ 0.5')
        wr, fl = p.obj('wrap~'), p.obj('-~')  # floor(x + 0.5) = (x + 0.5) - wrap(x + 0.5)
        p.connect(half, 0, wr, 0)
        p.connect(half, 0, fl, 0)
        p.connect(wr, 0, fl, 1)
        p.connect(fl, 0, iq, 0)
        p.connect(step, 0, iq, 1)
        sh = p.obj('samphold~')
        p.connect(chainobj(p, iq, 0, 'clip~ -1 1'), 0, sh, 0)  # a step under 2^(1-bits) can round past 1
        sw, div = p.obj('swap 47952'), p.obj('/')  # just under 48 kHz, so Down 1 still samples every sample
        p.connect(chainobj(p, down, c, 'max 1'), 0, sw, 0)
        p.connect(sw, 0, div, 0)
        p.connect(sw, 1, div, 1)
        p.connect(chainobj(p, div, 0, 'phasor~'), 0, sh, 1)
        comp = p.obj('*~ 1')  # 1/sqrt(drive gain), so Drive mostly changes the colour, not the level
        p.connect(sh, 0, comp, 0)
        p.connect(chainobj(p, drive, c, '* -0.0575646', 'exp'), 0, comp, 1)
        fx.mix_out(c, fx.adc, c, comp, mix)
    return fx.finish()




def comb():
    fx = FX('S4T COMB: a tuned comb resonator. 1 Note, 2 Feedback, 3 Damp, 4 Mix. MIDI notes set the note.')
    p = fx.p
    note = fx.param('Note', 48, index=0, min=24, max=84, default=48, step=1)
    fb = fx.param('Feedback', 0.9, index=1, min=0, max=0.98, default=0.9)
    damp = fx.param('Damp', 0.3, index=2, min=0, max=1, default=0.3)
    mix = fx.param('Mix', 0.5, index=3, min=0, max=1, default=0.5)
    strip = p.obj('stripnote')
    p.connect(fx.notein(), 0, strip, 0)
    p.connect(fx.notein(), 1, strip, 1)
    m = p.msg('$1 $1')
    p.connect(strip, 0, m, 0)
    p.connect(m, 0, p.obj('s ' + FX.inner('Note_values')), 0)

    def knee(src, t):
        """src as it is up to +-t, then t + (1 - t) e / (1 - t + |e|) for the e beyond: a soft limit, never past 1."""
        lin, e, out = p.obj(f'clip~ -{t:g} {t:g}'), p.obj('-~'), p.obj('+~')
        p.connect(src, 0, lin, 0)
        p.connect(src, 0, e, 0)
        p.connect(lin, 0, e, 1)
        q = p.obj('/~')
        p.connect(e, 0, q, 0)
        p.connect(chainobj(p, e, 0, 'abs~', f'+~ {1 - t:g}'), 0, q, 1)
        p.connect(lin, 0, out, 0)
        p.connect(chainobj(p, q, 0, f'*~ {1 - t:g}'), 0, out, 1)
        return out

    for c, line in ((0, '$0-combL'), (1, '$0-combR')):
        sw, div = p.obj('swap 1000'), p.obj('/')
        p.connect(chainobj(p, note, c, 'mtof', 'max 1'), 0, sw, 0)
        p.connect(sw, 0, div, 0)
        p.connect(sw, 1, div, 1)
        ms = chainobj(p, div, 0, 'max 1.5')  # Pd's delay feedback can't be shorter than one 64-sample block
        rd = chainobj(p, fx.smooth(ms, 0, 15), 0, f'delread4~ {line}')
        lop = p.obj('lop~ 5000')
        p.connect(rd, 0, lop, 0)
        p.connect(chainobj(p, damp, c, '* -17800', '+ 18000'), 0, lop, 1)
        fbg, wet = p.obj('*~ 0'), p.obj('*~')
        p.connect(lop, 0, fbg, 0)
        p.connect(lop, 0, wet, 0)
        tf = chainobj(p, fb, c, 'clip 0 0.98', 't f f')
        p.connect(tf, 0, fbg, 1)
        add = p.obj('+~')
        p.connect(fx.adc, c, add, 0)
        p.connect(fbg, 0, add, 1)
        p.connect(add, 0, p.obj(f'delwrite~ {line} 200'), 0)
        # The wet, 1.5 (1 - fb) z^-D / (1 - fb z^-D), rings at 1.5 on the note's harmonics but passes broadband sound
        # at k = 1.5 sqrt((1 - fb) / (1 + fb)) (-9.3 dB at 0.9: a comb's mean power gain is 1 / (1 - fb^2)), so with
        # a linear Mix the track was 6 dB down at Mix 0.5 and 10-15 dB at Mix 1. Dry and wet now get the same make-up
        # c = 1 / sqrt((1 - Mix)^2 + (Mix k)^2): the old balance at every Mix, at the input's level, and at Mix 1 the
        # comb normalised by power. Each gain is ramped as one value (dry c (1 - Mix), wet 1.5 (1 - fb) c), so a jump
        # of Mix or Feedback can't swell the dry, or read the ringing loop at a new scale before c catches up.
        n = '(1 - $f1) * (1 - $f1) + $f1 * $f1 * 2.25 * (1 - $f2) / (1 + $f2)'
        gains = calc(p, [(mix, c), (tf, 1)], f'(1 - $f1) / sqrt({n})', f'1.5 * (1 - $f2) / sqrt({n})')
        p.connect(fx.smooth(gains, 1), 0, wet, 1)
        dry, wl, s = p.obj('*~'), p.obj('*~'), p.obj('+~')
        p.connect(fx.adc, c, dry, 0)
        p.connect(fx.smooth(gains, 0), 0, dry, 1)
        # On its harmonics the comb now sits sqrt((1 + fb) / (1 - fb)) over that level (+12.8 dB at 0.9, +20 dB at
        # 0.98), and in-key sound at a high Mix adds dry and wet in phase: a soft limit on the wet from 0.5, and one
        # on the sum from 0.9. Below -0.9 dBFS the sum passes as it is, so Mix 0 is the dry sound.
        p.connect(knee(wet, 0.5), 0, wl, 0)
        p.connect(fx.smooth(mix, c), 0, wl, 1)
        p.connect(wl, 0, s, 0)
        p.connect(dry, 0, s, 1)
        p.connect(knee(s, 0.9), 0, fx.dac, c)
    return fx.finish()




def freeze():
    fx = FX('S4T FREEZE: repeats the last moment. 1 Length, 2 Decay, 3 Mix. Action 1 Freeze; a held MIDI note too.')
    p = fx.p
    length = fx.param('Length', 250, index=0, min=20, max=1000, default=250, unit='ms')
    decay = fx.param('Decay', 1, index=1, min=0.5, max=1, default=1)
    mix = fx.param('Mix', 1, index=2, min=0, max=1, default=1)
    act = fx.action('Freeze', index=0, states=['OFF', 'ON'], default=0)
    fm = p.msg('$1 10')
    p.connect(act, 0, fm, 0)
    p.connect(chainobj(p, fx.notein(), 1, '> 0'), 0, fm, 0)
    f = p.obj('line~')
    p.connect(fm, 0, f, 0)
    nf = fx.inverse(f)
    for c, line in ((0, '$0-frzL'), (1, '$0-frzR')):
        # Length in whole samples (48 kHz): a held loop goes through delread4~ once a turn, and between samples its
        # interpolation takes some highs each turn (251.3 ms: 4-12 kHz 4 dB down after 10 s, 12-20 kHz 50 dB)
        whole = chainobj(p, length, c, 'expr floor($f1 * 48 + 0.5) / 48')
        loop = chainobj(p, fx.smooth(whole, 0, 30), 0, f'delread4~ {line}')
        a, d, b, w = p.obj('*~'), p.obj('*~ 0'), p.obj('*~'), p.obj('+~')
        p.connect(fx.adc, c, a, 0)
        p.connect(nf, 0, a, 1)
        p.connect(loop, 0, d, 0)
        p.connect(decay, c, d, 1)
        p.connect(d, 0, b, 0)
        p.connect(f, 0, b, 1)
        p.connect(a, 0, w, 0)
        p.connect(b, 0, w, 1)
        p.connect(w, 0, p.obj(f'delwrite~ {line} 1100'), 0)
        # Mix while frozen: the loop at Mix^0.75, the input at (1 - Mix)^0.75, each 0.59 at Mix 0.5: between a
        # crossfade (3 dB down at 0.5 when the loop and the input differ) and equal power (3 dB up when they match,
        # as a Length in time with the music puts the loop's beats on the input's). Mix 1 and 0 are as before.
        t = chainobj(p, mix, c, 't f f')
        gw = fx.smooth(chainobj(p, t, 1, 'expr ' + 'pow(min(max($f1, 0), 1), 0.75)'.replace(',', ' \\,')), 0)
        gd = fx.smooth(chainobj(p, t, 0, 'expr ' + '1 - pow(1 - min(max($f1, 0), 1), 0.75)'.replace(',', ' \\,')), 0)
        g, gi = p.obj('*~'), p.obj('*~')  # frozen x the loop's gain; frozen x what the input gives up
        p.connect(f, 0, g, 0)
        p.connect(gw, 0, g, 1)
        p.connect(f, 0, gi, 0)
        p.connect(gd, 0, gi, 1)
        o1, o2, s = p.obj('*~'), p.obj('*~'), p.obj('+~')
        p.connect(fx.adc, c, o1, 0)
        p.connect(fx.inverse(gi), 0, o1, 1)
        p.connect(loop, 0, o2, 0)
        p.connect(g, 0, o2, 1)
        p.connect(o1, 0, s, 0)
        p.connect(o2, 0, s, 1)
        p.connect(s, 0, fx.dac, c)
    return fx.finish()




def tape():
    fx = FX('S4T TAPE: wow, flutter and saturation. 1 Wow, 2 Flutter, 3 Drive, 4 Tone, 5 Mix.')
    p = fx.p
    wow = fx.param('Wow', 0.3, index=0, min=0, max=1, default=0.3)
    flut = fx.param('Flutter', 0.2, index=1, min=0, max=1, default=0.2)
    drive = fx.param('Drive', 0.3, index=2, min=0, max=1, default=0.3)
    tone = fx.param('Tone', 0.7, index=3, min=0, max=1, default=0.7)
    mix = fx.param('Mix', 1, index=4, min=0, max=1, default=1)
    for c, line in ((0, '$0-tapeL'), (1, '$0-tapeR')):
        p.connect(fx.adc, c, p.obj(f'delwrite~ {line} 100'), 0)
        w, fl, s1 = p.obj('*~ 0'), p.obj('*~ 0'), p.obj('+~')
        p.connect(p.obj(f'osc~ {0.5 + 0.07 * c}'), 0, w, 0)
        p.connect(chainobj(p, wow, c, '* 4'), 0, w, 1)  # up to 4 ms of slow drift
        p.connect(p.obj(f'osc~ {6.8 + 0.5 * c}'), 0, fl, 0)
        p.connect(chainobj(p, flut, c, '* 0.35'), 0, fl, 1)
        p.connect(w, 0, s1, 0)
        p.connect(fl, 0, s1, 1)
        rd = chainobj(p, s1, 0, '+~ 8', f'delread4~ {line}')
        g, comp = p.obj('*~ 0'), p.obj('*~ 0')
        p.connect(rd, 0, g, 0)
        td = chainobj(p, drive, c, '* 7', '+ 1', 't f f')
        p.connect(td, 0, g, 1)
        sw, div = p.obj('swap 1'), p.obj('/')
        p.connect(chainobj(p, td, 1, 'sqrt'), 0, sw, 0)
        p.connect(sw, 0, div, 0)
        p.connect(sw, 1, div, 1)
        p.connect(div, 0, comp, 1)
        den, sat = chainobj(p, g, 0, 'abs~', '+~ 1'), p.obj('/~')  # x / (1 + |x|)
        p.connect(g, 0, sat, 0)
        p.connect(den, 0, sat, 1)
        p.connect(sat, 0, comp, 0)
        lop, lop2 = p.obj('lop~ 7000'), p.obj('lop~ 7000')  # two poles, 700 Hz to 18 kHz on an even scale
        p.chain(comp, lop, lop2)
        hz = chainobj(p, tone, c, '* 3.258', 'exp', '* 700')
        p.connect(hz, 0, lop, 1)
        p.connect(hz, 0, lop2, 1)
        # the dry from the same tape at the wet's 8 ms centre, so a Mix in between blends two copies only the wow
        # and flutter apart; the plain input against the wet 8 ms late combed the low end (notches at 62.5 Hz,
        # 187 Hz, ...: at Mix 0.5 the test music 6 dB down, a 55 Hz tone 11 dB). Mix 0 is 8 ms late too, as Mix 1 is.
        fx.mix_out(c, p.obj(f'delread~ {line} 8'), 0, lop2, mix)
    return fx.finish()



def ring():
    fx = FX('S4T RING: ring modulator, playable from MIDI. 1 Note, 2 Fine, 3 Shape, 4 Mix. MIDI notes set the note.')
    p = fx.p
    note = fx.param('Note', 60, index=0, min=24, max=96, default=60, step=1)
    fine = fx.param('Fine', 0, index=1, min=-1, max=1, default=0, unit='st')
    shape = fx.scalar('Shape', 0, index=2, states=['SINE', 'SQUARE'], default=0)
    mix = fx.param('Mix', 1, index=3, min=0, max=1, default=1)
    strip = p.obj('stripnote')
    p.connect(fx.notein(), 0, strip, 0)
    p.connect(fx.notein(), 1, strip, 1)
    m = p.msg('$1 $1')
    p.connect(strip, 0, m, 0)
    p.connect(m, 0, p.obj('s ' + FX.inner('Note_values')), 0)
    # A sine carrier of peak 1 halves the power (-3 dB, measured; the square's keeps it). At a peak of 1.35 the
    # sine loses 0.4 dB, and the sound peaks at most 1.35 times (+2.6 dB) the input: -0.5 dBFS from -3 dBFS.
    sine_peak = 1.35
    t = p.obj('t f f')
    p.connect(shape, 0, t, 0)
    is_sq = chainobj(p, t, 0, '== 1')
    is_sine = chainobj(p, t, 1, '== 0', f'* {sine_peak}')
    for c in (0, 1):
        pitch = p.obj('+~')
        p.connect(fx.smooth(note, c, 10), 0, pitch, 0)
        p.connect(fx.smooth(fine, c, 20), 0, pitch, 1)
        osc = chainobj(p, pitch, 0, 'mtof~', 'osc~')
        sq = chainobj(p, osc, 0, '*~ 1000', 'clip~ -1 1')
        gs, gq, car = p.obj('*~ 0'), p.obj('*~ 0'), p.obj('+~')
        p.connect(osc, 0, gs, 0)
        p.connect(is_sine, 0, gs, 1)
        p.connect(sq, 0, gq, 0)
        p.connect(is_sq, 0, gq, 1)
        p.connect(gs, 0, car, 0)
        p.connect(gq, 0, car, 1)
        # Mix: in x (dry + wet x carrier), wet = Mix, dry = min(1, sine_peak (1 - Mix)). The wet is the dry times
        # the carrier, so at the carrier's peaks the two add: the dry stays whole (to Mix 0.26) only while they
        # can't peak above the wet alone, then falls. The level dips 2.3 dB at most on the way (Mix 2/3); the
        # linear crossfade dipped 4.9 dB, and equal power would peak 4.5 dB over the input.
        dry = expr(p, f'min(1, {sine_peak} * (1 - $f1))')
        p.connect(mix, c, dry, 0)
        wc, gain, out = p.obj('*~'), p.obj('+~'), p.obj('*~')
        p.connect(car, 0, wc, 0)
        p.connect(fx.smooth(mix, c), 0, wc, 1)
        p.connect(wc, 0, gain, 0)
        p.connect(fx.smooth(dry, 0), 0, gain, 1)
        p.connect(fx.adc, c, out, 0)
        p.connect(gain, 0, out, 1)
        p.connect(soft_knee(p, out, 0.9), 0, fx.dac, c)  # up to 1.35 x the input: a soft limit from -0.9 dBFS
    return fx.finish()




def chorus():
    """Two delay voices per channel, swept by a slow sine, the right channel's sweep offset by Width. Below about
    150 Hz the sound passes dry at every Mix (a one-pole split, hip~ 150 and its complement): the two voices' delays
    always add up to 31 ms, so against the dry sound they made a notch at 32 Hz that the sweep never moved (-13 dB
    at Mix 0.5 for B0-C1). Above it, each voice x 0.7, so the two carry the input's power, and Mix is equal-power
    (FX.MIX_LAWS 'power'): the level holds from Mix 0 to 1 (2026-12-19: x 0.6 and a linear Mix put Mix 0.5 3.6 dB
    under the input). Where the dry sound and both voices meet in phase (a held tone at the right pitch) they reach
    1.7 times the input, so the sum goes through a soft limit: untouched up to 0.8, the excess e above it made
    e / (1 + 5|e|), so it never passes 1."""
    fx = FX('S4T CHORUS: stereo chorus. 1 Rate, 2 Depth, 3 Width, 4 Mix.')
    p = fx.p
    rate = fx.param('Rate', 0.6, index=0, min=0.05, max=5, default=0.6, unit='Hz')
    depth = fx.param('Depth', 0.5, index=1, min=0, max=1, default=0.5)
    width = fx.scalar('Width', 0.25, index=2, min=0, max=0.5, default=0.25)
    mix = fx.param('Mix', 0.5, index=3, min=0, max=1, default=0.5)
    for c, line in ((0, '$0-chL'), (1, '$0-chR')):
        hp = chainobj(p, fx.adc, c, 'hip~ 150')  # the part the chorus works on; the rest (input - hp) stays dry
        p.connect(hp, 0, p.obj(f'delwrite~ {line} 60'), 0)
        ph = p.obj('phasor~')
        p.connect(rate, c, ph, 0)
        if c == 1:
            off = p.obj('+~ 0')
            p.connect(ph, 0, off, 0)
            p.connect(width, 0, off, 1)
            ph = chainobj(p, off, 0, 'wrap~')
        amt = chainobj(p, fx.smooth(depth, c), 0, '*~ 5')  # up to 5 ms either way
        wet = p.obj('*~ 0.7')
        for base, shift in ((12, 0), (19, 0.5)):  # two voices, half a cycle apart
            pos = ph
            if shift:
                pos = chainobj(p, ph, 0, f'+~ {shift}', 'wrap~')
            sweep = p.obj('*~')
            p.connect(chainobj(p, pos, 0, 'cos~'), 0, sweep, 0)
            p.connect(amt, 0, sweep, 1)
            p.connect(chainobj(p, sweep, 0, f'+~ {base}', f'delread4~ {line}'), 0, wet, 0)
        # FX.mix_out's 'power' law on the part above 150 Hz, built here so the sum can take the part below and
        # pass the soft limit on its way to dac~
        t = chainobj(p, mix, c, 't f f')
        gw = fx.smooth(chainobj(p, t, 1, 'expr ' + FX.MIX_LAWS['power'][0]), 0)
        gd = fx.smooth(chainobj(p, t, 0, 'expr ' + FX.MIX_LAWS['power'][1]), 0)
        w, d, s, low, s2 = p.obj('*~'), p.obj('*~'), p.obj('+~'), p.obj('-~'), p.obj('+~')
        p.connect(wet, 0, w, 0)
        p.connect(gw, 0, w, 1)
        p.connect(hp, 0, d, 0)
        p.connect(gd, 0, d, 1)
        p.connect(w, 0, s, 0)
        p.connect(d, 0, s, 1)
        p.connect(fx.adc, c, low, 0)
        p.connect(hp, 0, low, 1)
        p.connect(s, 0, s2, 0)
        p.connect(low, 0, s2, 1)
        # soft limit: k = clip(s2, -0.8, 0.8), e = s2 - k, out = k + e / (1 + 5|e|)
        knee, e, q, out = chainobj(p, s2, 0, 'clip~ -0.8 0.8'), p.obj('-~'), p.obj('/~'), p.obj('+~')
        p.connect(s2, 0, e, 0)
        p.connect(knee, 0, e, 1)
        p.connect(e, 0, q, 0)
        p.connect(chainobj(p, e, 0, 'abs~', '*~ 5', '+~ 1'), 0, q, 1)
        p.connect(knee, 0, out, 0)
        p.connect(q, 0, out, 1)
        p.connect(out, 0, fx.dac, c)
    return fx.finish()




# Freeverb's tuning, in samples at 44.1 kHz: eight combs and four allpasses per channel, the right channel 23
# samples longer (Jezar at Dreampoint, public domain).
FV_COMBS = [1116, 1188, 1277, 1356, 1422, 1491, 1557, 1617]
FV_ALLPASS = [556, 441, 341, 225]
FV_SPREAD = 23


def verb():
    """Freeverb's tuning in Pd, made lighter: the input summed to mono (x 0.011, scaled by Size: below) through a
    pre-delay into eight parallel combs, each with a one-pole low-pass in its feedback (the damping). The input is
    mono, so one bank of combs serves both sides: left gets their sum, right the even ones minus the odd ones,
    which sounds as wide as a second bank and costs nothing. Then four allpasses in series per side, the right ones
    23 samples longer. Half the work of two banks (2026-12-05: 4.9% of a core before, in LAB3). Size and Damp
    follow the left channel of the S-4's modulation. Freeze (the triangle button) stops the input, sets the combs'
    feedback to 1 and opens their low-pass, so the tail holds.

    Levels (2026-12-19, from levelcheck.py's S-4 run and a model of this patch that matched it to the sample): at
    Mix 1 the wet was 2.5 dB over the input (Freeverb's x 0.015), and 9-11 dB over it at Size 1, where it clipped;
    the old crossfade took the dry down to 0.7 at Mix 0.3, so the start was 1.8 dB under the input. Now the input
    goes in at 0.011 x sqrt((1 - fb^2) / (1 - 0.868^2)) (fb = 0.7 + 0.28 Size: the reverb's energy stays about the
    same at every Size, while its length still follows Size), the wet at Mix 1 is about the input's level, and Mix
    keeps the dry whole up to 0.5 ('dryfull', as the IR reverbs). Mix starts at 0.2: the reverb is then as loud as
    Mix 0.3 made it before (2 x 0.2 x 0.011 against 0.3 x 0.015), now over the whole dry instead of a dry at 0.7
    (3.3 dB lower against it). A soft limit on the wet (a cubic with a flat top at 0.95) catches a sustained tone
    on a comb's resonance, which can come out 12 dB over the input at Size 0.6 and 18 dB at Size 1."""
    fx = FX('S4T VERB: Freeverb (public domain). 1 Size, 2 Damp, 3 Width, 4 Mix, 5 Pre-delay; triangle freezes.')
    p = fx.p
    size = fx.param('Size', 0.6, index=0, min=0, max=1, default=0.6)
    damp = fx.param('Damp', 0.5, index=1, min=0, max=1, default=0.5)
    width = fx.scalar('Width', 1, index=2, min=0, max=1, default=1)
    mix = fx.param('Mix', 0.2, index=3, min=0, max=1, default=0.2)
    pre = fx.scalar('Pre', 10, index=4, min=0, max=100, default=10, unit='ms')
    frz = fx.action('Freeze', index=0, states=['OFF', 'ON'], default=0)
    fz = fx.smooth(frz, 0, 30)
    # the input's gain by Size: 0.011 at Size 0.6, times sqrt((1 - fb^2) / (1 - 0.868^2)), fb = 0.7 + 0.28 * Size
    gin = expr(p, '0.011 * sqrt(max(1 - pow(0.7 + 0.28 * $f1, 2), 0) / 0.246576)')
    p.connect(size, 0, gin, 0)
    mono = p.obj('*~')
    p.connect(fx.adc, 0, mono, 0)
    p.connect(fx.adc, 1, mono, 0)
    p.connect(fx.smooth(gin, 0, 50), 0, mono, 1)
    gate = p.obj('*~')
    p.connect(mono, 0, gate, 0)
    p.connect(fx.inverse(fz), 0, gate, 1)
    p.connect(gate, 0, p.obj('delwrite~ $0-pre 110'), 0)
    pd_ms = chainobj(p, pre, 0, 'max 0.1')
    into = chainobj(p, fx.smooth(pd_ms, 0, 50), 0, 'delread4~ $0-pre')
    # feedback 0.7 to 0.98 by Size; frozen: fb + fz * (1 - fb)
    fb = chainobj(p, fx.smooth(size, 0, 50), 0, '*~ 0.28', '+~ 0.7')
    d1, d2, fbe = p.obj('*~ -1'), p.obj('*~'), p.obj('+~')
    p.connect(fb, 0, d1, 0)
    p.connect(chainobj(p, d1, 0, '+~ 1'), 0, d2, 0)
    p.connect(fz, 0, d2, 1)
    p.connect(fb, 0, fbe, 0)
    p.connect(d2, 0, fbe, 1)
    # lop~'s cutoff for a coefficient of 1 - 0.4 * damp (sr / 2pi = 7639.44 Hz is a coefficient of 1); frozen: open
    hz = calc(p, [(damp, 0), (frz, 0)], 'if($f2 > 0.5, 8000, (1 - 0.4 * $f1) * 7639.44)')
    left, right = p.obj('+~'), p.obj('-~')  # inlet 0 sums the even combs, inlet 1 the odd ones
    for i, n in enumerate(FV_COMBS):
        line = f'$0-c{i}'
        rd = p.obj(f'delread~ {line} {n / 44.1:.3f}')
        lp = p.obj('lop~ 7639')
        p.connect(rd, 0, lp, 0)
        p.connect(hz, 0, lp, 1)
        g = p.obj('*~')
        p.connect(lp, 0, g, 0)
        p.connect(fbe, 0, g, 1)
        w = p.obj(f'delwrite~ {line} 50')
        p.connect(into, 0, w, 0)  # Pd sums what meets at a signal inlet
        p.connect(g, 0, w, 0)
        p.connect(rd, 0, left, i % 2)
        p.connect(rd, 0, right, i % 2)
    taps = []
    for c, x in ((0, left), (1, right)):
        for i, n in enumerate(FV_ALLPASS):
            line = f'$0-a{c}{i}'
            rd = p.obj(f'delread~ {line} {(n + FV_SPREAD * c) / 44.1:.3f}')
            h, out = p.obj('*~ 0.5'), p.obj('-~')
            p.connect(rd, 0, h, 0)
            w = p.obj(f'delwrite~ {line} 20')
            p.connect(x, 0, w, 0)
            p.connect(h, 0, w, 0)
            p.connect(rd, 0, out, 0)
            p.connect(x, 0, out, 1)
            x = out
        taps.append(x)
    # Width: each side gets (width / 2 + 0.5) of itself and (1 - width) / 2 of the other, x 1.5 (half Freeverb's
    # wet scale of 3, which went past full scale on a sustained chord)
    t = p.obj('t f f')
    p.connect(width, 0, t, 0)
    w1 = chainobj(p, t, 0, '* 0.75', '+ 0.75')
    w2 = chainobj(p, t, 1, '* -0.75', '+ 0.75')
    for c in (0, 1):
        a, b, s2 = p.obj('*~ 1.5'), p.obj('*~ 0'), p.obj('+~')
        p.connect(taps[c], 0, a, 0)
        p.connect(w1, 0, a, 1)
        p.connect(taps[1 - c], 0, b, 0)
        p.connect(w2, 0, b, 1)
        p.connect(a, 0, s2, 0)
        p.connect(b, 0, s2, 1)
        # a soft limit: u - 0.16415 u^3, u the wet clipped to +-1.425, which tops out flat at 0.95 (-0.45 dBFS) and
        # takes under 0.1 dB off the wet at its usual level (0.1-0.2)
        u, u2, lim = p.obj('clip~ -1.425 1.425'), p.obj('*~'), p.obj('*~')
        p.connect(s2, 0, u, 0)
        p.connect(u, 0, u2, 0)
        p.connect(u, 0, u2, 1)
        p.connect(u, 0, lim, 0)
        p.connect(chainobj(p, u2, 0, '*~ -0.16415', '+~ 1'), 0, lim, 1)
        # Mix as FX.mix_out's 'dryfull' wires it, written out for a soft limit on the sum (soft_knee, as DELAY's): the
        # dry stays whole up to Mix 0.5 and the wet adds to it, so a hot or held input can pass full scale there (a
        # -3 dBFS pad at Mix 0.5: +2.2 dBFS). Below 0.9 (-0.9 dBFS) the sum passes as it is.
        gw_e, gd_e = FX.MIX_LAWS['dryfull']
        tm = chainobj(p, mix, c, 't f f')
        gw = fx.smooth(chainobj(p, tm, 1, 'expr ' + gw_e.replace(',', ' \\,')), 0)
        gd = fx.smooth(chainobj(p, tm, 0, 'expr ' + gd_e.replace(',', ' \\,')), 0)
        wg, dg, sm = p.obj('*~'), p.obj('*~'), p.obj('+~')
        p.connect(lim, 0, wg, 0)
        p.connect(gw, 0, wg, 1)
        p.connect(fx.adc, c, dg, 0)
        p.connect(gd, 0, dg, 1)
        p.connect(wg, 0, sm, 0)
        p.connect(dg, 0, sm, 1)
        p.connect(soft_knee(p, sm, 0.9), 0, fx.dac, c)
    return fx.finish()




def poly_synth(fx, k, voices, source, filt='vcf', gain=1):
    """The voice machinery the synths share. MIDI notes go to [poly] (oldest note stolen); each voice has a pitch
    with glide, an ADSR (vline~) that also opens its filter, a resonant low-pass and a place in the stereo spread.
    Each voice is a Voice: it computes from its note-on until its release is over, so silent voices cost nothing.
    source(vo, freq, env, v) makes voice v's raw sound in vo.q from its frequency signal and envelope (vo.ctl and
    vo.sig bring the parent's values in). Knobs used from k: Cutoff, Reso, Env, Attack, Decay, Sustain, Release,
    Glide, Spread, Level, Octave, Velocity (all 0-1 except Octave), mapped inside to musical ranges because the
    S-4 maps a knob straight from min to max. gain sets the source's output level (SYNTH_LEVELS). The output goes
    through soft_knee() at SYNTH_KNEE, not a hard clip~, so a chord too loud for it rounds off instead of clipping.
    filt='bob' uses Pd's Moog-style bob~: warmer, but six voices of it took 38% of a core on the S-4 against 6.6%
    for vcf~ (pdtest.py, 2026-12-05)."""
    p = fx.p

    def val(label, *texts):
        return chainobj(p, k[label], 0, *texts)

    cutoff = val('Cutoff', '* 5.70378', 'exp', '* 40')          # 40 Hz to 12 kHz, even per octave
    reso = val('Reso', '* 3.9')
    qf = val('Reso', '* 7.3', '+ 0.7')                         # vcf~'s Q, 0.7 to 8
    envamt = val('Env', '* 3.46574')                           # the envelope opens the filter up to 5 octaves
    attack = val('Attack', '* 7.6009', 'exp')                  # 1 ms to 2 s
    decay = val('Decay', '* 6.39693', 'exp', '* 5')            # 5 ms to 3 s
    release = val('Release', '* 6.68461', 'exp', '* 5')        # 5 ms to 4 s
    gt = val('Glide', 't f f')
    gsq = p.obj('*')
    p.connect(gt, 1, gsq, 1)
    p.connect(gt, 0, gsq, 0)
    glide = chainobj(p, gsq, 0, '* 500')                       # 0 to 500 ms
    level = fx.smooth(chainobj(p, k['Level'], 0, f'* {gain}') if gain != 1 else k['Level'], 0)
    octave = val('Octave', '* 12')
    vt = val('Velocity', 't f f')                              # peak = 1 - v + v * velocity / 127
    one_minus = chainobj(p, vt, 1, '* -1', '+ 1')

    poly = p.obj(f'poly {voices} 1')
    n = fx.notein()
    p.connect(n, 0, poly, 0)
    p.connect(n, 1, poly, 1)
    pk = p.obj('pack f f f')
    for i in range(3):
        p.connect(poly, i, pk, i)
    route = chainobj(p, pk, 0, 'route ' + ' '.join(str(v + 1) for v in range(voices)))
    out_l, out_r = p.obj('*~'), p.obj('*~')
    p.connect(level, 0, out_l, 1)
    p.connect(level, 0, out_r, 1)
    catch_l, catch_r = catch_lr(p)
    p.connect(catch_l, 0, out_l, 0)
    p.connect(catch_r, 0, out_r, 0)

    bus = {}
    for v in range(voices):
        vo = Voice(p, f'voice{v + 1}', bus)
        q = vo.q
        p.connect(route, v, p.obj(f's $0-voice{v + 1}'), 0)
        # Messages: the note is stored first, then the velocity starts (or releases) the envelope.
        t = q.obj('t l l')
        q.connect(q.obj(f'r $0-voice{v + 1}'), 0, t, 0)
        note = chainobj(q, t, 1, 'unpack f f')
        plus = q.obj('+ 0')
        q.connect(note, 0, plus, 0)
        q.connect(vo.ctl(octave), 0, plus, 1)
        store = q.obj('f')
        q.connect(plus, 0, store, 1)
        mo = chainobj(q, t, 0, 'unpack f f')
        moses = q.obj('moses 1')
        q.connect(mo, 1, moses, 0)
        env = q.obj('vline~')
        rel = q.obj('f')
        q.connect(vo.ctl(release), 0, rel, 1)
        q.connect(chainobj(q, moses, 0, 't b'), 0, rel, 0)
        rm = q.msg('0 $1')
        q.connect(rel, 0, rm, 0)
        q.connect(rm, 0, env, 0)
        vo.off_in(chainobj(q, rel, 0, '+ 30'))  # note off: switch off once the release is over
        tfb = q.obj('t f b')
        q.connect(moses, 1, tfb, 0)
        q.connect(tfb, 1, store, 0)
        vo.on(tfb, 1)                           # note on: switch on
        gp = q.obj('pack f f')
        q.connect(chainobj(q, store, 0, 'mtof'), 0, gp, 0)
        q.connect(vo.ctl(glide), 0, gp, 1)
        gm, freq = q.msg('$1 $2'), q.obj('line~')
        q.connect(gp, 0, gm, 0)
        q.connect(gm, 0, freq, 0)
        vel = chainobj(q, tfb, 0, '/ 127')
        scaled, peak = q.obj('* 0'), q.obj('+ 1')
        q.connect(vel, 0, scaled, 0)
        q.connect(vo.ctl(vt), 0, scaled, 1)
        q.connect(scaled, 0, peak, 0)
        q.connect(vo.ctl(one_minus), 0, peak, 1)
        tp, sus, ep = q.obj('t f f'), q.obj('* 0'), q.obj('pack f f f f')
        q.connect(peak, 0, tp, 0)
        q.connect(tp, 1, sus, 0)
        q.connect(vo.ctl(k['Sustain']), 0, sus, 1)
        q.connect(sus, 0, ep, 2)
        q.connect(vo.ctl(attack), 0, ep, 1)
        q.connect(vo.ctl(decay), 0, ep, 3)
        q.connect(tp, 0, ep, 0)
        em = q.msg('$1 $2, $3 $4 $2')
        q.connect(ep, 0, em, 0)
        q.connect(em, 0, env, 0)

        src = source(vo, freq, env, v)
        ce = q.obj('*~ 0')
        q.connect(env, 0, ce, 0)
        q.connect(vo.ctl(envamt), 0, ce, 1)
        cc = q.obj('*~ 1000')
        q.connect(chainobj(q, ce, 0, 'exp~'), 0, cc, 0)
        q.connect(vo.ctl(cutoff), 0, cc, 1)
        flt = q.obj('bob~' if filt == 'bob' else 'vcf~')
        q.connect(src, 0, flt, 0)
        q.connect(chainobj(q, cc, 0, 'clip~ 20 16000'), 0, flt, 1)
        q.connect(vo.ctl(reso if filt == 'bob' else qf), 0, flt, 2)
        vca = q.obj('*~')
        q.connect(flt, 0 if filt == 'bob' else 1, vca, 0)
        q.connect(env, 0, vca, 1)
        pos = PAN[v % len(PAN)]
        sp = chainobj(q, vo.ctl(k['Spread']), 0, f'* {pos:.3f}', 't f f')
        gl, gr = q.obj(f'*~ {VOICE_GAIN}'), q.obj(f'*~ {VOICE_GAIN}')
        q.connect(chainobj(q, sp, 0, 'max 0', '* -1', '+ 1', f'* {VOICE_GAIN}'), 0, gl, 1)
        q.connect(chainobj(q, sp, 1, 'min 0', '+ 1', f'* {VOICE_GAIN}'), 0, gr, 1)
        q.connect(vca, 0, gl, 0)
        q.connect(vca, 0, gr, 0)
        vo.out(gl, sides='L')
        vo.out(gr, sides='R')
    p.connect(soft_knee(p, out_l, SYNTH_KNEE), 0, fx.dac, 0)
    p.connect(soft_knee(p, out_r, SYNTH_KNEE), 0, fx.dac, 1)


# The synths' output level and stage (2026-12-19: levelcheck.py on the S-4 with the old gains, and a model of these
# patches that matched those WAVs sample for sample, for the new ones). A note's envelope peaks at 1/Sustain times
# its sustain (SYNTH 6 dB, WAVE 4.4, FM 9.1), and four held voices already peak 15-21 dB over one held note's RMS,
# so at the starting values a four-note chord's attack is the loudest thing a synth plays. The old gains were set
# on held chords: that attack went 0.4-2.1 dB past full scale and the clip~ cut it. These put levelcheck's C3 G3 C4
# E4 at velocity 100 at -1.5 dBFS (FM lower, to sit with the others) and one held C3 about -25 dBFS RMS (SYNTH
# -25.2, WAVE -25.6, FM -24.0). From voices that have played, such a chord peaks about -3.5 dBFS (SYNTH now and then
# past -1); on SYNTH or WAVE voices that haven't played since the plugin loaded, about -2, and one chord in ten
# past -1 (their two oscillators start in step). That, velocity 127, six notes or a knob at its extreme can pass
# -1.4 dBFS: the knee rounds it off and never reaches 1.
SYNTH_LEVELS = {'SYNTH': 1.06, 'WAVE': 0.58, 'FM': 1.15}
SYNTH_KNEE = 0.85


def soft_knee(p, sig, t):
    """sig unchanged up to +-t, then t + (1 - t) d / ((1 - t) + |d|) for the part d past it: smooth (no bend at t),
    never reaching 1. Seven plain signal objects per side, in place of a clip~."""
    c = chainobj(p, sig, 0, f'clip~ {-t:g} {t:g}')
    d = p.obj('-~')
    p.connect(sig, 0, d, 0)
    p.connect(c, 0, d, 1)
    den = chainobj(p, d, 0, 'abs~', f'+~ {1 - t:g}')
    ratio, out = p.obj('/~'), p.obj('+~')
    p.connect(d, 0, ratio, 0)
    p.connect(den, 0, ratio, 1)
    p.connect(c, 0, out, 0)
    p.connect(chainobj(p, ratio, 0, f'*~ {1 - t:g}'), 0, out, 1)
    return out


def start_phases(q, v, phasors):
    """Voice v's oscillators start at their own place in the cycle when the plugin loads, (v x 0.382 + 0.1) mod 1
    times each phasor~'s frequency ratio to the note (so a voice's own waveform is the same, only shifted: a sub
    keeps its place under the first oscillator), instead of every voice at 0, where a fresh plugin's first chord had
    every voice's saw edge at once: levelcheck's chord 2-2.4 dB over these phases (a model matched to the S-4,
    2026-12-19). A voice's two oscillators still start in step, as before, so Detune 0 stays one plain wave, and a
    chord on voices that haven't played yet is still louder than one on voices that have (by about 2 dB). After
    that the phases run on from note to note. Not FM: sines that start together are no louder than usual.
    phasors: [(phasor~, ratio)]."""
    lb = q.obj('loadbang')
    phase = (v * 0.381966 + 0.1) % 1
    for ph, ratio in phasors:
        m = q.msg(f'{phase * ratio:.4f}')
        q.connect(lb, 0, m, 0)
        q.connect(m, 0, ph, 1)


def knobs(fx, spec):
    """Declare a synth's knobs from (label, starting value, extra fields) in knob order; 0-1 unless overridden."""
    k = {}
    for i, (label, init, extra) in enumerate(spec):
        # A stepped choice is declared by its states alone, as S4T STEPS' Div (shown to work in the app).
        fields = dict(index=i, default=init) if 'states' in extra else dict(index=i, min=0, max=1, default=init)
        fields.update(extra)
        k[label] = fx.param(label, init, **fields)
    return k


def expr(p, *exprs):
    """An [expr] with one outlet per expression (they fire right to left). Commas and semicolons escaped for Pd."""
    return p.obj('expr ' + ' \\; '.join(e.replace(',', ' \\,') for e in exprs))


def calc(p, srcs, *exprs):
    """expr over several control values that recomputes when any of them changes: srcs is [(object, outlet)] for
    $f1, $f2, ...; a new value in any of them stores it and re-sends the whole list into the expr."""
    pk = p.obj('pack' + ' f' * len(srcs))
    for i, (o, outlet) in enumerate(srcs):
        if i == 0:
            p.connect(o, outlet, pk, 0)
        else:
            t = p.obj('t b f')
            p.connect(o, outlet, t, 0)
            p.connect(t, 1, pk, i)
            p.connect(t, 0, pk, 0)
    e = expr(p, *exprs)
    p.connect(pk, 0, e, 0)
    return e


def softclip(p, sig, gain):
    """x*g / (1 + |x*g|): a smooth saturation that never passes 1. gain is a signal."""
    pre = p.obj('*~')
    p.connect(sig, 0, pre, 0)
    p.connect(gain, 0, pre, 1)
    den, out = chainobj(p, pre, 0, 'abs~', '+~ 1'), p.obj('/~')
    p.connect(pre, 0, out, 0)
    p.connect(den, 0, out, 1)
    return out


# ---------- delay ----------
DELAY_DIVS = [('1/2', 2), ('1/4', 1), ('3/16', 0.75), ('1/8', 0.5), ('1/8T', 1 / 3), ('1/16', 0.25)]


def delay():
    """A stereo tape-style delay with ping-pong. No clock reaches a plugin, so the time is BPM x a division: set
    BPM to the project's tempo (s4tools can store it). In the loop: a low cut at 50 Hz, a Tone low-pass, Drive (a
    soft saturation, crossfaded in) and Wobble, a slow wow on the time; a time change glides like tape. Ping
    crossfeeds the repeats: at 1 the input enters left and bounces left, right, left. The triangle button holds
    the loop: input off, feedback 1. Mix keeps the dry whole up to 0.5 (FX.MIX_LAWS 'dryfull'). The repeats on
    their way out (not round the loop) get a pan law, x1.41 at Ping 1, where each sits on one side, so Ping moves
    them without making them quieter. Dry plus repeats then pass a soft limit, straight up to 0.9 (-0.9 dBFS) and
    never reaching 1, so no Mix setting hard-clips."""
    fx = FX('S4T DELAY: ping-pong tape delay. 1 BPM, 2 Div, 3 Feedback, 4 Ping, 5 Tone, 6 Drive, 7 Wobble, 8 Mix; '
            'triangle holds.')
    p = fx.p
    bpm = fx.scalar('BPM', 120, index=0, min=40, max=240, default=120, step=1)
    div = fx.scalar('Div', 3, index=1, states=[d for d, _ in DELAY_DIVS], default=3)
    fb = fx.param('Feedback', 0.45, index=2, min=0, max=0.95, default=0.45)
    ping = fx.scalar('Ping', 1, index=3, min=0, max=1, default=1)
    tone = fx.param('Tone', 0.6, index=4, min=0, max=1, default=0.6)
    drive = fx.param('Drive', 0.2, index=5, min=0, max=1, default=0.2)
    wob = fx.scalar('Wobble', 0.15, index=6, min=0, max=1, default=0.15)
    # 0.2: with 'dryfull' and the pan law the first repeat sits 4.9 dB under the dry, as at 0.35 before (5.4 dB)
    mix = fx.param('Mix', 0.2, index=7, min=0, max=1, default=0.2)
    hold = fx.action('Hold', index=0, states=['OFF', 'ON'], default=0)

    sel = chainobj(p, div, 0, 'sel ' + ' '.join(str(i) for i in range(len(DELAY_DIVS))))
    factor = p.obj('f 0.5')
    for i, (_, f) in enumerate(DELAY_DIVS):
        m = p.msg(f'{f:.6f}')
        p.connect(sel, i, m, 0)
        p.connect(m, 0, factor, 0)
    ms = calc(p, [(bpm, 0), (factor, 0)], '60000 / max($f1, 1) * $f2')
    time = chainobj(p, ms, 0, 'clip 10 3000')
    tm, tl = p.msg('$1 250'), p.obj('line~')  # a new time glides over a quarter second, like tape
    p.connect(time, 0, tm, 0)
    p.connect(tm, 0, tl, 0)
    h = fx.smooth(hold, 0, 30)
    nh = fx.inverse(h)
    pg = fx.smooth(ping, 0, 30)
    npg = fx.inverse(pg)
    wamt = chainobj(p, fx.smooth(wob, 0, 50), 0, '*~ 2.5')  # up to 2.5 ms of wow
    pan = chainobj(p, pg, 0, '*~ 0.414214', '+~ 1')  # 1 + (sqrt 2 - 1) x Ping: a repeat on one side, 3 dB up

    def mix_limit(c):
        """Channel c into dac~: dry and repeats by FX.MIX_LAWS['dryfull'], wired as FX.mix_out wires it, the
        repeats x pan, then a soft limit on the sum: straight up to 0.9, then 0.9 + e / (1 + e / 0.1) for the
        excess e, so it never reaches 1 (the dry stays whole up to Mix 0.5 and the repeats add to it)."""
        gw_e, gd_e = FX.MIX_LAWS['dryfull']
        t = chainobj(p, mix, c, 't f f')
        gw = fx.smooth(chainobj(p, t, 1, 'expr ' + gw_e.replace(',', ' \\,')), 0)
        gd = fx.smooth(chainobj(p, t, 0, 'expr ' + gd_e.replace(',', ' \\,')), 0)
        pw, w, d, s = p.obj('*~'), p.obj('*~'), p.obj('*~'), p.obj('+~')
        p.connect(pan, 0, pw, 0)
        p.connect(gw, 0, pw, 1)
        p.connect(reads[c], 0, w, 0)
        p.connect(pw, 0, w, 1)
        p.connect(fx.adc, c, d, 0)
        p.connect(gd, 0, d, 1)
        p.connect(w, 0, s, 0)
        p.connect(d, 0, s, 1)
        cl, e = chainobj(p, s, 0, 'clip~ -0.9 0.9'), p.obj('-~')
        p.connect(s, 0, e, 0)
        p.connect(cl, 0, e, 1)
        den, q, y = chainobj(p, e, 0, 'abs~', '*~ 10', '+~ 1'), p.obj('/~'), p.obj('+~')
        p.connect(e, 0, q, 0)
        p.connect(den, 0, q, 1)
        p.connect(cl, 0, y, 0)
        p.connect(q, 0, y, 1)
        p.connect(y, 0, fx.dac, c)

    reads, outs = [], []
    for c, line, rate in ((0, '$0-dlL', 0.61), (1, '$0-dlR', 0.67)):
        w = p.obj('*~')
        p.connect(p.obj(f'osc~ {rate}'), 0, w, 0)
        p.connect(wamt, 0, w, 1)
        t = p.obj('+~')
        p.connect(tl, 0, t, 0)
        p.connect(w, 0, t, 1)
        rd = chainobj(p, t, 0, f'delread4~ {line}')
        hz = chainobj(p, fx.smooth(tone, c, 30), 0, '*~ 3.46574', 'exp~', '*~ 500')  # 500 Hz to 16 kHz
        lp = p.obj('lop~')
        p.connect(rd, 0, lp, 0)
        p.connect(hz, 0, lp, 1)
        hp = chainobj(p, lp, 0, 'hip~ 50')  # at 80 the first repeat lost 5.5 dB at 50 Hz, the kick and bass
        d = fx.smooth(drive, c, 30)
        g = chainobj(p, d, 0, '*~ 5', '+~ 1')
        sat = p.obj('/~')  # softclip / g: the same level for quiet repeats, squashed loud ones, so no gain in the loop
        p.connect(softclip(p, hp, g), 0, sat, 0)
        p.connect(g, 0, sat, 1)
        diff, dd, y = p.obj('-~'), p.obj('*~'), p.obj('+~')  # y = x + drive * (sat - x)
        p.connect(sat, 0, diff, 0)
        p.connect(hp, 0, diff, 1)
        p.connect(diff, 0, dd, 0)
        p.connect(d, 0, dd, 1)
        p.connect(hp, 0, y, 0)
        p.connect(dd, 0, y, 1)
        # Hold bypasses the filters and drive (z = y + h * (read - y)), so the held loop neither fades nor grows
        dz, hz_, z = p.obj('-~'), p.obj('*~'), p.obj('+~')
        p.connect(rd, 0, dz, 0)
        p.connect(y, 0, dz, 1)
        p.connect(dz, 0, hz_, 0)
        p.connect(h, 0, hz_, 1)
        p.connect(y, 0, z, 0)
        p.connect(hz_, 0, z, 1)
        reads.append(z)
    # feedback, held at 1 by Hold: fb * (1 - h) + h
    for c, line in ((0, '$0-dlL'), (1, '$0-dlR')):
        fbs, fbe = p.obj('*~'), p.obj('+~')
        p.connect(fx.smooth(fb, c, 30), 0, fbs, 0)
        p.connect(nh, 0, fbs, 1)
        p.connect(fbs, 0, fbe, 0)
        p.connect(h, 0, fbe, 1)
        own, cross = p.obj('*~'), p.obj('*~')
        p.connect(reads[c], 0, own, 0)
        p.connect(npg, 0, own, 1)
        p.connect(reads[1 - c], 0, cross, 0)
        p.connect(pg, 0, cross, 1)
        loop, back = p.obj('+~'), p.obj('*~')
        p.connect(own, 0, loop, 0)
        p.connect(cross, 0, loop, 1)
        p.connect(loop, 0, back, 0)
        p.connect(fbe, 0, back, 1)
        # input: left becomes the mono mix as Ping rises, right fades out, so at 1 the repeats start left
        ins = p.obj('*~')
        if c == 0:
            half = chainobj(p, pg, 0, '*~ 0.5')
            l_in, r_in = p.obj('*~'), p.obj('*~')
            p.connect(fx.adc, 0, l_in, 0)
            p.connect(fx.inverse(half), 0, l_in, 1)
            p.connect(fx.adc, 1, r_in, 0)
            p.connect(half, 0, r_in, 1)
            both = p.obj('+~')
            p.connect(l_in, 0, both, 0)
            p.connect(r_in, 0, both, 1)
            p.connect(both, 0, ins, 0)
        else:
            r_in = p.obj('*~')
            p.connect(fx.adc, 1, r_in, 0)
            p.connect(npg, 0, r_in, 1)
            p.connect(r_in, 0, ins, 0)
        p.connect(nh, 0, ins, 1)
        wr = p.obj('+~')
        p.connect(ins, 0, wr, 0)
        p.connect(back, 0, wr, 1)
        p.connect(chainobj(p, wr, 0, 'clip~ -1.5 1.5'), 0, p.obj(f'delwrite~ {line} 3100'), 0)
        mix_limit(c)
    return fx.finish()




# ---------- granular cloud ----------
CLOUD_N = 192000  # the buffer: 4 s at 48 kHz
CLOUD_VOICES = 8


def cloud():
    """A granular cloud: the input (summed to mono) is recorded round and round into a 4 s table; eight grain
    voices replay pieces of it, each with a smooth (Hann) window, Size long, Density a second, from Position back
    in time with some Spray, at Pitch (± Wander, random per grain), placed across the stereo field by Width.
    Feedback sends the cloud back into the buffer. The triangle button freezes the buffer: recording stops and the
    grains keep playing what's there. Each grain voice is a Voice: it computes only while its grain plays.

    Level: the cloud is about as loud as its input, and Mix is equal power (the grains are decorrelated from the
    dry sound). The grain gain divides by the square root of the overlap, Density x Size up to 8 (the metro never
    runs faster than Size / 8), as grains from random moments add in power; when they all read the same moment
    (Spray 0, Pitch 0, Wander 0, not frozen) they add in phase, a sum of Hann windows overlap / 2 high, and it
    divides by that instead. A soft limit holds the cloud under 0.98. Feedback takes the cloud before both, at
    0.2: every loop stays under 1 at Feedback 0.9, in phase or not. (2026-12-19: the old patch measured -5 dB at
    Mix 0.5 and -6.8 dB at Mix 1 on the S-4; a model of it that matches those runs sample for sample ran away at
    Feedback 0.9 with Spray 0 and a high Density x Size.)"""
    fx = FX('S4T CLOUD: granular cloud. 1 Position, 2 Size, 3 Density, 4 Pitch, 5 Spray, 6 Wander, 7 Width, '
            '8 Feedback, 9 Mix; triangle freezes.')
    p = fx.p
    p.obj(f'table $0-cloud {CLOUD_N}')
    pos = fx.scalar('Position', 0.2, index=0, min=0, max=1, default=0.2)
    size = fx.scalar('Size', 120, index=1, min=20, max=500, default=120, unit='ms')
    dens = fx.scalar('Density', 12, index=2, min=1, max=50, default=12, unit='/s')
    pitch = fx.scalar('Pitch', 0, index=3, min=-24, max=24, default=0, step=1, unit='st')
    spray = fx.scalar('Spray', 0.2, index=4, min=0, max=1, default=0.2)
    wander = fx.scalar('Wander', 0, index=5, min=0, max=12, default=0, unit='st')
    width = fx.scalar('Width', 0.7, index=6, min=0, max=1, default=0.7)
    fb = fx.param('Feedback', 0, index=7, min=0, max=0.9, default=0)
    mix = fx.param('Mix', 0.5, index=8, min=0, max=1, default=0.5)
    frz = fx.action('Freeze', index=0, states=['OFF', 'ON'], default=0)

    # Recording: tabwrite~ restarts every 4 s, so the table is a ring; [timer] knows where the write head is.
    rec = p.obj(f'metro {CLOUD_N // 48}')
    timer, head = p.obj('timer'), p.obj('f')
    tw = p.obj('tabwrite~ $0-cloud')
    rt = p.obj('t b b')
    p.connect(rec, 0, rt, 0)
    p.connect(rt, 1, timer, 0)
    p.connect(rt, 0, tw, 0)
    p.connect(timer, 0, head, 1)
    p.connect(fx.lb, 0, rec, 0)
    frozen = p.obj('f 0')
    ft = p.obj('t f f f')
    p.connect(frz, 0, ft, 0)
    p.connect(chainobj(p, ft, 2, 'sel 1'), 0, timer, 1)  # freezing: note where the head stopped
    p.connect(ft, 1, frozen, 1)
    fs = chainobj(p, ft, 0, 'sel 0 1')
    p.connect(fs, 0, rec, 0)  # thaw: start recording again (a bang starts the metro, which restarts tabwrite~)
    stop = p.msg('stop')
    p.connect(fs, 1, stop, 0)
    p.connect(stop, 0, rec, 0)
    p.connect(stop, 0, tw, 0)

    # Scheduling: a grain every max(1000 / Density, Size / 8) ms, round robin over the voices.
    interval = calc(p, [(dens, 0), (size, 0)], 'max(1000 / max($f1, 1), $f2 / 8)')
    tick = p.obj('metro 80')
    p.connect(interval, 0, tick, 1)
    p.connect(fx.lb, 0, tick, 0)
    tt = p.obj('t b b b b b')
    p.connect(tick, 0, tt, 0)
    vc, vinc = p.obj('f 0'), p.obj('+ 1')
    p.connect(tt, 4, vc, 0)
    p.connect(vc, 0, vinc, 0)
    p.connect(chainobj(p, vinc, 0, f'mod {CLOUD_VOICES}'), 0, vc, 1)
    # $f1 head ms, $f2 Position, $f3 Spray, $f4 Size, $f5 Pitch, $f6 Wander, $f7 Width, $f8-$f10 random 0-1
    ratio = 'pow(2, ($f5 + $f6 * (2 * $f9 - 1)) / 12)'
    dl = f'min(max(20 + $f2 * 3400 + $f3 * 500 * (2 * $f8 - 1), ({ratio} - 1) * $f4 + 10), 3900)'
    start = f'fmod(($f1 - {dl}) * 48 + {2 * CLOUD_N}, {CLOUD_N})'
    # out: Size ms, the start and end in the table (end - start = Size at Pitch), the left and right gains
    e = expr(p, '$f4', start, f'{start} + $f4 * 48 * {ratio}',
             '1 - max($f7 * (2 * $f10 - 1), 0)', '1 + min($f7 * (2 * $f10 - 1), 0)')
    for src, inlet in ((pos, 1), (spray, 2), (size, 3), (pitch, 4), (wander, 5), (width, 6)):
        p.connect(src, 0, e, inlet)
    for outlet, inlet in ((3, 7), (2, 8), (1, 9)):
        p.connect(chainobj(p, tt, outlet, 'random 10001', '/ 10000'), 0, e, inlet)
    hb = p.obj('t b b')
    p.connect(tt, 0, hb, 0)
    p.connect(chainobj(p, frozen, 0, 'sel 0'), 0, timer, 1)  # running: the head is where the timer says
    p.connect(hb, 1, frozen, 0)
    p.connect(hb, 0, head, 0)
    p.connect(head, 0, e, 0)
    pk = p.obj('pack f f f f f')
    for i in range(5):
        p.connect(e, i, pk, i)
    lp = p.obj('list prepend 0')
    p.connect(vc, 0, lp, 1)
    p.connect(pk, 0, lp, 0)
    route = chainobj(p, lp, 0, 'route ' + ' '.join(str(v) for v in range(CLOUD_VOICES)))

    sum_l, sum_r = p.obj('*~'), p.obj('*~')
    # The grain gain (see above): $f1 Density, $f2 Size, $f3 Spray, $f4 Pitch, $f5 Wander, $f6 Freeze.
    ov = 'max(1, min($f1 * $f2 / 1000, 8))'
    inphase = 'max(0, 1 - 50 * $f3) * max(0, 1 - $f5) * ($f4 == 0) * ($f6 < 0.5)'
    gain = calc(p, [(dens, 0), (size, 0), (spray, 0), (pitch, 0), (wander, 0), (frz, 0)],
                f'1.8 / sqrt({ov} + {inphase} * max(0, {ov} * ({ov} * 2 / 3 - 1)))')
    gm, gl = p.msg('$1 50'), p.obj('line~')
    p.connect(gain, 0, gm, 0)
    p.connect(gm, 0, gl, 0)
    p.connect(gl, 0, sum_l, 1)
    p.connect(gl, 0, sum_r, 1)
    catch_l, catch_r = catch_lr(p)
    p.connect(catch_l, 0, sum_l, 0)
    p.connect(catch_r, 0, sum_r, 0)
    bus = {}
    for v in range(CLOUD_VOICES):
        vo = Voice(p, f'grain{v + 1}', bus)
        q = vo.q
        g = q.obj('t l l b')  # first switch on, then start the ramps; off 20 ms after the grain's end
        q.connect(vo.ctl(route, v), 0, g, 0)
        vo.on(g, 2)
        idx, im = q.obj('vline~'), q.msg('$2, $3 $1')  # the read position, start to end over Size ms
        ph, pm = q.obj('vline~'), q.msg('0, 1 $1')     # the window's phase, 0 to 1 over Size ms
        for m, vl in ((im, idx), (pm, ph)):
            q.connect(g, 1, m, 0)
            q.connect(m, 0, vl, 0)
        u = chainobj(q, g, 0, 'unpack f f f f f')
        vo.off_in(chainobj(q, u, 0, '+ 20'))
        rd = chainobj(q, idx, 0, f'*~ {1 / CLOUD_N:.9g}', 'wrap~', f'*~ {CLOUD_N}', 'tabread4~ $0-cloud')
        win = chainobj(q, ph, 0, 'clip~ 0 1', 'cos~', '*~ -0.5', '+~ 0.5')  # Hann: 0.5 - 0.5 cos(2 pi ph)
        gg = q.obj('*~')
        q.connect(rd, 0, gg, 0)
        q.connect(win, 0, gg, 1)
        for side, outlet in (('L', 3), ('R', 4)):
            pan = q.obj('*~ 0')
            q.connect(gg, 0, pan, 0)
            q.connect(u, outlet, pan, 1)
            vo.out(pan, sides=side)

    # Into the buffer: the input, plus the cloud times Feedback.
    mono = p.obj('*~ 0.5')
    p.connect(fx.adc, 0, mono, 0)
    p.connect(fx.adc, 1, mono, 0)
    back = p.obj('*~')
    wm = p.obj('*~ 0.2')  # the cloud back into the buffer: every loop under 1 at Feedback 0.9
    p.connect(sum_l, 0, wm, 0)
    p.connect(sum_r, 0, wm, 0)
    p.connect(wm, 0, back, 0)
    p.connect(fx.smooth(fb, 0, 30), 0, back, 1)
    inp = p.obj('+~')
    p.connect(mono, 0, inp, 0)
    p.connect(back, 0, inp, 1)
    p.connect(chainobj(p, inp, 0, 'clip~ -1 1'), 0, tw, 0)
    # Out: the cloud through a soft limit, x - x^3 / (3 * 1.47^2) on clip~ -1.47 1.47 (slope 1 at 0, flat at 0.98),
    # then Mix at equal power.
    for c, s in ((0, sum_l), (1, sum_r)):
        cl = chainobj(p, s, 0, 'clip~ -1.47 1.47')
        sq, lim = p.obj('*~'), p.obj('*~')
        p.connect(cl, 0, sq, 0)
        p.connect(cl, 0, sq, 1)
        p.connect(cl, 0, lim, 0)
        p.connect(chainobj(p, sq, 0, '*~ -0.15426', '+~ 1'), 0, lim, 1)
        # Mix as FX.mix_out's 'power' wires it, written out for a soft limit on the sum (soft_knee): the dry at 0.71
        # and the limited cloud add, so a hot input can pass full scale at Mix 0.3-0.7. Below 0.9 it passes as it is.
        gw_e, gd_e = FX.MIX_LAWS['power']
        tm = chainobj(p, mix, c, 't f f')
        gw = fx.smooth(chainobj(p, tm, 1, 'expr ' + gw_e), 0)  # sin and cos: no commas to escape
        gd = fx.smooth(chainobj(p, tm, 0, 'expr ' + gd_e), 0)
        wg, dg, sm = p.obj('*~'), p.obj('*~'), p.obj('+~')
        p.connect(lim, 0, wg, 0)
        p.connect(gw, 0, wg, 1)
        p.connect(fx.adc, c, dg, 0)
        p.connect(gd, 0, dg, 1)
        p.connect(wg, 0, sm, 0)
        p.connect(dg, 0, sm, 1)
        p.connect(soft_knee(p, sm, 0.9), 0, fx.dac, c)
    return fx.finish()




# ---------- FM synth ----------
# A stepped choice's states must be names: the S-4 refuses numbers ("Invalid parameter states value", 2026-12-05).
FM_RATIOS = [('x0.5', 0.5), ('x1', 1), ('x1.5', 1.5), ('x2', 2), ('x3', 3), ('x4', 4), ('x5', 5), ('x6', 6), ('x7', 7)]
FM_KNOBS = [('Ratio', 1, {'states': [n for n, _ in FM_RATIOS]}), ('Index', 0.35, {}), ('IdxEnv', 0.4, {}), ('Fine', 0.0, {}),
            ('Cutoff', 0.85, {}), ('Reso', 0.1, {}), ('Env', 0.1, {}), ('Attack', 0.02, {}), ('Decay', 0.45, {}),
            ('Sustain', 0.35, {}), ('Release', 0.4, {}), ('Glide', 0.0, {}), ('Spread', 0.6, {}),
            ('Level', 0.8, {}), ('Octave', 0, {'min': -2, 'max': 2, 'step': 1}), ('Velocity', 0.6, {})]


def fm(voices=6):
    """A two-operator FM (phase modulation) synth for MATERIAL: a sine modulator at Ratio (plus Fine, up to one
    more, for bells) times the note bends the carrier's phase by Index, and each voice's envelope adds IdxEnv to
    the index, so notes start bright and mellow. Then poly_synth's filter and envelope."""
    fx = FX('S4T FM: FM synth for MATERIAL, played by MIDI notes on the track channel. 1 Ratio, 2 Index, 3 IdxEnv, '
            '4 Fine, 5 Cutoff, 6 Reso, 7 Env, 8 Attack, 9 Decay, 10 Sustain, 11 Release, 12 Glide, 13 Spread, '
            '14 Level, 15 Octave, 16 Velocity.')
    p = fx.p
    k = knobs(fx, FM_KNOBS)
    sel = chainobj(p, k['Ratio'], 0, 'sel ' + ' '.join(str(i) for i in range(len(FM_RATIOS))))
    rv = p.obj('f 1')
    for i, (_, r) in enumerate(FM_RATIOS):
        m = p.msg(str(r))
        p.connect(sel, i, m, 0)
        p.connect(m, 0, rv, 0)
    ratio = calc(p, [(rv, 0), (k['Fine'], 0)], '$f1 + $f2')
    rm, rl = p.msg('$1 20'), p.obj('line~')
    p.connect(ratio, 0, rm, 0)
    p.connect(rm, 0, rl, 0)
    index, idxenv = fx.smooth(k['Index'], 0), fx.smooth(k['IdxEnv'], 0)

    def source(vo, freq, env, v):
        q = vo.q
        mf = q.obj('*~')
        q.connect(freq, 0, mf, 0)
        q.connect(vo.sig(rl), 0, mf, 1)
        mod = chainobj(q, mf, 0, 'osc~')
        ie = q.obj('*~')
        q.connect(env, 0, ie, 0)
        q.connect(vo.sig(idxenv), 0, ie, 1)
        idx = q.obj('+~')
        q.connect(ie, 0, idx, 0)
        q.connect(vo.sig(index), 0, idx, 1)
        pm = q.obj('*~')
        q.connect(mod, 0, pm, 0)
        q.connect(chainobj(q, idx, 0, '*~ 1.2'), 0, pm, 1)  # up to 1.2 cycles: an index of about 7.5
        ph = q.obj('+~')
        q.connect(chainobj(q, freq, 0, 'phasor~'), 0, ph, 0)
        q.connect(pm, 0, ph, 1)
        return chainobj(q, ph, 0, 'cos~')

    poly_synth(fx, k, voices, source, gain=SYNTH_LEVELS['FM'])
    return fx.finish()




# ---------- drum synth ----------
# label, starting value, fields; the order is the knob order.
DRUM_KNOBS = [('KickTune', 48, dict(min=30, max=90, unit='Hz')), ('KickDecay', 450, dict(min=50, max=1500, unit='ms')),
              ('KickPunch', 0.5, dict(min=0, max=1)), ('KickDrive', 0.2, dict(min=0, max=1)),
              ('SnareTune', 190, dict(min=120, max=400, unit='Hz')), ('SnareDecay', 180, dict(min=50, max=600, unit='ms')),
              ('SnareSnap', 0.6, dict(min=0, max=1)), ('HatTone', 0.6, dict(min=0, max=1)),
              ('HatDecay', 60, dict(min=10, max=300, unit='ms')), ('OpenDecay', 450, dict(min=100, max=1500, unit='ms')),
              ('TomDecay', 400, dict(min=50, max=1500, unit='ms')), ('TomBend', 0.3, dict(min=0, max=1)),
              ('Spread', 0.5, dict(min=0, max=1)), ('Level', 0.8, dict(min=0, max=1)),
              ('Velocity', 0.6, dict(min=0, max=1)), ('Tune', 0, dict(min=-12, max=12, step=1, unit='st'))]
HAT_FREQS = [205.3, 304.4, 369.6, 522.7, 540.0, 800.0]  # six square waves, after the classic analogue hi-hat


def drum():
    """A drum synth for MATERIAL, played by MIDI notes on the track's channel, by pitch class: C kick, D snare, F#
    closed hat, A# open hat (a closed hat chokes it); every other note plays a tom at its own pitch, so toms are
    melodic. Kick: a sine with a pitch drop (Punch) and saturation (Drive). Snare: two sines and filtered noise
    (Snap). Hats: six square waves and noise through a high-pass (Tone). Tune transposes everything. Each part
    (kick, snare, hats, two toms) is a Voice: it computes from its hit until its decay is over. The sum goes out
    through a soft knee, not a hard clip: hits that coincide (a kick and a snare on one step) bend toward full
    scale instead of clipping."""
    fx = FX('S4T DRUM: drum synth for MATERIAL. C kick, D snare, F# closed hat, A# open hat, other notes toms. '
            '16 knobs: kick 1-4, snare 5-7, hats 8-10, toms 11-12, 13 Spread, 14 Level, 15 Velocity, 16 Tune.')
    p = fx.p
    k = {}
    for i, (label, init, fields) in enumerate(DRUM_KNOBS):
        k[label] = fx.scalar(label, init, index=i, default=init, **fields)
    tunef = chainobj(p, k['Tune'], 0, '/ 12', 't f')
    tunef = calc(p, [(tunef, 0)], 'pow(2, $f1)')

    def env(q, msg_text, *srcs):
        """A vline~ fired by a list into msg_text; returns (pack, vline~), the pack's inlet 0 hot."""
        pk = q.obj('pack' + ' f' * (1 + len(srcs)))
        for i, (o, outlet) in enumerate(srcs):
            q.connect(o, outlet, pk, i + 1)
        m, vl = q.msg(msg_text), q.obj('vline~')
        q.connect(pk, 0, m, 0)
        q.connect(m, 0, vl, 0)
        return pk, vl

    def squared(q, sig):
        sq = q.obj('*~')
        q.connect(sig, 0, sq, 0)
        q.connect(sig, 0, sq, 1)
        return sq

    def times(q, a, b):
        o = q.obj('*~')
        q.connect(a, 0, o, 0)
        q.connect(b, 0, o, 1)
        return o

    def ctl_times(q, sig, ctl, outlet=0):
        o = q.obj('*~ 0')
        q.connect(sig, 0, o, 0)
        q.connect(ctl, outlet, o, 1)
        return o

    def hit(vo, src, outlet, decay):
        """vo switches on when src's outlet fires (the parent object src: an amp, or a list), and off again `decay`
        (a knob) + 30 ms later. Returns a [t a b] whose outlet 0 then passes the message on."""
        q = vo.q
        t, bt, f = q.obj('t a b'), q.obj('t b b'), q.obj('f')
        q.connect(vo.ctl(src, outlet), 0, t, 0)
        q.connect(t, 1, bt, 0)
        vo.on(bt, 1)
        q.connect(vo.ctl(decay), 0, f, 1)
        q.connect(bt, 0, f, 0)
        vo.off_in(chainobj(q, f, 0, '+ 30'))
        return t

    def to_out(vo, sig, gain, pan_ctl=None, side=0):
        """sig x gain out to both sides; pan_ctl (Spread) moves it toward side (-1 left, 1 right)."""
        q = vo.q
        g = q.obj(f'*~ {gain}')
        q.connect(sig, 0, g, 0)
        if pan_ctl is None:
            vo.out(g)
            return
        far = calc(q, [(vo.ctl(pan_ctl), 0)], f'1 - $f1 * {abs(side) * 0.7:.3f}')
        gl, gr = q.obj('*~ 1'), q.obj('*~ 1')
        q.connect(g, 0, gl, 0)
        q.connect(g, 0, gr, 0)
        q.connect(far, 0, gl if side > 0 else gr, 1)
        vo.out(gl, sides='L')
        vo.out(gr, sides='R')

    # Notes: velocity to an amplitude first, then the note picks the part.
    n = fx.notein()
    sn = p.obj('stripnote')
    p.connect(n, 0, sn, 0)
    p.connect(n, 1, sn, 1)
    amp = calc(p, [(sn, 1), (k['Velocity'], 0)], '1 - $f2 + $f2 * $f1 / 127')
    nt = p.obj('t f f')
    p.connect(sn, 0, nt, 0)
    note = p.obj('f')
    p.connect(nt, 1, note, 1)
    pick = chainobj(p, nt, 0, 'mod 12', 'sel 0 2 6 10')
    bang_amp = []
    for i in range(5):
        ta = p.obj('t b')
        p.connect(pick, i, ta, 0)
        aa = p.obj('f')
        p.connect(amp, 0, aa, 1)
        p.connect(ta, 0, aa, 0)
        bang_amp.append(aa)
    out_l, out_r = p.obj('*~'), p.obj('*~')  # no argument: Level comes in as a signal
    lvl = fx.smooth(k['Level'], 0)
    p.connect(lvl, 0, out_l, 1)
    p.connect(lvl, 0, out_r, 1)
    catch_l, catch_r = catch_lr(p)
    p.connect(catch_l, 0, out_l, 0)
    p.connect(catch_r, 0, out_r, 0)
    bus = {}

    # Kick
    kv = Voice(p, 'kick', bus)
    q = kv.q
    kt = hit(kv, bang_amp[0], 0, k['KickDecay'])
    kpk, kenv = env(q, '$1 1, 0 $2 1', (kv.ctl(k['KickDecay']), 0))
    q.connect(kt, 0, kpk, 0)
    kp = q.obj('vline~')
    kpm = q.msg('1, 0 45 1')
    q.connect(kt, 0, kpm, 0)
    q.connect(kpm, 0, kp, 0)
    kfreq = calc(q, [(kv.ctl(k['KickTune']), 0), (kv.ctl(tunef), 0)], '$f1 * $f2')
    kpunch = chainobj(q, kv.ctl(k['KickPunch']), 0, '* 8')
    bend = chainobj(q, ctl_times(q, squared(q, kp), kpunch), 0, '+~ 1')
    kf = ctl_times(q, bend, kfreq)
    kosc = q.obj('osc~')
    q.connect(kf, 0, kosc, 0)
    reset = q.msg('0')
    q.connect(chainobj(q, kt, 0, 't b'), 0, reset, 0)
    q.connect(reset, 0, kosc, 1)
    kbody = times(q, kosc, squared(q, kenv))
    kg = chainobj(q, kv.ctl(k['KickDrive']), 0, '* 8', '+ 1')
    ksig = q.obj('sig~ 1')
    q.connect(kg, 0, ksig, 0)
    to_out(kv, chainobj(q, softclip(q, kbody, ksig), 0, '*~ 1.5'), 0.94)  # peaks at -2.5 dBFS at the start values

    # Snare
    sv = Voice(p, 'snare', bus)
    q = sv.q
    st = hit(sv, bang_amp[1], 0, k['SnareDecay'])
    sdec = sv.ctl(k['SnareDecay'])
    spk, senv = env(q, '$1 1, 0 $2 1', (chainobj(q, sdec, 0, '* 0.6'), 0))
    npk, nenv = env(q, '$1 1, 0 $2 1', (sdec, 0))
    q.connect(st, 0, spk, 0)
    q.connect(st, 0, npk, 0)
    sfreq = calc(q, [(sv.ctl(k['SnareTune']), 0), (sv.ctl(tunef), 0)], '$f1 * $f2', '$f1 * $f2 * 1.47')
    s1, s2 = q.obj('osc~'), q.obj('osc~')
    q.connect(sfreq, 1, s2, 0)
    q.connect(sfreq, 0, s1, 0)
    sbody = q.obj('*~ 0.6')
    q.connect(s1, 0, sbody, 0)
    s2g = q.obj('*~ 0.4')
    q.connect(s2, 0, s2g, 0)
    q.connect(s2g, 0, sbody, 0)
    snap = sv.ctl(k['SnareSnap'])
    bodyg = calc(q, [(snap, 0)], '1 - $f1 * 0.6')
    sb = ctl_times(q, times(q, sbody, squared(q, senv)), bodyg)
    noise = chainobj(q, q.obj('noise~'), 0, 'hip~ 1200', 'lop~ 9000')
    sn_sig = ctl_times(q, times(q, noise, squared(q, nenv)), snap)
    snare = q.obj('+~')
    q.connect(sb, 0, snare, 0)
    q.connect(sn_sig, 0, snare, 1)
    to_out(sv, snare, 0.88)

    # Hats: one metallic source, two envelopes; a closed hat chokes the open one.
    hv = Voice(p, 'hats', bus)
    q = hv.q
    ct = hit(hv, bang_amp[2], 0, k['HatDecay'])
    ot = hit(hv, bang_amp[3], 0, k['OpenDecay'])
    hfac = calc(q, [(hv.ctl(k['HatTone']), 0), (hv.ctl(tunef), 0)], '(0.8 + $f1 * 0.8) * $f2')
    metal = q.obj('*~ 0.16')
    for f in HAT_FREQS:
        fr = calc(q, [(hfac, 0)], f'$f1 * {f}')
        sq = chainobj(q, fr, 0, 'phasor~', 'cos~', '*~ 1000', 'clip~ -1 1')
        q.connect(sq, 0, metal, 0)
    hn = q.obj('*~ 0.5')
    q.connect(q.obj('noise~'), 0, hn, 0)
    q.connect(hn, 0, metal, 0)
    hcut = calc(q, [(hv.ctl(k['HatTone']), 0)], '4000 + $f1 * 8000')
    h1, h2 = q.obj('hip~ 6000'), q.obj('hip~ 6000')
    q.connect(metal, 0, h1, 0)
    q.connect(h1, 0, h2, 0)
    q.connect(hcut, 0, h1, 1)
    q.connect(hcut, 0, h2, 1)
    cpk, cenv = env(q, '$1 1, 0 $2 1', (hv.ctl(k['HatDecay']), 0))
    opk, oenv = env(q, '$1 1, 0 $2 1', (hv.ctl(k['OpenDecay']), 0))
    q.connect(ct, 0, cpk, 0)
    q.connect(ot, 0, opk, 0)
    choke = q.msg('0 5')
    q.connect(chainobj(q, ct, 0, 't b'), 0, choke, 0)
    q.connect(choke, 0, oenv, 0)
    henv = q.obj('+~')
    q.connect(squared(q, cenv), 0, henv, 0)
    q.connect(squared(q, oenv), 0, henv, 1)
    # hip~ can't go above sr / 2pi (7.6 kHz): from HatTone 0.45 up both are a plain difference, which leaves a
    # few percent of the metal's power. 4 (it was 0.9) puts the hats about 4 dB under the kick's peak.
    to_out(hv, times(q, h2, henv), 4, k['Spread'], 1)

    # Toms: two voices in turn, each a sine at the note's pitch, dropping by Bend.
    tc, tinc = p.obj('f 0'), p.obj('+ 1')
    tfb = p.obj('t f b')  # the note goes in first (cold), then the amp makes the list: amp, note
    p.connect(bang_amp[4], 0, tfb, 0)
    tl = p.obj('list append')
    p.connect(tfb, 1, note, 0)
    p.connect(note, 0, tl, 1)
    p.connect(tfb, 0, tl, 0)
    tsel = p.obj('t l b')
    p.connect(tl, 0, tsel, 0)
    p.connect(tsel, 1, tc, 0)
    p.connect(tc, 0, tinc, 0)
    p.connect(chainobj(p, tinc, 0, 'mod 2'), 0, tc, 1)
    tlp = p.obj('list prepend 0')
    p.connect(tc, 0, tlp, 1)
    p.connect(tsel, 0, tlp, 0)
    troute = chainobj(p, tlp, 0, 'route 0 1')
    for v, side in ((0, -1), (1, 1)):
        tv = Voice(p, f'tom{v + 1}', bus)
        q = tv.q
        tt = hit(tv, troute, v, k['TomDecay'])
        tu = chainobj(q, tt, 0, 'unpack f f')  # amp, note: the note (right) comes out first, setting the pitch
        tf = calc(q, [(chainobj(q, tu, 1, 'mtof'), 0), (tv.ctl(tunef), 0)], '$f1 * $f2')
        tpk, tenv = env(q, '$1 1, 0 $2 1', (tv.ctl(k['TomDecay']), 0))
        q.connect(tu, 0, tpk, 0)
        pb = q.obj('vline~')
        pbm = q.msg('1, 0 120 1')
        q.connect(tu, 0, pbm, 0)
        q.connect(pbm, 0, pb, 0)
        tbend = chainobj(q, tv.ctl(k['TomBend']), 0, '* 2')
        fb_ = chainobj(q, ctl_times(q, squared(q, pb), tbend), 0, '+~ 1')
        osc = q.obj('osc~')
        q.connect(ctl_times(q, fb_, tf), 0, osc, 0)
        to_out(tv, times(q, osc, squared(q, tenv)), 0.8, k['Spread'], side)
    for c, o in enumerate((out_l, out_r)):  # a soft knee: straight to 0.8, then 0.8 + e / (1 + 5|e|), e the excess
        lin = chainobj(p, o, 0, 'clip~ -0.8 0.8')
        ex, bent, y = p.obj('-~'), p.obj('/~'), p.obj('+~')
        p.connect(o, 0, ex, 0)
        p.connect(lin, 0, ex, 1)
        p.connect(ex, 0, bent, 0)
        p.connect(chainobj(p, ex, 0, 'abs~', '*~ 5', '+~ 1'), 0, bent, 1)
        p.connect(lin, 0, y, 0)
        p.connect(bent, 0, y, 1)
        p.connect(y, 0, fx.dac, c)
    return fx.finish()




def synth(voices=6, filt='vcf'):
    """A polyphonic synth for the MATERIAL slot. Each voice: two oscillators that morph from saw to square (the
    second detuned), a sub octave and noise, into poly_synth's filter and envelope."""
    fx = FX('S4T SYNTH: polyphonic synth for MATERIAL, played by MIDI notes on the track channel. 1 Wave, 2 Detune, '
            '3 Cutoff, 4 Reso, 5 Env, 6 Attack, 7 Decay, 8 Sustain, 9 Release, 10 Glide, 11 Sub, 12 Noise, '
            '13 Spread, 14 Level, 15 Octave, 16 Velocity.')
    p = fx.p
    k = knobs(fx, SYNTH_KNOBS)
    wave = fx.smooth(k['Wave'], 0)
    ratio = chainobj(p, k['Detune'], 0, '* 0.0288811', 'exp')  # 0-50 cents as a frequency ratio
    sub, noise_lv = fx.smooth(k['Sub'], 0), fx.smooth(k['Noise'], 0)
    noise = p.obj('noise~')
    nz = p.obj('*~')
    p.connect(noise, 0, nz, 0)
    p.connect(noise_lv, 0, nz, 1)

    def morph(vo, phasor):
        q = vo.q
        saw = chainobj(q, phasor, 0, '*~ 2', '-~ 1')
        sq = chainobj(q, phasor, 0, 'cos~', '*~ 1000', 'clip~ -1 1')
        d, w, o = q.obj('-~'), q.obj('*~'), q.obj('+~')
        q.connect(sq, 0, d, 0)
        q.connect(saw, 0, d, 1)
        q.connect(d, 0, w, 0)
        q.connect(vo.sig(wave), 0, w, 1)
        q.connect(w, 0, o, 0)
        q.connect(saw, 0, o, 1)
        return o

    def source(vo, freq, env, v):
        q = vo.q
        ph1 = chainobj(q, freq, 0, 'phasor~')
        osc1 = morph(vo, ph1)
        f2 = q.obj('*~ 1')
        q.connect(freq, 0, f2, 0)
        q.connect(vo.ctl(ratio), 0, f2, 1)
        ph2 = chainobj(q, f2, 0, 'phasor~')
        osc2 = morph(vo, ph2)
        ph3 = chainobj(q, freq, 0, '*~ 0.5', 'phasor~')
        sq = chainobj(q, ph3, 0, 'cos~', '*~ 1000', 'clip~ -1 1')
        subl = q.obj('*~')
        q.connect(sq, 0, subl, 0)
        q.connect(vo.sig(sub), 0, subl, 1)
        mix = q.obj('*~ 0.5')
        q.connect(osc1, 0, mix, 0)
        q.connect(osc2, 0, mix, 0)
        src = q.obj('+~')
        q.connect(mix, 0, src, 0)
        q.connect(subl, 0, src, 1)
        q.connect(vo.sig(nz), 0, src, 0)
        start_phases(q, v, [(ph1, 1), (ph2, 1), (ph3, 0.5)])
        return src

    poly_synth(fx, k, voices, source, filt, gain=SYNTH_LEVELS['SYNTH'])
    return fx.finish()


VOICE_GAIN = 0.8
PAN = [-1, 1, -0.6, 0.6, -0.2, 0.2]  # voices alternate sides, so a chord spreads both ways

# label, starting value, fields beyond 0-1. The order is the knob order. Values a project should store for a
# good first sound are the starting values (the S-4 starts a knob without a stored value at its minimum).
SYNTH_KNOBS = [('Wave', 0.2, {}), ('Detune', 0.25, {}), ('Cutoff', 0.45, {}), ('Reso', 0.3, {}), ('Env', 0.5, {}),
               ('Attack', 0.05, {}), ('Decay', 0.55, {}), ('Sustain', 0.5, {}), ('Release', 0.45, {}),
               ('Glide', 0.0, {}), ('Sub', 0.3, {}), ('Noise', 0.0, {}), ('Spread', 0.6, {}), ('Level', 0.8, {}),
               ('Octave', 0, {'min': -2, 'max': 2, 'step': 1}), ('Velocity', 0.5, {})]



# ---------- wavetables ----------
WT_SIZE, WT_FRAMES, WT_HARM = 512, 8, 40
WT_BANKS = ['BASIC', 'VOCAL', 'ORGAN', 'SYNC']
WT_POINTS = WT_SIZE + 3  # each frame keeps one guard point before and two after, for tabread4~


def bandlimit(samples, harmonics=WT_HARM):
    """Keep the first `harmonics` partials of one cycle (a plain DFT), softened with Lanczos sigma so the cut
    doesn't ring; no DC; peak 1."""
    n = len(samples)
    coef = []
    for h in range(1, harmonics + 1):
        a = sum(x * math.cos(2 * math.pi * h * i / n) for i, x in enumerate(samples)) * 2 / n
        b = sum(x * math.sin(2 * math.pi * h * i / n) for i, x in enumerate(samples)) * 2 / n
        sigma = 1.0 if h == 1 else math.sin(math.pi * h / (harmonics + 1)) / (math.pi * h / (harmonics + 1))
        coef.append((h, a * sigma, b * sigma))
    return additive([(h, a, b) for h, a, b in coef], n)


def additive(partials, n=WT_SIZE):
    """One cycle from (harmonic, cos amplitude, sin amplitude), normalised to peak 1."""
    out = [sum(a * math.cos(2 * math.pi * h * i / n) + b * math.sin(2 * math.pi * h * i / n)
               for h, a, b in partials) for i in range(n)]
    pk = max(abs(x) for x in out) or 1
    return [x / pk for x in out]


def wavetable_banks():
    """Four banks of eight frames, each a single cycle of WT_SIZE points with at most WT_HARM harmonics."""
    n = WT_SIZE
    sine = lambda h_amp: additive([(h, 0, a) for h, a in h_amp])
    pulse = lambda w: bandlimit([1.0 if i < w * n else -1.0 for i in range(n)])
    basic = [sine([(1, 1)]),
             sine([(h, (-1) ** ((h - 1) // 2) / h ** 2) for h in range(1, WT_HARM, 2)]),       # triangle
             sine([(h, 1 / h ** 1.6) for h in range(1, WT_HARM + 1)]),                          # soft saw
             bandlimit([1 - 2 * i / n for i in range(n)]),                                      # saw
             pulse(0.5), pulse(0.32), pulse(0.18), pulse(0.08)]

    vowels = [(730, 1090, 2440), (530, 1840, 2480), (270, 2290, 3010), (570, 840, 2410), (300, 870, 2240)]
    path = [0, 0.6, 1.2, 1.8, 2.4, 3.0, 3.5, 4.0]  # a -> e -> i -> o -> u

    def vowel(x):
        i = min(int(x), len(vowels) - 2)
        t = x - i
        f = [a + (b - a) * t for a, b in zip(vowels[i], vowels[i + 1])]
        f0 = 130.0
        return sine([(h, 0.15 / h + sum(g * math.exp(-((h * f0 - fr) / bw) ** 2)
                                        for fr, g, bw in zip(f, (1, 0.6, 0.3), (90, 120, 160))))
                     for h in range(1, WT_HARM + 1)])
    vocal = [vowel(x) for x in path]

    drawbars = [[1], [1, 2], [1, 3], [1, 2, 3], [1, 2, 3, 4], [1, 2, 4, 6, 8], [1, 3, 5, 6], [1, 2, 3, 4, 5, 6, 8]]
    organ = [sine([(h, 1.0) for h in d]) for d in drawbars]

    def sync(r):  # a saw restarted every cycle, running r times faster: a hard-sync sweep
        return bandlimit([1 - 2 * ((i * r / n) % 1.0) for i in range(n)])
    hsync = [sync(r) for r in (1.0, 1.5, 2.0, 2.5, 3.0, 3.6, 4.3, 5.2)]
    return [basic, vocal, organ, hsync]


def wavetable_messages():
    """Message-box texts that fill the table at load: '; s4t_wt START v v v ...', one per frame, with guards."""
    msgs = []
    for b, bank in enumerate(wavetable_banks()):
        for f, cyc in enumerate(bank):
            start = (b * WT_FRAMES + f) * WT_POINTS
            vals = [cyc[-1]] + cyc + [cyc[0], cyc[1]]
            msgs.append('; s4t_wt %d %s' % (start, ' '.join('%.4g' % v for v in vals)))
    return msgs


def wave(voices=6):
    """A wavetable synth for MATERIAL. Four banks of eight single-cycle frames (BASIC, VOCAL, ORGAN, SYNC), made
    here in Python and filled into a table at load. Position moves through a bank's frames with a smooth crossfade
    (two tabread4~ per oscillator), Sweep lets each voice's envelope move it, and a second oscillator is detuned
    against the first. Then poly_synth's filter and envelope."""
    fx = FX('S4T WAVE: wavetable synth for MATERIAL, played by MIDI notes on the track channel. 1 Table, 2 Position, '
            '3 Sweep, 4 Detune, 5 Cutoff, 6 Reso, 7 Env, 8 Attack, 9 Decay, 10 Sustain, 11 Release, 12 Glide, '
            '13 Spread, 14 Level, 15 Octave, 16 Velocity.')
    p = fx.p
    p.obj(f'table s4t_wt {len(WT_BANKS) * WT_FRAMES * WT_POINTS}')
    for m in wavetable_messages():
        p.connect(fx.lb, 0, p.msg(m), 0)
    k = knobs(fx, WAVE_KNOBS)
    position = chainobj(p, fx.smooth(k['Position'], 0, 30), 0, f'*~ {WT_FRAMES - 1}')
    sweep = chainobj(p, k['Sweep'], 0, f'* {WT_FRAMES - 1}')
    bank = chainobj(p, k['Table'], 0, f'* {WT_FRAMES * WT_POINTS}', '+ 1')  # + 1: past the first guard point
    ratio = chainobj(p, k['Detune'], 0, '* 0.0173287', 'exp')  # 0-30 cents

    def osc(q, freq, base, frac):
        """One oscillator: its output and its phasor~."""
        ph = chainobj(q, freq, 0, 'phasor~')
        idx = chainobj(q, ph, 0, f'*~ {WT_SIZE}')
        a = q.obj('+~')
        q.connect(idx, 0, a, 0)
        q.connect(base, 0, a, 1)
        ra = chainobj(q, a, 0, 'tabread4~ s4t_wt')
        rb = chainobj(q, a, 0, f'+~ {WT_POINTS}', 'tabread4~ s4t_wt')
        d, w, o = q.obj('-~'), q.obj('*~'), q.obj('+~')
        q.connect(rb, 0, d, 0)
        q.connect(ra, 0, d, 1)
        q.connect(d, 0, w, 0)
        q.connect(frac, 0, w, 1)
        q.connect(w, 0, o, 0)
        q.connect(ra, 0, o, 1)
        return o, ph

    def source(vo, freq, env, v):
        q = vo.q
        sw = q.obj('*~ 0')
        q.connect(env, 0, sw, 0)
        q.connect(vo.ctl(sweep), 0, sw, 1)
        pos = q.obj('+~')
        q.connect(vo.sig(position), 0, pos, 0)
        q.connect(sw, 0, pos, 1)
        pos = chainobj(q, pos, 0, f'clip~ 0 {WT_FRAMES - 1 - 0.001}')
        frac = chainobj(q, pos, 0, 'wrap~')
        whole = q.obj('-~')
        q.connect(pos, 0, whole, 0)
        q.connect(frac, 0, whole, 1)
        base = chainobj(q, whole, 0, f'*~ {WT_POINTS}')
        base2 = q.obj('+~ 0')
        q.connect(base, 0, base2, 0)
        q.connect(vo.ctl(bank), 0, base2, 1)
        f2 = q.obj('*~ 1')
        q.connect(freq, 0, f2, 0)
        q.connect(vo.ctl(ratio), 0, f2, 1)
        mix = q.obj('*~ 0.8')
        o1, ph1 = osc(q, freq, base2, frac)
        q.connect(o1, 0, mix, 0)
        o2, ph2 = osc(q, f2, base2, frac)
        q.connect(o2, 0, mix, 0)
        start_phases(q, v, [(ph1, 1), (ph2, 1)])
        return mix

    poly_synth(fx, k, voices, source, gain=SYNTH_LEVELS['WAVE'])
    return fx.finish()


WAVE_KNOBS = [('Table', 0, {'states': WT_BANKS}), ('Position', 0.3, {}), ('Sweep', 0.2, {'min': -1, 'max': 1}),
              ('Detune', 0.3, {}), ('Cutoff', 0.6, {}), ('Reso', 0.2, {}), ('Env', 0.3, {}), ('Attack', 0.05, {}),
              ('Decay', 0.5, {}), ('Sustain', 0.6, {}), ('Release', 0.45, {}), ('Glide', 0.0, {}),
              ('Spread', 0.6, {}), ('Level', 0.8, {}), ('Octave', 0, {'min': -2, 'max': 2, 'step': 1}),
              ('Velocity', 0.5, {})]



def shift():
    """A pitch shifter after Pd's own example G09 (BSD): a delay line read by two taps whose delay ramps with a
    phasor, each faded in and out by a half-sine window, half a cycle apart. The phasor's rate (1 - ratio) /
    window sets the transposition. Feedback sends the shifted sound back in, through a gentle low-pass: at +12 it
    climbs in octaves (a shimmer). A soft knee on the shifted sound keeps that build-up under full scale. Mix is
    equal power: the shifted sound is another pitch, so at 0.5 both sit 3 dB down and the sum keeps the input's
    level; a second soft knee on the sum keeps a shimmer or a hot input plus its octave under full scale there.
    MIDI notes on the track's channel set Pitch relative to middle C."""
    fx = FX('S4T SHIFT: pitch shifter. 1 Pitch, 2 Fine, 3 Window, 4 Feedback, 5 Mix. MIDI notes set the pitch from C4.')
    p = fx.p
    pitch = fx.param('Pitch', 12, index=0, min=-24, max=24, default=12, step=1, unit='st')
    fine = fx.param('Fine', 0, index=1, min=-1, max=1, default=0, unit='st')
    window = fx.scalar('Window', 60, index=2, min=20, max=150, default=60, unit='ms')
    fb = fx.param('Feedback', 0, index=3, min=0, max=0.9, default=0)
    mix = fx.param('Mix', 0.5, index=4, min=0, max=1, default=0.5)
    strip = p.obj('stripnote')
    p.connect(fx.notein(), 0, strip, 0)
    p.connect(fx.notein(), 1, strip, 1)
    m = p.msg('$1 $1')
    p.connect(chainobj(p, strip, 0, '- 60'), 0, m, 0)
    p.connect(m, 0, p.obj('s ' + FX.inner('Pitch_values')), 0)
    win = fx.smooth(window, 0, 50)

    def knee(src, at, k):
        """src as it is up to +-at, above that at plus r / (1 + k r) for the r over it: never past at + 1 / k"""
        lim = chainobj(p, src, 0, f'clip~ -{at:g} {at:g}')
        over = p.obj('-~')
        p.connect(src, 0, over, 0)
        p.connect(lim, 0, over, 1)
        soft = p.obj('/~')
        p.connect(over, 0, soft, 0)
        p.connect(chainobj(p, over, 0, 'abs~', f'*~ {k:g}', '+~ 1'), 0, soft, 1)
        y = p.obj('+~')
        p.connect(lim, 0, y, 0)
        p.connect(soft, 0, y, 1)
        return y
    for c, line in ((0, '$0-shL'), (1, '$0-shR')):
        st = p.obj('+~')
        p.connect(fx.smooth(pitch, c, 20), 0, st, 0)
        p.connect(fx.smooth(fine, c, 20), 0, st, 1)
        ratio = chainobj(p, st, 0, '*~ 0.0577623', 'exp~')  # 2 ^ (semitones / 12)
        rate = chainobj(p, ratio, 0, '*~ -1', '+~ 1', '*~ 1000')
        hz = p.obj('/~')
        p.connect(rate, 0, hz, 0)
        p.connect(win, 0, hz, 1)
        ph = chainobj(p, hz, 0, 'phasor~')
        out = p.obj('+~')
        for shift_by in (0, 0.5):
            pos = ph if not shift_by else chainobj(p, ph, 0, '+~ 0.5', 'wrap~')
            dl = p.obj('*~')
            p.connect(pos, 0, dl, 0)
            p.connect(win, 0, dl, 1)
            tap = chainobj(p, dl, 0, '+~ 1.5', f'delread4~ {line}')  # 1.5 ms: more than a 64-sample block
            # a Hann window (the half-sine squared): the two taps' windows add up to exactly 1, so the shifter
            # has no gain of its own and Feedback below 1 can't build up (the half-sine alone summed to 1.41)
            half = chainobj(p, pos, 0, '-~ 0.5', '*~ 0.5', 'cos~')
            wnd = p.obj('*~')
            p.connect(half, 0, wnd, 0)
            p.connect(half, 0, wnd, 1)
            g = p.obj('*~')
            p.connect(tap, 0, g, 0)
            p.connect(wnd, 0, g, 1)
            p.connect(g, 0, out, 0)
        # a soft knee on the shifted sound, for the mix and the loop alike, so never past 1. At Feedback 0.9 a held
        # tone used to build the loop up to its clip~ -2 2 and the output to +6 dBFS; now the shimmer rounds off
        wet = knee(out, 0.8, 5)
        back = p.obj('*~')
        p.connect(chainobj(p, wet, 0, 'lop~ 7000'), 0, back, 0)
        p.connect(fx.smooth(fb, c, 20), 0, back, 1)
        w = p.obj('+~')
        p.connect(fx.adc, c, w, 0)
        p.connect(back, 0, w, 1)
        p.connect(chainobj(p, w, 0, 'clip~ -2 2'), 0, p.obj(f'delwrite~ {line} 400'), 0)
        # equal power, not the crossfade: that put dry and shifted 6 dB down each at Mix 0.5, 3.9 dB under the
        # input. Written out here rather than by fx.mix_out, for a second knee on the sum: at Mix 0.5 the dry and
        # a shimmer built up by Feedback, or a 0 dBFS pad and its octave, add up past full scale (+0.8 and +1.7
        # dBFS). It leaves anything under 0.9 (-0.9 dBFS) alone: a -3 dBFS input at Mix 0 passes untouched
        gw_e, gd_e = FX.MIX_LAWS['power']
        tf = chainobj(p, mix, c, 't f f')
        gw = fx.smooth(chainobj(p, tf, 1, 'expr ' + gw_e), 0)  # sin and cos: no commas to escape
        gd = fx.smooth(chainobj(p, tf, 0, 'expr ' + gd_e), 0)
        wg, dg, s = p.obj('*~'), p.obj('*~'), p.obj('+~')
        p.connect(wet, 0, wg, 0)
        p.connect(gw, 0, wg, 1)
        p.connect(fx.adc, c, dg, 0)
        p.connect(gd, 0, dg, 1)
        p.connect(wg, 0, s, 0)
        p.connect(dg, 0, s, 1)
        p.connect(knee(s, 0.9, 10), 0, fx.dac, c)
    return fx.finish()




def steps():
    """S4T STEPS, a USER modulator: a random step sequence in the manner of a Turing machine. The S-4 reads a USER
    modulator's audio output as its value (S4T LFO, 2026-12-05), so the steps go out on dac~ (-1 to 1, times
    Amount, plus Offset). Seed picks the pattern, so a project's stored knobs bring the same pattern back
    (array_data doesn't save). Change is the chance, each step, that the step just played is replaced. No clock
    reaches a plugin, so BPM is a knob; the pattern restarts from step 1 when the S-4 starts playing (_playhead), so
    it stays in step at the project's tempo. Knobs: 1 BPM, 2 Div, 3 Length, 4 Change, 5 Smooth, 6 Seed, 7 Amount,
    8 Offset (a modulator has eight). They go through FX's start hold, as the effects' knobs do: a fresh pick (each
    knob at its minimum or 0, so Amount 0, which moved nothing) keeps the starting values below, and a project's stored values apply."""
    fx = FX('S4T STEPS: random step modulator. 1 BPM, 2 Div, 3 Length, 4 Change, 5 Smooth, 6 Seed, 7 Amount, 8 Offset.')
    p = fx.p
    p.obj('table $0-steps 16')
    r = {'BPM': fx.scalar('BPM', 120, index=0, min=40, max=240, default=120, step=1),
         'Div': fx.scalar('Div', 2, index=1, states=['1/4', '1/8', '1/16', '1/32'], default=2),
         'Length': fx.scalar('Length', 8, index=2, min=2, max=16, default=8, step=1),
         'Change': fx.scalar('Change', 0, index=3, min=0, max=1, default=0),
         'Smooth': fx.scalar('Smooth', 0, index=4, min=0, max=1, default=0),
         'Seed': fx.scalar('Seed', 1, index=5, min=0, max=127, default=1, step=1),
         'Amount': fx.scalar('Amount', 1, index=6, min=0, max=1, default=1),
         'Offset': fx.scalar('Offset', 0, index=7, min=-1, max=1, default=0)}

    # Step time in ms = 60000 / BPM / (1, 2, 4, 8). A new BPM sets the beat; a new Div re-sends it. The hold has
    # already rounded BPM, Div and Length to their steps.
    beat, swp = p.obj('/ 60000'), p.obj('swap 60000')  # swap sends BPM (right) first, then 60000 (left)
    p.connect(r['BPM'], 0, swp, 0)
    p.connect(swp, 1, beat, 1)
    p.connect(swp, 0, beat, 0)
    per = p.obj('/ 4')
    p.connect(beat, 0, per, 0)
    divs = chainobj(p, r['Div'], 0, 'sel 0 1 2 3')
    tdiv = p.obj('t b f')
    for i, d in enumerate((1, 2, 4, 8)):
        m = p.msg(str(d))
        p.connect(divs, i, m, 0)
        p.connect(m, 0, tdiv, 0)
    p.connect(tdiv, 1, per, 1)
    p.connect(tdiv, 0, beat, 0)  # a bang re-sends the last beat through the new Div
    met = p.obj('metro 125')
    p.connect(per, 0, met, 1)

    # Pattern: a new Seed seeds the generator and refills 16 steps with values from -1 to 1.
    seed_t = p.obj('t b f')
    p.connect(r['Seed'], 0, seed_t, 0)
    rnd = p.obj('random 2001')
    seedmsg = p.msg('seed $1')
    p.connect(seed_t, 1, seedmsg, 0)
    p.connect(seedmsg, 0, rnd, 0)
    fill = p.obj('t b b')
    p.connect(seed_t, 0, fill, 0)
    zero, m16, loop = p.msg('0'), p.msg('16'), p.obj('until')
    cnt, inc = p.obj('f'), p.obj('+ 1')
    p.connect(fill, 1, zero, 0)
    p.connect(zero, 0, cnt, 1)
    p.connect(fill, 0, m16, 0)
    p.connect(m16, 0, loop, 0)
    p.connect(loop, 0, cnt, 0)
    p.connect(cnt, 0, inc, 0)
    p.connect(inc, 0, cnt, 1)
    idx = p.obj('t b f')
    p.connect(cnt, 0, idx, 0)
    wr = p.obj('tabwrite $0-steps')
    p.connect(idx, 1, wr, 1)
    p.connect(idx, 0, rnd, 0)
    p.connect(chainobj(p, rnd, 0, '- 1000', '/ 1000'), 0, wr, 0)

    # Each tick: play the current step, maybe replace it (Change), move on (mod Length).
    pos, nxt, md = p.obj('f 0'), p.obj('+ 1'), p.obj('mod 8')
    p.connect(met, 0, pos, 0)
    p.connect(pos, 0, nxt, 0)
    p.connect(r['Length'], 0, md, 1)
    p.connect(nxt, 0, md, 0)
    p.connect(md, 0, pos, 1)
    step = p.obj('t f f')
    p.connect(pos, 0, step, 0)
    rd = p.obj('tabread $0-steps')
    p.connect(step, 1, rd, 0)  # read first, then maybe replace it for the next time round
    tchg = p.obj('t b f')
    p.connect(step, 0, tchg, 0)
    store_i = p.obj('f')
    p.connect(tchg, 1, store_i, 1)
    chance, thr = p.obj('random 1000'), p.obj('<')
    p.connect(tchg, 0, chance, 0)
    p.connect(chainobj(p, r['Change'], 0, '* 1000'), 0, thr, 1)
    p.connect(chance, 0, thr, 0)
    p.connect(chainobj(p, thr, 0, 'sel 1'), 0, store_i, 0)
    wi = p.obj('t b f')
    p.connect(store_i, 0, wi, 0)
    wr2, rnd2 = p.obj('tabwrite $0-steps'), p.obj('random 2001')
    p.connect(wi, 1, wr2, 1)
    p.connect(wi, 0, rnd2, 0)
    p.connect(chainobj(p, rnd2, 0, '- 1000', '/ 1000'), 0, wr2, 0)

    # Output: the step, slewed over Smooth x the step time, x Amount, + Offset
    slew, newper = p.obj('* 0'), p.obj('t b f')  # a new step time recomputes it too, whichever knob comes first
    p.connect(per, 0, newper, 0)
    p.connect(newper, 1, slew, 1)
    p.connect(newper, 0, slew, 0)
    p.connect(r['Smooth'], 0, slew, 0)
    sm = p.obj('pack f f')
    p.connect(slew, 0, sm, 1)
    p.connect(rd, 0, sm, 0)
    lm, ln = p.msg('$1 $2'), p.obj('line~')
    p.connect(sm, 0, lm, 0)
    p.connect(lm, 0, ln, 0)
    amt, off = p.obj('*~ 1'), p.obj('+~ 0')
    p.connect(ln, 0, amt, 0)
    p.connect(r['Amount'], 0, amt, 1)
    p.connect(amt, 0, off, 0)
    p.connect(r['Offset'], 0, off, 1)
    out = chainobj(p, off, 0, 'clip~ -1 1')
    p.connect(out, 0, fx.dac, 0)
    p.connect(out, 0, fx.dac, 1)

    # Transport: back to step 1 when the S-4 starts; the clock runs only while it plays.
    play = chainobj(p, p.obj('r _playhead'), 0, 'list trim', 'route playing', 'change')
    tp = p.obj('t f f')
    p.connect(play, 0, tp, 0)
    restart = chainobj(p, tp, 1, 'sel 1')
    z = p.msg('0')
    p.connect(restart, 0, z, 0)
    p.connect(z, 0, pos, 1)
    p.connect(tp, 0, met, 0)

    # A modulator seems to get its knobs only once the S-4 plays, so the hold can end 50 ms into the pattern, with a
    # clock started at the starting BPM and Div. If it ends while playing, the clock goes back on the grid of the
    # knobs as they are now, counted from the start: the step due now plays (from the table as it is now), and the
    # next comes on time. A change of transport cancels it.
    since, playing = p.obj('timer'), p.obj('spigot')
    p.connect(restart, 0, since, 0)
    p.connect(tp, 0, playing, 1)
    p.connect(p.obj('r $0-pass'), 0, playing, 0)
    p.connect(chainobj(p, playing, 0, 't b'), 0, since, 1)  # [timer] takes a bang only
    due = expr(p, 'floor($f1 / $f2)', '$f2 * (floor($f1 / $f2) + 1) - $f1')  # the step due now; ms to the next
    p.connect(since, 0, due, 0)
    p.connect(per, 0, due, 1)
    wait, halt, later = p.obj('t f b'), p.msg('stop'), p.obj('delay')
    p.connect(due, 1, wait, 0)
    p.connect(wait, 1, halt, 0)
    p.connect(halt, 0, met, 0)
    p.connect(wait, 0, later, 0)
    p.connect(later, 0, met, 0)
    now = p.obj('t b f')
    p.connect(due, 0, now, 0)
    p.connect(now, 1, md, 0)
    p.connect(now, 0, pos, 0)
    cancel = p.msg('stop')
    p.connect(play, 0, cancel, 0)
    p.connect(cancel, 0, later, 0)
    return fx.finish()


def modprobe():
    """S4T MODPROBE, a USER modulator test: prints (Pd: MODPROBE ...) the values on adc~ 1-6, at load and for three
    seconds after the S-4 starts playing, to see whether a modulator gets the S-4's clock as input. Outputs 0."""
    p = Patch()
    p.text('S4T MODPROBE: prints a USER modulator input. device/user-plugins/make_plugins.py')
    lb = p.obj('loadbang')
    p.chain(lb, p.msg('s4tools modprobe loaded'), p.obj('print MODPROBE'))
    printer(p, '_torso_track', 'MODPROBE track')
    adc = p.obj('adc~ 1 2 3 4 5 6')
    snaps = [p.obj('snapshot~') for _ in range(6)]
    tb, sp = p.obj('t b b b b b b'), p.obj('pack f f f f f f')
    for i, s_ in enumerate(snaps):
        p.connect(adc, i, s_, 0)
        p.connect(tb, i, s_, 0)
        p.connect(s_, 0, sp, i)
    p.connect(sp, 0, p.obj('print MODPROBE adc1-6'), 0)
    met, stop = p.obj('metro 500'), p.obj('del 3000')
    p.connect(met, 0, tb, 0)
    go = chainobj(p, p.obj('r _playhead'), 0, 'list trim', 'route playing', 'change', 'sel 1')
    for src in (lb, go):
        p.connect(src, 0, met, 0)
        p.connect(src, 0, stop, 0)
    sm = p.msg('stop')
    p.connect(stop, 0, sm, 0)
    p.connect(sm, 0, met, 0)
    p.connect(p.obj('sig~ 0'), 0, p.obj('dac~ 1 2'), 0)
    return p


def lab():
    """S4T LAB: one load tests what a probe can't see from outside. Passes the sound through and prints to the
    log (Pd: LAB ...):
    - the values on adc~ channels 3-8 (does the slot get the S-4's clock, which JACK feeds into every track?),
    - counts of MIDI realtime bytes (clock 248, start 250, stop 252) and raw MIDI bytes,
    - every CC, pitch bend, aftertouch and program change,
    - notes, and echoes each as a note a fifth up on channel 1 with [noteout 1] (does a plugin's MIDI reach the
      S-4, and does it play track 1?),
    - three knobs: Lev2 declares a `value` (does it set the knob?), Rate2 declares two `mode`s, Pos2 is stored
      in the project (does a stored value reach _values?).
    Reports come 1, 2 and 3 s after load, on every note, and on the square button."""
    p = Patch()
    p.text('S4T LAB: prints what the slot gets. device/user-plugins/make_plugins.py')
    lb = p.obj('loadbang')
    p.chain(lb, p.msg('s4tools lab loaded'), p.obj('print LAB'))
    adc, dac = p.obj('adc~ 1 2 3 4 5 6 7 8'), p.obj('dac~ 1 2')
    p.connect(adc, 0, dac, 0)
    p.connect(adc, 1, dac, 1)
    printer(p, '_torso_track', 'LAB track')

    # Reports
    report = p.obj('t b b b')
    snaps = [p.obj('snapshot~') for _ in range(6)]
    for i, s in enumerate(snaps):
        p.connect(adc, i + 2, s, 0)
    tb = p.obj('t b b b b b b')
    sp = p.obj('pack f f f f f f')
    for i, s in enumerate(snaps):
        p.connect(tb, i, s, 0)
        p.connect(s, 0, sp, i)
    p.connect(sp, 0, p.obj('print LAB adc3-8'), 0)
    p.connect(report, 2, tb, 0)

    def counter(src, outlet, label):
        tf, cnt, inc, last = p.obj('t f b'), p.obj('f 0'), p.obj('+ 1'), p.obj('f')
        p.connect(src, outlet, tf, 0)
        p.connect(tf, 1, cnt, 0)
        p.connect(cnt, 0, inc, 0)
        p.connect(inc, 0, cnt, 1)
        p.connect(tf, 0, last, 1)
        rb, pk, shown = p.obj('t b b'), p.obj('pack f f'), p.obj('f')
        p.connect(inc, 0, shown, 1)
        p.connect(rb, 1, last, 0)
        p.connect(last, 0, pk, 1)
        p.connect(rb, 0, shown, 0)
        p.connect(shown, 0, pk, 0)
        p.connect(pk, 0, p.obj(f'print LAB {label} count+last'), 0)
        return rb

    p.connect(report, 1, counter(p.obj('midirealtimein'), 0, 'realtime'), 0)
    p.connect(report, 0, counter(p.obj('midiin'), 0, 'midiin'), 0)
    met = p.obj('metro 1000')
    stop = p.obj('del 3500')
    p.connect(lb, 0, met, 0)
    p.connect(lb, 0, stop, 0)
    stopmsg = p.msg('stop')
    p.connect(stop, 0, stopmsg, 0)
    p.connect(stopmsg, 0, met, 0)
    p.connect(met, 0, report, 0)

    # MIDI in
    for obj, n, label in [('ctlin', 3, 'cc'), ('bendin', 2, 'bend'), ('touchin', 2, 'touch'),
                          ('polytouchin', 3, 'polytouch'), ('pgmin', 2, 'pgm')]:
        o, pk = p.obj(obj), p.obj('pack ' + ' '.join('f' * n))
        for i in range(n):
            p.connect(o, i, pk, i)
        p.connect(pk, 0, p.obj(f'print LAB {label}'), 0)
    n = p.obj('notein')
    npk = p.obj('pack f f f')
    for i in range(3):
        p.connect(n, i, npk, i)
    p.connect(npk, 0, p.obj('print LAB note'), 0)
    p.connect(npk, 0, report, 0)
    out = p.obj('noteout 1')
    p.connect(n, 1, out, 1)
    up = chainobj(p, n, 0, 'moses 100', '+ 7')
    p.connect(up, 0, out, 0)

    # Knobs
    params = (p.control('param', 'Lev2', index=0, min=0, max=1, default=0.25, value=0.75)
              + p.control('param', 'Rate2', index=1, min=1, max=20, default=6, unit='Hz')
              + ['list Rate2 mode SYNC', 'list Rate2 mode FREE']
              + p.control('param', 'Pos2', index=2, min=0, max=1, default=0.5))
    p.declare('_torso_param', params, lb)
    for name in ('Lev2', 'Rate2', 'Pos2'):
        for suffix in ('', '_values', '_mode'):
            printer(p, name + suffix, 'LAB ' + name + suffix)
    p.declare('_torso_action', p.control('action', 'Tog', index=0, states=['OFF', 'ON'], default=0)
              + p.control('action', 'Rep', index=1), lb)
    printer(p, 'Tog', 'LAB Tog')
    p.connect(printer(p, 'Rep', 'LAB Rep'), 0, report, 0)
    return p


def lfo():
    """S4T LFO: a test for the USER modulator. A sine on dac~ 1 and 2 at Rate Hz (knob 1), scaled by Depth (knob
    2), in case the S-4 reads a modulator plugin's audio output as its value. Prints what it gets (Pd: LFO ...)."""
    p = Patch()
    p.text('S4T LFO: test modulator. 1 Rate, 2 Depth. device/user-plugins/make_plugins.py')
    lb = p.obj('loadbang')
    p.chain(lb, p.msg('s4tools lfo loaded'), p.obj('print LFO'))
    printer(p, '_torso_track', 'LFO track')
    p.declare('_torso_param', p.control('param', 'Rate', index=0, min=0.1, max=10, default=1, unit='Hz')
              + p.control('param', 'Depth', index=1, min=0, max=1, default=1), lb)
    for name in ('Rate', 'Rate_values', 'Depth'):
        printer(p, name, 'LFO ' + name)
    rate, depth = p.obj('r Rate'), p.obj('r Depth')
    p.chain(lb, p.msg('1'), p.obj('s Rate'))
    p.chain(lb, p.msg('1'), p.obj('s Depth'))
    osc, g, dac = p.obj('osc~ 1'), p.obj('*~ 1'), p.obj('dac~ 1 2')
    p.connect(rate, 0, osc, 0)
    p.connect(depth, 0, g, 1)
    p.connect(osc, 0, g, 0)
    p.connect(g, 0, dac, 0)
    p.connect(g, 0, dac, 1)
    return p


EFFECTS = [
    ('S4T_TREMOLO', tremolo, 'S4T TREMOLO', 'Stereo tremolo. 1 Rate, 2 Depth, 3 Shape, 4 Phase.'),
    ('S4T_CRUSH', crush, 'S4T CRUSH', 'Bitcrusher. 1 Bits, 2 Down, 3 Drive, 4 Mix.'),
    ('S4T_COMB', comb, 'S4T COMB', 'Tuned comb resonator, playable from MIDI. 1 Note, 2 Feedback, 3 Damp, 4 Mix.'),
    ('S4T_FREEZE', freeze, 'S4T FREEZE', 'Freeze / repeat. 1 Length, 2 Decay, 3 Mix; triangle freezes.'),
    ('S4T_TAPE', tape, 'S4T TAPE', 'Wow, flutter and saturation. 1 Wow, 2 Flutter, 3 Drive, 4 Tone, 5 Mix.'),
    ('S4T_RING', ring, 'S4T RING', 'Ring modulator, playable from MIDI. 1 Note, 2 Fine, 3 Shape, 4 Mix.'),
    ('S4T_CHORUS', chorus, 'S4T CHORUS', 'Stereo chorus. 1 Rate, 2 Depth, 3 Width, 4 Mix.'),
    ('S4T_SHIFT', shift, 'S4T SHIFT', 'Pitch shifter with feedback (shimmer). 1 Pitch, 2 Fine, 3 Window, 4 Feedback, 5 Mix.'),
    ('S4T_VERB', verb, 'S4T VERB', 'Freeverb (public domain). 1 Size, 2 Damp, 3 Width, 4 Mix, 5 Pre-delay; triangle freezes.'),
    ('S4T_DELAY', delay, 'S4T DELAY', 'Ping-pong tape delay. 1 BPM, 2 Div, 3 Feedback, 4 Ping, 5 Tone, 6 Drive, 7 Wobble, 8 Mix; triangle holds.'),
    ('S4T_CLOUD', cloud, 'S4T CLOUD', 'Granular cloud. 1 Position, 2 Size, 3 Density, 4 Pitch, 5 Spray, 6 Wander, 7 Width, 8 Feedback, 9 Mix; triangle freezes.'),
]


def write_plugin(out, name, patch, meta, files=None):
    d = os.path.join(out, f'{name}.torsoplugin')
    os.makedirs(d, exist_ok=True)
    patch.save(os.path.join(d, f'{name}.pd'))
    with open(os.path.join(d, 'metadata.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(dict(meta, main_plugin_file=f'{name}.pd'), f, indent=2)
        f.write('\n')
    for fname, text in (files or {}).items():
        with open(os.path.join(d, fname), 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
    return d


RELEASE_DIR = os.path.normpath(os.path.join(HERE, '..', '..', 'plugins'))   # the pack, as the site serves it

# The pack: what each plugin is for, as the site and its pack.json list them. Effects go in GRANULAR, FILTER, COLOR
# or SPACE, instruments in MATERIAL, modulators in a modulator slot.
INSTRUMENTS = {
    'S4T_SYNTH': (synth, 'Polyphonic synth for MATERIAL, played from MIDI. 16 knobs.',
                  'A six-voice analogue-style synth: saw to square, filter, envelopes, glide, sub and noise.'),
    'S4T_WAVE': (wave, 'Wavetable synth for MATERIAL, played from MIDI. 4 banks of 8 frames, 16 knobs.',
                 'A six-voice wavetable synth: four banks of eight frames (basic, vocal, organ, sync) to sweep through.'),
    'S4T_FM': (fm, 'FM synth for MATERIAL, played from MIDI. 16 knobs.',
               'A six-voice FM synth: bells, keys and basses from two sines, with an envelope on the brightness.'),
    'S4T_DRUM': (drum, 'Drum synth for MATERIAL: C kick, D snare, F# and A# hats, other notes toms. 16 knobs.',
                 'A drum synth: kick on C, snare on D, hats on F# and A#, and every other note a tuned tom.'),
}
MODULATORS = {
    'S4T_STEPS': (steps, 'USER modulator: random steps, Turing-machine style. 1 BPM, 2 Div, 3 Length, 4 Change, '
                  '5 Smooth, 6 Seed, 7 Amount, 8 Offset.',
                  'A random step sequence that repeats, Turing-machine style: Change lets it mutate, Seed brings a '
                  'pattern back.'),
}
ABOUT = {
    'S4T_TREMOLO': 'Stereo tremolo in sine, triangle or square, with the right side offset for movement.',
    'S4T_CRUSH': 'Bit and sample-rate reduction with drive, from gentle grit to broken.',
    'S4T_COMB': 'A tuned comb resonator: play its note from MIDI and the track rings in key.',
    'S4T_FREEZE': 'Catches the last moment and repeats it; the triangle button or a held note freezes.',
    'S4T_TAPE': 'Wow, flutter, saturation and tone, like a worn tape machine.',
    'S4T_RING': 'A ring modulator, playable from MIDI, for bells and metal.',
    'S4T_CHORUS': 'Two swept voices per side for a wide, moving chorus.',
    'S4T_SHIFT': 'A pitch shifter; with feedback at +12 it climbs into a shimmer.',
    'S4T_VERB': 'Freeverb: a smooth stereo reverb with pre-delay; the triangle button freezes the tail.',
    'S4T_DELAY': 'A ping-pong tape delay with tone, drive and wobble; the triangle button holds the loop.',
    'S4T_CLOUD': 'A granular cloud from the last four seconds: position, size, density, pitch, spray.',
}


def manifest_entry(name, kind, patch, meta, files):
    """A plugin's entry in pack.json: what the site needs to install it, put it in a project and show its knobs."""
    params, actions = [], []
    for k, label, fields in patch.controls:
        c = {'label': label}
        c.update({f: v for f, v in fields.items()})
        (params if k == 'param' else actions).append(c)
    params.sort(key=lambda c: c.get('index', 99))
    actions.sort(key=lambda c: c.get('index', 99))
    h = hashlib.sha256()
    for f in files:
        h.update(f.encode() + b'\0')
        with open(os.path.join(RELEASE_DIR, f'{name}.torsoplugin', f), 'rb') as fh:
            h.update(fh.read())
    return {'id': name, 'name': meta['name'], 'kind': kind, 'about': ABOUT.get(name) or meta['about'],
            'description': meta['description'], 'files': files, 'params': params, 'actions': actions,
            'hash': h.hexdigest()[:16]}


def write_pack(out):
    """The release plugins into out, and out/pack.json listing them."""
    pack = []
    built = [(n, 'effect', b, t, d) for n, b, t, d in EFFECTS]
    built += [(n, 'material', b, n.replace('_', ' '), d) for n, (b, d, _) in INSTRUMENTS.items()]
    built += [(n, 'modulator', b, n.replace('_', ' '), d) for n, (b, d, _) in MODULATORS.items()]
    for tag, about, vals, decay_max, parts, line in reverbs.CONV:   # after the effects: a patch around an external
        knobs = reverbs.conv_knobs(vals, decay_max)
        built.append((f'S4T_{tag}', 'effect', lambda t=tag, a=about, k=knobs: reverbs.conv_patch(t, a, k),
                      f'S4T {tag}', reverbs.description(tag, about, knobs)))
    for name, kind, build, title, desc in built:
        patch = build()
        meta = {'name': title, 'creator': 's4tools', 'description': desc}
        files = {f'{name}.glsl': picture(name, patch.controls)} if name in PICTURES else {}
        binary = []
        conv = next((c for c in reverbs.CONV if f'S4T_{c[0]}' == name), None)
        if conv:
            tag, about, vals, _, parts, line = conv
            files['settings.txt'] = reverbs.conv_settings(tag, about, vals, parts, True)
            binary = [reverbs.external(tag)]   # compiled by clap/build_clap.py, which then runs this again
            src = os.path.join(RELEASE_DIR, f'{name}.torsoplugin', binary[0])
            if not os.path.exists(src):
                sys.exit(f'{src} is missing: build it with clap/build_clap.py (which also writes the pack)')
            if os.path.normpath(out) != RELEASE_DIR:
                os.makedirs(os.path.join(out, f'{name}.torsoplugin'), exist_ok=True)
                shutil.copyfile(src, os.path.join(out, f'{name}.torsoplugin', binary[0]))
        print(write_plugin(out, name, patch, meta, files))
        about = (INSTRUMENTS.get(name) or MODULATORS.get(name) or (None, None, None))[2] or (conv[5] if conv else None)
        entry = manifest_entry(name, kind, patch, dict(meta, about=about),
                               ['metadata.json', f'{name}.pd'] + sorted(list(files) + binary))
        if os.path.exists(os.path.join(out, 'demos', f'{name}.ogg')):  # from make_demos.sh and tools/demo_ogg.html
            entry['demo'] = f'demos/{name}.ogg'
        pack.append(entry)
    with open(os.path.join(out, 'pack.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump({'name': 's4tools plugin pack', 'creator': 's4tools', 'license': 'MIT',
                   'experimental_file': '__torso_experimental_mode__', 'plugins': pack}, f, indent=1)
        f.write('\n')
    print(os.path.join(out, 'pack.json'), f'({len(pack)} plugins)')


def write_tests(out):
    """The test plugins (not in the pack)."""
    print(write_plugin(out, 'S4T_MODPROBE', modprobe(),
                       {'name': 'S4T MODPROBE', 'creator': 's4tools',
                        'description': 'Test plugin: prints a USER modulator input.'}))
    print(write_plugin(out, 'S4T_LAB', lab(),
                       {'name': 'S4T LAB', 'creator': 's4tools',
                        'description': 'Test plugin: prints the clock, MIDI and knob tests to the log.'}))
    print(write_plugin(out, 'S4T_LFO', lfo(),
                       {'name': 'S4T LFO', 'creator': 's4tools',
                        'description': 'Test plugin for the USER modulator: a sine on its output.'}))
    print(write_plugin(out, 'S4T_PROBE', probe(),
                       {'name': 'S4T PROBE', 'creator': 's4tools',
                        'description': 'Test plugin: tries the rest of the plugin format and prints what it gets.'},
                       {'S4T_PROBE.glsl': PROBE_GLSL}))


def main(out=None):
    write_pack(out or RELEASE_DIR)
    write_tests(out or HERE)


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else None)
