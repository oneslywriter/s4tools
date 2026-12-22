#!/usr/bin/env python3
"""Run an S-4 Pd plugin offline on the S-4 itself, through the same libpd the app uses (/usr/lib/libpd-multi.so),
without touching the app: no audio device, no JACK.

    python3 pdtest.py PLUGIN_FOLDER [--set Label=L,R[@T] ...] [--action Label=V[@T]] [--note N[:VEL][@T][+DUR]]
                      [--seconds S] [--input chord|clicks|silence] [--silence-after S] [--start default|min]
                      [--playing 1[@T]] [--in-wav IN.wav] [--out OUT.wav] [--realtime]

It opens <NAME>.pd, collects what the patch declares to _torso_param / _torso_action / _torso_array, sends each
control its default the way the app does (Label and Label_values), applies --set, --action and --note (at the
start, or at T seconds with @T, to the nearest call), plays a test signal through it and prints: Pd's own
messages (a "couldn't create" means an object Pd doesn't have), the controls, and per channel per half second the
output's peak, RMS and f~, its RMS frequency (a sine reads as its own frequency; brighter sound reads higher).
--start min starts every knob at its minimum, as the S-4 does for a knob the project stores no value for. At the
end it prints how much of one core the patch took (the S-4 has four, shared with everything else): the time this
thread actually ran, so waiting for the app's real-time threads doesn't count. --loop S repeats the notes every S
seconds, for a pattern. --in-wav plays a WAV file (48 kHz, 16 or 24 bit) through the plugin instead of the test
signal, and --out keeps what comes out as a 16-bit WAV: sound from the plugin without the S-4 playing aloud.
Exit code 1 on a Pd error or a non-finite output.
"""
import argparse
import array
import ctypes as C
import math
import os
import sys
import time
import wave

SR, BLOCK, CH = 48000, 64, 2

pd = C.CDLL('libpd-multi.so', mode=C.RTLD_GLOBAL)  # global: a compiled external in a plugin's folder links against it
PRINT = C.CFUNCTYPE(None, C.c_char_p)
LIST = C.CFUNCTYPE(None, C.c_char_p, C.c_int, C.c_void_p)
MSG = C.CFUNCTYPE(None, C.c_char_p, C.c_char_p, C.c_int, C.c_void_p)
for name, res, args in [
    ('libpd_set_printhook', None, [PRINT]), ('libpd_set_listhook', None, [LIST]), ('libpd_set_messagehook', None, [MSG]),
    ('libpd_init', C.c_int, []), ('libpd_init_audio', C.c_int, [C.c_int, C.c_int, C.c_int]),
    ('libpd_openfile', C.c_void_p, [C.c_char_p, C.c_char_p]), ('libpd_bind', C.c_void_p, [C.c_char_p]),
    ('libpd_start_message', C.c_int, [C.c_int]), ('libpd_add_float', None, [C.c_float]),
    ('libpd_add_symbol', None, [C.c_char_p]), ('libpd_finish_message', C.c_int, [C.c_char_p, C.c_char_p]),
    ('libpd_finish_list', C.c_int, [C.c_char_p]), ('libpd_float', C.c_int, [C.c_char_p, C.c_float]),
    ('libpd_noteon', C.c_int, [C.c_int, C.c_int, C.c_int]),
    ('libpd_process_float', C.c_int, [C.c_int, C.POINTER(C.c_float), C.POINTER(C.c_float)]),
    ('libpd_is_float', C.c_int, [C.c_void_p]), ('libpd_is_symbol', C.c_int, [C.c_void_p]),
    ('libpd_get_float', C.c_float, [C.c_void_p]), ('libpd_get_symbol', C.c_char_p, [C.c_void_p]),
    ('libpd_next_atom', C.c_void_p, [C.c_void_p]),
]:
    f = getattr(pd, name)
    f.restype, f.argtypes = res, args

printed, declared, errors = [], [], []
_line = []


def on_print(s):
    _line.append(s.decode(errors='replace'))
    if _line[-1].endswith('\n'):
        text = ''.join(_line).rstrip('\n')
        _line.clear()
        printed.append(text)
        if 'error' in text.lower() or "couldn't create" in text or 'no such object' in text:
            errors.append(text)


