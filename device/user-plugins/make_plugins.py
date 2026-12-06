#!/usr/bin/env python3
"""Write the s4tools Pd plugins (each a <NAME>.torsoplugin folder) from Python, with pdpatch.py.

    python make_plugins.py [OUT_FOLDER]      (default: this folder)

The effects (knob numbers as on the S-4; every knob follows the S-4's stereo modulation per channel, through
<Label>_values):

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

S4T_PROBE    tries the parts of the plugin format not tried yet (README.md): a stepped control with named states,
             step and curve, a "modes" list, two actions, two arrays in two forms, the transport (_playhead,
             playing), MIDI in, and a picture of its own (S4T_PROBE.glsl). It prints everything it gets to the
             app's log ("Pd: ..."). Sound: the input passes through; a MIDI note (or the Hit action) plays a sine.

Check one offline on the S-4 with pdtest.py (same libpd as the app) before loading it in the app.
"""
import json
import os
import sys

from pdpatch import Patch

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
GLSL_HEAD = ('uniform vec2 resolution;\nuniform float amplitude;\nuniform float energy;\nuniform float time;\n\n'
             + ''.join(f'uniform float param{i};\n' for i in range(1, 17))
             + '\nin vec2 uv;\nout vec4 color;\n\n'
             '// uv: x 0 left to 1 right, y 0 bottom to 1 top. param1-16 are the knobs, 0 to 1.\n')


class FX:
    """Scaffolding for a stereo effect: loadbang, adc~/dac~, controls declared to the S-4 and given a starting
    value, MIDI in. param() returns an [unpack f f] whose outlets 0 and 1 give the left and right values."""

    def __init__(self, title):
        self.p = Patch()
        self.p.text(title)
        self.lb = self.p.obj('loadbang')
        self.adc = self.p.obj('adc~ 1 2')
        self.dac = self.p.obj('dac~ 1 2')
        self.params, self.actions = [], []
        self._notein = None

    def _init(self, receiver, text):
        m, s = self.p.msg(text), self.p.obj(f's {receiver}')
        self.p.connect(self.lb, 0, m, 0)
        self.p.connect(m, 0, s, 0)

    def param(self, label, init, **fields):
        self.params += self.p.control('param', label, **fields)
        r, u = self.p.obj(f'r {label}_values'), self.p.obj('unpack f f')
        self.p.connect(r, 0, u, 0)
        self._init(f'{label}_values', f'{init} {init}')
        return u

    def scalar(self, label, init, **fields):
        """A control used as one value for both channels (a stepped choice, a phase): its [r Label]."""
        self.params += self.p.control('param', label, **fields)
        r = self.p.obj(f'r {label}')
        self._init(label, str(init))
        return r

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

    def mix_out(self, c, dry_src, dry_outlet, wet, mix):
        """dry * (1 - mix) + wet * mix into dac~ channel c. mix is an [unpack f f]."""
        g = self.smooth(mix, c)
        w, d, s = self.p.obj('*~'), self.p.obj('*~'), self.p.obj('+~')
        self.p.connect(wet, 0, w, 0)
        self.p.connect(g, 0, w, 1)
        self.p.connect(dry_src, dry_outlet, d, 0)
        self.p.connect(self.inverse(g), 0, d, 1)
        self.p.connect(w, 0, s, 0)
        self.p.connect(d, 0, s, 1)
        self.p.connect(s, 0, self.dac, c)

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
            off = p.obj('+~ 0')
            p.connect(ph, 0, off, 0)
            p.connect(phase, 0, off, 1)
            pos = chainobj(p, off, 0, 'wrap~')
        cos = chainobj(p, pos, 0, 'cos~')
        sine = chainobj(p, cos, 0, '*~ -0.5', '+~ 0.5')
        tri = chainobj(p, pos, 0, '*~ 2', '-~ 1', 'abs~')
        sq = chainobj(p, cos, 0, '*~ -1000', 'clip~ -1 1', '*~ 0.5', '+~ 0.5')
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
        dep = p.obj('*~ 0')
        p.connect(s2, 0, dep, 0)
        p.connect(depth, c, dep, 1)
        vca = p.obj('*~')
        p.connect(fx.adc, c, vca, 0)
        p.connect(fx.inverse(dep), 0, vca, 1)
        p.connect(vca, 0, fx.dac, c)
    return fx.finish()


