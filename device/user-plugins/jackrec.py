#!/usr/bin/env python3
"""Record the S-4 app's own audio inside the S-4, while playing MIDI into it: a JACK client and an ALSA sequencer
port through ctypes, like device/thresh. For checking plugins in the real app, without a computer or a cable.

    python3 jackrec.py [--ports P,P] [--seconds S] [--out FILE.wav] [--env]
                       [--tap CH:NOTE@T] [--note CH:NOTE:VEL@T+DUR] [--cc CH:CC:VAL@T]

--ports   JACK ports to record (default track1:out_1,track1:out_2). The app's clients: track1-4 (in_1-6, out_1-2),
          mix (out_1-10; system:playback_1 is mix:out_2), clock (out_1-2, into every track's in_5/in_6).
          jack_lsp -c lists them.
--tap     a note tap, e.g. 16:24@0.5 presses PLAY/STOP (js/ccmap.js); --note holds a note DUR seconds;
          --cc sends a controller. Times are seconds from the start of the recording.
--env     also print each port's level every 50 ms, to see a tremolo or a gate.

Prints peak, RMS and f~ (the RMS frequency, a brightness reading) per port per half second, and writes a 24-bit
WAV with one channel per port if --out is given. The MIDI goes to the app's USB MIDI input (client 32:0, the
virtual port the app reads while device/midi-bridge runs). Recording costs the app nothing but a copy per period.
"""
import argparse
import array
import ctypes as C
import gc
import math
import struct
import sys
import time

APP_IN = (32, 0)

jack = C.CDLL('libjack.so.0')
PROCESS = C.CFUNCTYPE(C.c_int, C.c_uint32, C.c_void_p)
for name, res, args in [
    ('jack_client_open', C.c_void_p, [C.c_char_p, C.c_int, C.POINTER(C.c_int)]),
    ('jack_port_register', C.c_void_p, [C.c_void_p, C.c_char_p, C.c_char_p, C.c_ulong, C.c_ulong]),
    ('jack_set_process_callback', C.c_int, [C.c_void_p, PROCESS, C.c_void_p]),
    ('jack_activate', C.c_int, [C.c_void_p]),
    ('jack_deactivate', C.c_int, [C.c_void_p]),
    ('jack_client_close', C.c_int, [C.c_void_p]),
    ('jack_connect', C.c_int, [C.c_void_p, C.c_char_p, C.c_char_p]),
    ('jack_port_get_buffer', C.c_void_p, [C.c_void_p, C.c_uint32]),
    ('jack_get_sample_rate', C.c_uint32, [C.c_void_p]),
]:
    f = getattr(jack, name)
    f.restype, f.argtypes = res, args
AUDIO = b'32 bit float mono audio'


class Seq:
    """Direct ALSA sequencer events to the app. snd_seq_event_t: type, flags, tag, queue, time (8), source (2),
    dest (2), data (12). A note's data is channel, note, velocity; a controller's is channel, 3 spare bytes,
    param (u32), value (s32)."""
    NOTEON, NOTEOFF, CONTROLLER, DIRECT = 6, 7, 10, 253

    def __init__(self):
        self.a = C.CDLL('libasound.so.2')
        self.a.snd_seq_open.argtypes = [C.POINTER(C.c_void_p), C.c_char_p, C.c_int, C.c_int]
        self.a.snd_seq_create_simple_port.argtypes = [C.c_void_p, C.c_char_p, C.c_uint, C.c_uint]
        self.a.snd_seq_set_client_name.argtypes = [C.c_void_p, C.c_char_p]
        self.a.snd_seq_event_output_direct.argtypes = [C.c_void_p, C.c_void_p]
        self.seq = C.c_void_p()
        if self.a.snd_seq_open(C.byref(self.seq), b'default', 1, 0) < 0:
            raise OSError('snd_seq_open failed')
        self.a.snd_seq_set_client_name(self.seq, b'jackrec')
        self.port = self.a.snd_seq_create_simple_port(self.seq, b'out', 0x1 | 0x20, (1 << 1) | (1 << 20))

    def send(self, typ, data):
        ev = (C.c_ubyte * 28)()
        ev[0], ev[3], ev[13] = typ, self.DIRECT, self.port
        ev[14], ev[15] = APP_IN
        for i, b in enumerate(data):
            ev[16 + i] = b
        if self.a.snd_seq_event_output_direct(self.seq, ev) < 0:
            raise OSError('snd_seq_event_output_direct failed')

    def note(self, on, ch, note, vel):
        self.send(self.NOTEON if on else self.NOTEOFF, [ch - 1, note, vel if on else 0])

    def cc(self, ch, num, val):
        self.send(self.CONTROLLER, [ch - 1, 0, 0, 0] + list(struct.pack('<Ii', num, val)))


def events(o):
    """[(seconds, label, (kind, args))] from --tap, --note and --cc."""
    out = []
    for s in o.tap:
        what, t = s.split('@')
        ch, n = map(int, what.split(':'))
        out += [(float(t), f'tap {what}', ('note', (True, ch, n, 127))), (float(t) + 0.02, '', ('note', (False, ch, n, 0)))]
    for s in o.note:
        what, t = s.split('@')
        t, _, dur = t.partition('+')
        ch, n, v = map(int, what.split(':'))
        out += [(float(t), f'note {what}', ('note', (True, ch, n, v))),
                (float(t) + float(dur or 0.5), '', ('note', (False, ch, n, 0)))]
    for s in o.cc:
        what, t = s.split('@')
        ch, n, v = map(int, what.split(':'))
        out.append((float(t), f'cc {what}', ('cc', (ch, n, v))))
    return sorted(out, key=lambda e: e[0])