def atoms(argc, argv):
    out, a = [], argv
    for _ in range(argc):
        out.append(round(pd.libpd_get_float(a), 6) if pd.libpd_is_float(a) else
                   pd.libpd_get_symbol(a).decode() if pd.libpd_is_symbol(a) else '?')
        a = pd.libpd_next_atom(a)
    return out


def on_list(recv, argc, argv):
    declared.append([recv.decode()] + atoms(argc, argv))


def on_message(recv, msg, argc, argv):
    declared.append([recv.decode(), msg.decode()] + atoms(argc, argv))


hooks = [PRINT(on_print), LIST(on_list), MSG(on_message)]  # keep references


def start():
    """libpd_init first: in this multi-instance build the hooks and binds live in the instance it makes."""
    pd.libpd_init()
    pd.libpd_set_printhook(hooks[0])
    pd.libpd_set_listhook(hooks[1])
    pd.libpd_set_messagehook(hooks[2])
    for r in ('_torso_param', '_torso_action', '_torso_array', '_torso_gui'):
        pd.libpd_bind(r.encode())
    pd.libpd_init_audio(CH, CH, SR)
    pd.libpd_start_message(1)
    pd.libpd_add_float(1)
    pd.libpd_finish_message(b'pd', b'dsp')


def send_list(recv, values):
    pd.libpd_start_message(len(values))
    for v in values:
        if isinstance(v, str):
            pd.libpd_add_symbol(v.encode())
        else:
            pd.libpd_add_float(float(v))
    pd.libpd_finish_list(recv.encode())


def controls():
    """{label: {field: value}} for params and actions, from the declarations."""
    out = {}
    for d in declared:
        if d[0] in ('_torso_param', '_torso_action') and len(d) >= 3:
            label, field, vals = d[1], d[2], d[3:]
            c = out.setdefault(label, {'kind': d[0][7:]})
            c[field] = vals if field == 'states' else (vals[0] if vals else None)
    return out


WAV_IN = None  # (left, right) from --in-wav


def read_wav(path):
    with wave.open(path, 'rb') as w:
        ch, width, n = w.getnchannels(), w.getsampwidth(), w.getnframes()
        if w.getframerate() != SR or width not in (2, 3):
            sys.exit(f'{path}: needs {SR} Hz, 16 or 24 bit')
        data = w.readframes(n)
    full = float(1 << (8 * width - 1))
    if width == 2:  # 4-byte arrays, not lists of Python floats: the S-4 has no memory to spare
        ints = array.array('h', data)
    else:
        ints = array.array('i', (int.from_bytes(data[i:i + 3], 'little', signed=True) for i in range(0, len(data), 3)))
    if sys.byteorder != 'little':
        ints.byteswap()
    return tuple(array.array('f', (v / full for v in ints[c::ch])) for c in (0, min(1, ch - 1)))