TREMOLO_GLSL = GLSL_HEAD + """
void main() {
  float rate = 1.0 + param1 * 19.0;
  float w = 0.5 + 0.38 * param2 * cos(6.2831853 * (uv.x * 2.0 - time * rate * 0.25));
  float line = 1.0 - smoothstep(0.0, 0.03, abs(uv.y - w));
  color = vec4(vec3(line * 0.9 + 0.12 * clamp(amplitude, 0.0, 1.0)), 1.0);
}
"""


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
        q, iq = p.obj('*~ 0'), p.obj('*~ 0')
        tb = chainobj(p, bits, c, '- 1', 't f f')
        p.connect(chainobj(p, tb, 0, '* 0.693147', 'exp'), 0, q, 1)  # 2^(bits-1) levels each side
        p.connect(chainobj(p, tb, 1, '* -0.693147', 'exp'), 0, iq, 1)
        half = chainobj(p, dg, 0, 'clip~ -1 1')
        p.connect(half, 0, q, 0)
        half = chainobj(p, q, 0, '+~ 0.5')
        wr, fl = p.obj('wrap~'), p.obj('-~')  # floor(x + 0.5) = (x + 0.5) - wrap(x + 0.5)
        p.connect(half, 0, wr, 0)
        p.connect(half, 0, fl, 0)
        p.connect(wr, 0, fl, 1)
        p.connect(fl, 0, iq, 0)
        sh = p.obj('samphold~')
        p.connect(iq, 0, sh, 0)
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


CRUSH_GLSL = GLSL_HEAD + """
void main() {
  float levels = exp2(1.0 + param1 * 5.0);
  float cols = 96.0 / (1.0 + param2 * 31.0);
  float x = floor(uv.x * cols) / cols;
  float s = sin(6.2831853 * (x * 2.0 - time * 0.2));
  s = floor(s * levels * 0.5 + 0.5) / (levels * 0.5);
  float line = 1.0 - smoothstep(0.0, 0.025, abs(uv.y - (0.5 + 0.4 * s)));
  color = vec4(vec3(line * 0.9 + 0.12 * clamp(amplitude, 0.0, 1.0)), 1.0);
}
"""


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
    p.connect(m, 0, p.obj('s Note_values'), 0)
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
        fbg, wet = p.obj('*~ 0'), p.obj('*~ 0')
        p.connect(lop, 0, fbg, 0)
        p.connect(lop, 0, wet, 0)
        tf = chainobj(p, fb, c, 'clip 0 0.98', 't f f')
        p.connect(tf, 0, fbg, 1)
        p.connect(chainobj(p, tf, 1, '* -1', '+ 1', '* 1.5'), 0, wet, 1)  # keeps the resonance near unity
        add = p.obj('+~')
        p.connect(fx.adc, c, add, 0)
        p.connect(fbg, 0, add, 1)
        p.connect(add, 0, p.obj(f'delwrite~ {line} 200'), 0)
        safe = chainobj(p, wet, 0, 'clip~ -1 1')
        fx.mix_out(c, fx.adc, c, safe, mix)
    return fx.finish()