def stats(x, sr):
    if not x:
        return 'empty'
    pk = max(max(x), -min(x))
    rms = math.sqrt(sum(v * v for v in x) / len(x))
    d = math.sqrt(sum((b - a) ** 2 for a, b in zip(x, x[1:])) / max(1, len(x) - 1))
    f = d / rms * sr / (2 * math.pi) if rms > 1e-6 else 0
    return f'peak {pk:5.3f} rms {rms:5.3f} f~ {f:5.0f}'


def write_wav(path, chans, sr):
    n = min(len(c) for c in chans)
    data = bytearray()
    for i in range(n):
        for c in chans:
            v = int(max(-1.0, min(1.0, c[i])) * 8388607)
            data += v.to_bytes(3, 'little', signed=True)
    nc = len(chans)
    with open(path, 'wb') as f:
        f.write(b'RIFF' + struct.pack('<I', 36 + len(data)) + b'WAVEfmt ' +
                struct.pack('<IHHIIHH', 16, 1, nc, sr, sr * nc * 3, nc * 3, 24) + b'data' + struct.pack('<I', len(data)))
        f.write(data)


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
    cap_memory(384, jack=True)
    ap = argparse.ArgumentParser()
    ap.add_argument('--ports', default='track1:out_1,track1:out_2')
    ap.add_argument('--seconds', type=float, default=3)
    ap.add_argument('--out')
    ap.add_argument('--env', action='store_true')
    ap.add_argument('--tap', action='append', default=[])
    ap.add_argument('--note', action='append', default=[])
    ap.add_argument('--cc', action='append', default=[])
    o = ap.parse_args()

    evs = events(o)
    seq = Seq() if evs else None
    srcs = [p.strip() for p in o.ports.split(',') if p.strip()]
    status = C.c_int()
    client = jack.jack_client_open(b'jackrec', 0x01, C.byref(status))
    if not client:
        sys.exit(f'jack_client_open failed ({status.value:#x})')
    sr = jack.jack_get_sample_rate(client)
    ports = [jack.jack_port_register(client, f'in_{i + 1}'.encode(), AUDIO, 0x1, 0) for i in range(len(srcs))]
    chunks = [[] for _ in ports]
    st = {'rec': False}

    def process(n, _arg):
        if st['rec']:
            for p, ch in zip(ports, chunks):
                ch.append(C.string_at(jack.jack_port_get_buffer(p, n), n * 4))
        return 0

    cb = PROCESS(process)
    jack.jack_set_process_callback(client, cb, None)
    gc.disable()
    if jack.jack_activate(client):
        sys.exit('jack_activate failed')
    for i, s in enumerate(srcs):
        if jack.jack_connect(client, s.encode(), f'jackrec:in_{i + 1}'.encode()):
            print(f'could not connect {s}', file=sys.stderr)
    time.sleep(0.1)
    st['rec'] = True
    t0 = time.monotonic()
    print(f'   recording from monotonic {t0:.3f} s (the clock of the plugins\' logs)', flush=True)
    pending = list(evs)
    while time.monotonic() - t0 < o.seconds:
        now = time.monotonic() - t0
        while pending and pending[0][0] <= now:
            t, label, (kind, args) = pending.pop(0)
            getattr(seq, kind)(*args)
            if label:
                print(f'   {t:5.2f}s {label}', flush=True)
        time.sleep(0.002)
    st['rec'] = False
    for t, label, (kind, args) in pending:  # never leave a note hanging
        if kind == 'note' and not args[0]:
            seq.note(*args)
    time.sleep(0.05)
    jack.jack_deactivate(client)
    jack.jack_client_close(client)
    gc.enable()

    chans = []
    for ch in chunks:
        a = array.array('f')
        a.frombytes(b''.join(ch))
        chans.append(a)  # kept as 4-byte floats: a list of Python floats is 8x the size (a minute of 2 ports ~200 MB)
    del chunks
    half = sr // 2
    rows = max(len(c) for c in chans) // half
    for r in range(rows):
        print(f'   {r / 2:4.1f}s ' + ' | '.join(f'{s.split(":")[0][-6:]}:{s.split("_")[-1]} {stats(c[r * half:(r + 1) * half], sr)}'
                                          for s, c in zip(srcs, chans)))
    if o.env:
        w = sr // 20
        for s, c in zip(srcs, chans):
            lv = [math.sqrt(sum(v * v for v in c[i:i + w]) / w) for i in range(0, len(c) - w + 1, w)]
            top = max(lv) or 1
            print(f'   env {s} (50 ms steps, max rms {top:.3f}):')
            line = ''.join(' .:-=+*#%@'[min(9, int(v / top * 9.99))] for v in lv)
            for i in range(0, len(line), 100):
                print('     ' + line[i:i + 100])
    if o.out:
        write_wav(o.out, chans, sr)
        print(f'   wrote {o.out} ({len(chans)} ch, {min(len(c) for c in chans) / sr:.2f} s)')


if __name__ == '__main__':
    main()