def signal(kind, n, t0):
    if kind == 'wav':
        l, r = (list(WAV_IN[c][t0:t0 + n]) for c in (0, 1))
        return l + [0.0] * (n - len(l)), r + [0.0] * (n - len(r))
    if kind == 'silence':
        return [0.0] * n, [0.0] * n
    if kind == 'clicks':
        s = [(0.8 if ((t0 + i) % (SR // 2)) < 48 else 0.0) for i in range(n)]
        return s, s
    l, r = [], []
    for i in range(n):  # a quiet chord, the same as S4T PLUGIN's sample
        t = (t0 + i) / SR
        v = sum(math.sin(2 * math.pi * f * t) for f in (110, 220, 261.5, 329.5)) * 0.12
        l.append(v)
        r.append(v)
    return l, r


def cap_memory(mb, jack=False):
    """On the S-4 (about 900 MB, no swap), keeps this tool from getting the S-4 app killed: caps its address space at
    MB (plus JACK's shared memory, about 100 MB, if it is a JACK client), so a runaway fails with a MemoryError, and
    makes it the first process the kernel kills if memory runs out anyway (otherwise the app, which has the highest
    oom_score). Programs it starts inherit both. Does nothing on a computer."""
    import glob, os, resource
    if not os.path.exists('/usr/bin/S4'):
        return
    if jack:
        mb += sum(os.path.getsize(p) for p in glob.glob('/dev/shm/jack-*')) >> 20
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    lim = min(x for x in (mb << 20, soft, hard) if x != resource.RLIM_INFINITY)
    resource.setrlimit(resource.RLIMIT_AS, (lim, hard))
    with open('/proc/self/oom_score_adj', 'w') as f:
        f.write('1000')


def main():
    cap_memory(320)
    ap = argparse.ArgumentParser()
    ap.add_argument('plugin')
    ap.add_argument('--set', action='append', default=[], help='Label=v or Label=l,r, then @T for a time')
    ap.add_argument('--action', action='append', default=[], help='Label=v, then @T for a time')
    ap.add_argument('--note', action='append', default=[], help='N or N:VEL on channel 1, then @T, then +DUR')
    ap.add_argument('--start', default='default', choices=['default', 'min'])
    ap.add_argument('--playing', action='append', default=[], help='0 or 1, then @T: the S-4 stops or plays (_playhead)')
    ap.add_argument('--seconds', type=float, default=2)
    ap.add_argument('--input', default='chord', choices=['chord', 'clicks', 'silence'])
    ap.add_argument('--silence-after', type=float, default=0, help='input goes silent after this many seconds')
    ap.add_argument('--loop', type=float, default=0, help='repeat the --note events every this many seconds')
    ap.add_argument('--in-wav', help='play this WAV through the plugin (48 kHz, 16 or 24 bit) instead of --input')
    ap.add_argument('--out', help='keep the output as a 16-bit stereo WAV')
    ap.add_argument('--realtime', action='store_true',
                    help='call the patch no faster than real time, as the app does (for a plugin that does work on '
                         'its own threads, such as an IR built in the background)')
    ap.add_argument('--block', type=int, default=128,
                    help='frames per libpd call, as the app does (128); each row shows its slowest call')
    o = ap.parse_args()
    global WAV_IN
    if o.in_wav:
        WAV_IN = read_wav(o.in_wav)
        o.input = 'wav'
    kept = bytearray() if o.out else None

    folder = os.path.abspath(o.plugin.rstrip('/'))
    name = os.path.basename(folder).rsplit('.', 1)[0]
    start()
    if not pd.libpd_openfile(f'{name}.pd'.encode(), folder.encode()):
        sys.exit(f'could not open {folder}/{name}.pd')

    ctl = controls()
    for label, c in ctl.items():  # what the app does after binding: each control gets its value
        if c['kind'] == 'param':
            d = c.get('min', 0) if o.start == 'min' else c.get('default', c.get('min', 0))
            d = 0 if isinstance(d, str) else d
            pd.libpd_float(label.encode(), d)
            send_list(f'{label}_values', [d, d])
            send_list(f'{label}_mode', [''])  # a symbol in the app; harmless here
        else:
            pd.libpd_float(label.encode(), c.get('default') or 0)
    events = []  # (seconds, what, function)

    def at(text):
        text, _, t = text.partition('@')
        return text, float(t or 0)

    def do_set(label, vals):
        pd.libpd_float(label.encode(), vals[0])
        send_list(f'{label}_values', vals)

    for s in o.set:
        s, t = at(s)
        label, v = s.split('=')
        vals = [float(x) for x in v.split(',')]
        events.append((t, f'set {s}', lambda label=label, vals=vals * 2 if len(vals) == 1 else vals: do_set(label, vals)))
    for s in o.action:
        s, t = at(s)
        label, v = s.split('=')
        events.append((t, f'action {s}', lambda label=label, v=float(v): pd.libpd_float(label.encode(), v)))
    for s in o.note:
        s, _, dur = s.partition('+')
        s, t = at(s)
        n, _, vel = s.partition(':')
        events.append((t, f'note {s}', lambda n=int(n), v=int(vel or 100): pd.libpd_noteon(0, n, v)))
        if dur:
            events.append((t + float(dur), f'note off {n}', lambda n=int(n): pd.libpd_noteon(0, n, 0)))
    if o.loop:
        notes = [e for e in events if e[1].startswith('note')]
        k = 1
        while k * o.loop < o.seconds:
            events += [(t + k * o.loop, what, fn) for t, what, fn in notes if t + k * o.loop < o.seconds]
            k += 1
    for s in o.playing:
        s, t = at(s)
        events.append((t, f'playing {s}', lambda v=float(s): send_list('_playhead', ['playing', v])))
    events.sort(key=lambda e: e[0])

    print(f'== {name}')
    for label, c in ctl.items():
        print(f'   {c["kind"]:6} {label}: ' + ', '.join(f'{k} {v}' for k, v in c.items() if k != 'kind'))
    arrays = [d for d in declared if d[0] == '_torso_array']
    if arrays:
        print('   arrays:', arrays)

    ticks = SR // BLOCK // 2  # half a second per row
    frames = ticks * BLOCK
    inbuf, outbuf = (C.c_float * (frames * CH))(), (C.c_float * (frames * CH))()
    bad, t0, busy, cpu, slowest = False, 0, 0.0, 0.0, 0.0
    shown, wall0 = 0, time.perf_counter()
    for row in range(int(o.seconds * 2)):
        kind = 'silence' if o.silence_after and t0 >= o.silence_after * SR else o.input
        l, r = signal(kind, frames, t0)
        inbuf[0::2], inbuf[1::2] = l, r
        per = max(1, o.block // BLOCK)  # ticks per call
        worst = worst_cpu = 0.0
        for k in range(0, ticks, per):
            n = min(per, ticks - k)
            off = k * BLOCK * CH
            while events and events[0][0] * SR <= t0 + k * BLOCK:
                t, what, fn = events.pop(0)
                fn()
                if t and shown < 40:
                    print(f'   {t:5.2f}s {what}')
                    shown += 1
            if o.realtime:
                wait = wall0 + (t0 + k * BLOCK) / SR - time.perf_counter()
                if wait > 0:
                    time.sleep(wait)
            c0, u0 = time.perf_counter(), time.thread_time()
            pd.libpd_process_float(n, C.cast(C.addressof(inbuf) + off * 4, C.POINTER(C.c_float)),
                                   C.cast(C.addressof(outbuf) + off * 4, C.POINTER(C.c_float)))
            dt, du = time.perf_counter() - c0, time.thread_time() - u0
            cpu += du
            busy += dt
            worst, worst_cpu = max(worst, dt), max(worst_cpu, du)
        slowest = max(slowest, worst)
        out = list(outbuf)
        if kept is not None:
            kept += b''.join(int(max(-1.0, min(1.0, v if math.isfinite(v) else 0.0)) * 32767).to_bytes(2, 'little', signed=True)
                             for v in out)
        stats = []
        for ch in range(CH):
            x = out[ch::2]
            if not all(math.isfinite(v) for v in x):
                bad = True
                stats.append('NaN/inf')
                continue
            pk = max(abs(v) for v in x)
            rms = math.sqrt(sum(v * v for v in x) / len(x))
            d = math.sqrt(sum((b - a) ** 2 for a, b in zip(x, x[1:])) / (len(x) - 1))
            f = d / rms * SR / (2 * math.pi) if rms > 1e-6 else 0  # 2 sin(pi f / SR) ~ 2 pi f / SR
            stats.append(f'peak {pk:5.3f} rms {rms:5.3f} f~ {f:5.0f}')
        print(f'   {t0 / SR:4.1f}s in {kind:7} | L {stats[0]} | R {stats[1]} | slowest call {worst * 1000:.2f} ms ({worst_cpu * 1000:.2f} cpu)')
        t0 += frames
    print(f'   cpu: {cpu / (t0 / SR) * 100:.1f}% of one core ({busy / (t0 / SR) * 100:.1f}% by the clock); slowest {o.block}-frame call {slowest * 1000:.2f} ms '
          f'({slowest / (o.block / SR) * 100:.0f}% of its {o.block / SR * 1000:.2f} ms)')
    if kept is not None:
        with wave.open(o.out, 'wb') as w:
            w.setnchannels(CH)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(bytes(kept))
        print(f'   wrote {o.out}')
    for p in printed:
        print('   pd:', p)
    if errors or bad:
        print('FAILED:', errors or 'non-finite output')
        sys.exit(1)


if __name__ == '__main__':
    main()