COMB_GLSL = GLSL_HEAD + """
void main() {
  vec2 p = (uv - 0.5) * vec2(resolution.x / resolution.y, 1.0);
  float r = length(p);
  float ring = 0.5 + 0.5 * cos(6.2831853 * (r * (6.0 + param1 * 30.0) - time * 0.5));
  float v = pow(ring, 8.0) * exp(-r * (6.0 - param2 * 5.0));
  color = vec4(vec3(v + 0.1 * clamp(amplitude, 0.0, 1.0)), 1.0);
}
"""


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
        loop = chainobj(p, fx.smooth(length, c, 30), 0, f'delread4~ {line}')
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
        g = p.obj('*~')  # what's heard of the loop: frozen x mix
        p.connect(f, 0, g, 0)
        p.connect(fx.smooth(mix, c), 0, g, 1)
        o1, o2, s = p.obj('*~'), p.obj('*~'), p.obj('+~')
        p.connect(fx.adc, c, o1, 0)
        p.connect(fx.inverse(g), 0, o1, 1)
        p.connect(loop, 0, o2, 0)
        p.connect(g, 0, o2, 1)
        p.connect(o1, 0, s, 0)
        p.connect(o2, 0, s, 1)
        p.connect(s, 0, fx.dac, c)
    return fx.finish()


FREEZE_GLSL = GLSL_HEAD + """
void main() {
  vec2 p = (uv - 0.5) * vec2(resolution.x / resolution.y, 1.0);
  float r = length(p);
  float a = atan(p.y, p.x) / 6.2831853 + 0.5;
  float sweep = fract(a - time * 0.25 / (0.05 + param1));
  float ring = 1.0 - smoothstep(0.0, 0.015, abs(r - 0.32));
  color = vec4(vec3(ring * (0.2 + 0.8 * sweep) + 0.1 * clamp(amplitude, 0.0, 1.0)), 1.0);
}
"""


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
        fx.mix_out(c, fx.adc, c, lop2, mix)
    return fx.finish()


TAPE_GLSL = GLSL_HEAD + """
float reel(vec2 p, vec2 c, float t) {
  vec2 q = p - c;
  float r = length(q);
  float rim = 1.0 - smoothstep(0.0, 0.012, abs(r - 0.18));
  float spokes = step(0.9, cos(3.0 * (atan(q.y, q.x) - t))) * step(r, 0.17) * step(0.04, r);
  return max(rim, spokes);
}

void main() {
  vec2 p = (uv - 0.5) * vec2(resolution.x / resolution.y, 1.0);
  float t = time * 1.5 + param1 * 0.3 * sin(time * 3.1) + param2 * 0.05 * sin(time * 41.0);
  float v = max(reel(p, vec2(-0.3, 0.05), t), reel(p, vec2(0.3, 0.05), t));
  float band = (1.0 - smoothstep(0.0, 0.008, abs(p.y + 0.13))) * step(abs(p.x), 0.3);
  color = vec4(vec3(max(v, band * 0.7) + 0.08 * clamp(amplitude, 0.0, 1.0)), 1.0);
}
"""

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
    p.connect(m, 0, p.obj('s Note_values'), 0)
    t = p.obj('t f f')
    p.connect(shape, 0, t, 0)
    is_sq = chainobj(p, t, 0, '== 1')
    is_sine = chainobj(p, t, 1, '== 0')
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
        wet = p.obj('*~')
        p.connect(fx.adc, c, wet, 0)
        p.connect(car, 0, wet, 1)
        fx.mix_out(c, fx.adc, c, wet, mix)
    return fx.finish()


RING_GLSL = GLSL_HEAD + """
// Two waves multiplied: the carrier's frequency (Note) sets how many beats fit across.
void main() {
  float f = 2.0 + param1 * 14.0;
  float car = sin(6.2831853 * (uv.x * f + time * 0.3));
  float sig = sin(6.2831853 * (uv.x * 1.5 - time * 0.1));
  float y = 0.5 + 0.35 * car * sig * (0.4 + 0.6 * clamp(amplitude * 3.0, 0.0, 1.0));
  float line = 1.0 - smoothstep(0.0, 0.012, abs(uv.y - y));
  float env = 1.0 - smoothstep(0.0, 0.006, abs(abs(uv.y - 0.5) - 0.35 * abs(sig)));
  color = vec4(vec3(line * 0.95 + env * 0.25), 1.0);
}
"""


def chorus():
    """Two delay voices per channel, swept by a slow sine, the right channel's sweep offset by Width."""
    fx = FX('S4T CHORUS: stereo chorus. 1 Rate, 2 Depth, 3 Width, 4 Mix.')
    p = fx.p
    rate = fx.param('Rate', 0.6, index=0, min=0.05, max=5, default=0.6, unit='Hz')
    depth = fx.param('Depth', 0.5, index=1, min=0, max=1, default=0.5)
    width = fx.scalar('Width', 0.25, index=2, min=0, max=0.5, default=0.25)
    mix = fx.param('Mix', 0.5, index=3, min=0, max=1, default=0.5)
    for c, line in ((0, '$0-chL'), (1, '$0-chR')):
        p.connect(fx.adc, c, p.obj(f'delwrite~ {line} 60'), 0)
        ph = p.obj('phasor~')
        p.connect(rate, c, ph, 0)
        if c == 1:
            off = p.obj('+~ 0')
            p.connect(ph, 0, off, 0)
            p.connect(width, 0, off, 1)
            ph = chainobj(p, off, 0, 'wrap~')
        amt = chainobj(p, fx.smooth(depth, c), 0, '*~ 5')  # up to 5 ms either way
        wet = p.obj('*~ 0.6')
        for base, shift in ((12, 0), (19, 0.5)):  # two voices, half a cycle apart
            pos = ph
            if shift:
                pos = chainobj(p, ph, 0, f'+~ {shift}', 'wrap~')
            sweep = p.obj('*~')
            p.connect(chainobj(p, pos, 0, 'cos~'), 0, sweep, 0)
            p.connect(amt, 0, sweep, 1)
            p.connect(chainobj(p, sweep, 0, f'+~ {base}', f'delread4~ {line}'), 0, wet, 0)
        fx.mix_out(c, fx.adc, c, wet, mix)
    return fx.finish()


CHORUS_GLSL = GLSL_HEAD + """
// Two lines that drift around each other, further apart with Depth.
void main() {
  float a = 0.5 + 0.25 * sin(6.2831853 * (uv.x * 1.2 + time * (0.05 + param1 * 0.5)));
  float b = 0.5 + 0.25 * sin(6.2831853 * (uv.x * 1.2 + time * (0.05 + param1 * 0.5) + 0.15 + param2 * 0.3));
  float la = 1.0 - smoothstep(0.0, 0.012, abs(uv.y - a));
  float lb = 1.0 - smoothstep(0.0, 0.012, abs(uv.y - b));
  float g = 0.4 + 0.6 * clamp(amplitude * 3.0, 0.0, 1.0);
  color = vec4(vec3(max(la, lb * 0.6) * g + 0.05), 1.0);
}
"""


def synth(voices=6, filt='vcf'):
    """A polyphonic synth for the MATERIAL slot. Six voices (oldest note stolen), each: two oscillators that morph
    from saw to square (the second detuned), a sub octave and noise, a resonant low-pass (vcf~) opened by the voice's
    own envelope, and an ADSR on the level. Knobs are 0-1 and mapped inside to musical ranges, because the S-4 maps
    a knob straight from min to max. filt='bob' uses Pd's Moog-style bob~ instead: warmer, but six voices of it took
    38% of a core on the S-4 against 6.6% for vcf~ (pdtest.py, 2026-12-05)."""
    fx = FX('S4T SYNTH: polyphonic synth for MATERIAL, played by MIDI notes on the track channel. 1 Wave, 2 Detune, '
            '3 Cutoff, 4 Reso, 5 Env, 6 Attack, 7 Decay, 8 Sustain, 9 Release, 10 Glide, 11 Sub, 12 Noise, '
            '13 Spread, 14 Level, 15 Octave, 16 Velocity.')
    p = fx.p
    k = {}
    for i, (label, init, extra) in enumerate(SYNTH_KNOBS):
        fields = dict(index=i, min=0, max=1, default=init)
        fields.update(extra)
        k[label] = fx.param(label, init, **fields)

    def val(label, *texts):
        return chainobj(p, k[label], 0, *texts)

    wave = fx.smooth(k['Wave'], 0)
    ratio = val('Detune', '* 0.0288811', 'exp')                 # 0-50 cents as a frequency ratio
    cutoff = val('Cutoff', '* 5.70378', 'exp', '* 40')          # 40 Hz to 12 kHz, even per octave
    reso = val('Reso', '* 3.9')
    q = val('Reso', '* 7.3', '+ 0.7')                          # vcf~'s Q, 0.7 to 8
    envamt = val('Env', '* 3.46574')                           # the envelope opens the filter up to 5 octaves
    attack = val('Attack', '* 7.6009', 'exp')                  # 1 ms to 2 s
    decay = val('Decay', '* 6.39693', 'exp', '* 5')            # 5 ms to 3 s
    sustain = k['Sustain']
    release = val('Release', '* 6.68461', 'exp', '* 5')        # 5 ms to 4 s
    gt = val('Glide', 't f f')
    gsq = p.obj('*')
    p.connect(gt, 1, gsq, 1)
    p.connect(gt, 0, gsq, 0)
    glide = chainobj(p, gsq, 0, '* 500')                       # 0 to 500 ms
    sub, noise_lv, level = fx.smooth(k['Sub'], 0), fx.smooth(k['Noise'], 0), fx.smooth(k['Level'], 0)
    octave = val('Octave', '* 12')
    vt = val('Velocity', 't f f')                              # peak = 1 - v + v * velocity / 127
    one_minus = chainobj(p, vt, 1, '* -1', '+ 1')
    noise = p.obj('noise~')
    nz = p.obj('*~')
    p.connect(noise, 0, nz, 0)
    p.connect(noise_lv, 0, nz, 1)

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

    def morph(phasor):
        saw = chainobj(p, phasor, 0, '*~ 2', '-~ 1')
        sq = chainobj(p, phasor, 0, 'cos~', '*~ 1000', 'clip~ -1 1')
        d, w, o = p.obj('-~'), p.obj('*~'), p.obj('+~')
        p.connect(sq, 0, d, 0)
        p.connect(saw, 0, d, 1)
        p.connect(d, 0, w, 0)
        p.connect(wave, 0, w, 1)
        p.connect(w, 0, o, 0)
        p.connect(saw, 0, o, 1)
        return o

    for v in range(voices):
        # Messages: the note is stored first, then the velocity starts (or releases) the envelope.
        t = p.obj('t l l')
        p.connect(route, v, t, 0)
        note = chainobj(p, t, 1, 'unpack f f')
        plus = p.obj('+ 0')
        p.connect(note, 0, plus, 0)
        p.connect(octave, 0, plus, 1)
        store = p.obj('f')
        p.connect(plus, 0, store, 1)
        mo = chainobj(p, t, 0, 'unpack f f')
        moses = p.obj('moses 1')
        p.connect(mo, 1, moses, 0)
        env = p.obj('vline~')
        rel = p.obj('f')
        p.connect(release, 0, rel, 1)
        p.connect(chainobj(p, moses, 0, 't b'), 0, rel, 0)
        rm = p.msg('0 $1')
        p.connect(rel, 0, rm, 0)
        p.connect(rm, 0, env, 0)
        tfb = p.obj('t f b')
        p.connect(moses, 1, tfb, 0)
        p.connect(tfb, 1, store, 0)
        gp = p.obj('pack f f')
        p.connect(chainobj(p, store, 0, 'mtof'), 0, gp, 0)
        p.connect(glide, 0, gp, 1)
        gm, freq = p.msg('$1 $2'), p.obj('line~')
        p.connect(gp, 0, gm, 0)
        p.connect(gm, 0, freq, 0)
        vel = chainobj(p, tfb, 0, '/ 127')
        scaled, peak = p.obj('* 0'), p.obj('+ 1')
        p.connect(vel, 0, scaled, 0)
        p.connect(vt, 0, scaled, 1)
        p.connect(scaled, 0, peak, 0)
        p.connect(one_minus, 0, peak, 1)
        tp, sus, ep = p.obj('t f f'), p.obj('* 0'), p.obj('pack f f f f')
        p.connect(peak, 0, tp, 0)
        p.connect(tp, 1, sus, 0)
        p.connect(sustain, 0, sus, 1)
        p.connect(sus, 0, ep, 2)
        p.connect(attack, 0, ep, 1)
        p.connect(decay, 0, ep, 3)
        p.connect(tp, 0, ep, 0)
        em = p.msg('$1 $2, $3 $4 $2')
        p.connect(ep, 0, em, 0)
        p.connect(em, 0, env, 0)

        # Sound
        osc1 = morph(chainobj(p, freq, 0, 'phasor~'))
        f2 = p.obj('*~ 1')
        p.connect(freq, 0, f2, 0)
        p.connect(ratio, 0, f2, 1)
        osc2 = morph(chainobj(p, f2, 0, 'phasor~'))
        sq = chainobj(p, freq, 0, '*~ 0.5', 'phasor~', 'cos~', '*~ 1000', 'clip~ -1 1')
        subl = p.obj('*~')
        p.connect(sq, 0, subl, 0)
        p.connect(sub, 0, subl, 1)
        mix = p.obj('*~ 0.5')
        p.connect(osc1, 0, mix, 0)
        p.connect(osc2, 0, mix, 0)
        src = p.obj('+~')
        p.connect(mix, 0, src, 0)
        p.connect(subl, 0, src, 1)
        p.connect(nz, 0, src, 0)
        ce = p.obj('*~ 0')
        p.connect(env, 0, ce, 0)
        p.connect(envamt, 0, ce, 1)
        cc = p.obj('*~ 1000')
        p.connect(chainobj(p, ce, 0, 'exp~'), 0, cc, 0)
        p.connect(cutoff, 0, cc, 1)
        flt = p.obj('bob~' if filt == 'bob' else 'vcf~')
        p.connect(src, 0, flt, 0)
        p.connect(chainobj(p, cc, 0, 'clip~ 20 16000'), 0, flt, 1)
        p.connect(reso if filt == 'bob' else q, 0, flt, 2)
        vca = p.obj('*~')
        p.connect(flt, 0 if filt == 'bob' else 1, vca, 0)
        p.connect(env, 0, vca, 1)
        pos = PAN[v % len(PAN)]
        sp = val('Spread', f'* {pos:.3f}', 't f f')
        gl, gr = p.obj(f'*~ {VOICE_GAIN}'), p.obj(f'*~ {VOICE_GAIN}')
        p.connect(chainobj(p, sp, 0, 'max 0', '* -1', '+ 1', f'* {VOICE_GAIN}'), 0, gl, 1)
        p.connect(chainobj(p, sp, 1, 'min 0', '+ 1', f'* {VOICE_GAIN}'), 0, gr, 1)
        p.connect(vca, 0, gl, 0)
        p.connect(vca, 0, gr, 0)
        p.connect(gl, 0, out_l, 0)
        p.connect(gr, 0, out_r, 0)
    p.connect(chainobj(p, out_l, 0, 'clip~ -1 1'), 0, fx.dac, 0)
    p.connect(chainobj(p, out_r, 0, 'clip~ -1 1'), 0, fx.dac, 1)
    return fx.finish()


VOICE_GAIN = 0.8
PAN = [-1, 1, -0.6, 0.6, -0.2, 0.2]  # voices alternate sides, so a chord spreads both ways

# label, starting value, fields beyond 0-1. The order is the knob order. Values a project should store for a
# good first sound are the starting values (the S-4 starts a knob without a stored value at its minimum).
SYNTH_KNOBS = [('Wave', 0.2, {}), ('Detune', 0.25, {}), ('Cutoff', 0.45, {}), ('Reso', 0.3, {}), ('Env', 0.5, {}),
               ('Attack', 0.05, {}), ('Decay', 0.55, {}), ('Sustain', 0.5, {}), ('Release', 0.45, {}),
               ('Glide', 0.0, {}), ('Sub', 0.3, {}), ('Noise', 0.0, {}), ('Spread', 0.6, {}), ('Level', 0.8, {}),
               ('Octave', 0, {'min': -2, 'max': 2, 'step': 1}), ('Velocity', 0.5, {})]

SYNTH_GLSL = GLSL_HEAD + """
// One wave that morphs from saw to square (Wave), rounder as the filter closes (Cutoff), taller with the sound.
void main() {
  float ph = fract(uv.x * 2.0 + time * 0.05);
  float saw = ph * 2.0 - 1.0;
  float sq = ph < 0.5 ? 1.0 : -1.0;
  float w = mix(saw, sq, param1);
  w = mix(w, sin(6.2831853 * ph), clamp(1.0 - param3 * 1.4, 0.0, 1.0) * 0.85);
  float y = 0.5 + 0.3 * w * (0.35 + 0.65 * clamp(amplitude * 3.0, 0.0, 1.0));
  float d = abs(uv.y - y);
  float line = 1.0 - smoothstep(0.0, 0.014, d);
  float glow = 0.3 * exp(-d * 25.0) * clamp(energy, 0.0, 1.0);
  color = vec4(vec3(line * 0.95 + glow), 1.0);
}
"""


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
    ('S4T_TREMOLO', tremolo, TREMOLO_GLSL, 'S4T TREMOLO', 'Stereo tremolo. 1 Rate, 2 Depth, 3 Shape, 4 Phase.'),
    ('S4T_CRUSH', crush, CRUSH_GLSL, 'S4T CRUSH', 'Bitcrusher. 1 Bits, 2 Down, 3 Drive, 4 Mix.'),
    ('S4T_COMB', comb, COMB_GLSL, 'S4T COMB', 'Tuned comb resonator, playable from MIDI. 1 Note, 2 Feedback, 3 Damp, 4 Mix.'),
    ('S4T_FREEZE', freeze, FREEZE_GLSL, 'S4T FREEZE', 'Freeze / repeat. 1 Length, 2 Decay, 3 Mix; triangle freezes.'),
    ('S4T_TAPE', tape, TAPE_GLSL, 'S4T TAPE', 'Wow, flutter and saturation. 1 Wow, 2 Flutter, 3 Drive, 4 Tone, 5 Mix.'),
    ('S4T_RING', ring, RING_GLSL, 'S4T RING', 'Ring modulator, playable from MIDI. 1 Note, 2 Fine, 3 Shape, 4 Mix.'),
    ('S4T_CHORUS', chorus, CHORUS_GLSL, 'S4T CHORUS', 'Stereo chorus. 1 Rate, 2 Depth, 3 Width, 4 Mix.'),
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


def main(out):
    for name, build, glsl, title, desc in EFFECTS:
        print(write_plugin(out, name, build(), {'name': title, 'creator': 's4tools', 'description': desc},
                           {f'{name}.glsl': glsl}))
    print(write_plugin(out, 'S4T_SYNTH', synth(),
                       {'name': 'S4T SYNTH', 'creator': 's4tools',
                        'description': 'Polyphonic synth for MATERIAL, played from MIDI. 16 knobs.'},
                       {'S4T_SYNTH.glsl': SYNTH_GLSL}))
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


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else HERE)
