#!/usr/bin/env python3
"""A test hit for threshold recording, played inside the S-4: a JACK client whose two outputs join a track's
inputs (JACK adds them to the S-4's own input), so the track hears and records the hit with no cable.

    python3 jackhit.py [--to track1:in_1,track1:in_2] [--at 2] [--seconds 6] [--offset 0] [--level -6]
                       [--count 1 --every 4 --step 0] [--seed 1] [--bed DB]

The hit: a noise burst and a 200 Hz tone, both decaying (about 0.4 s), peaking near --level dBFS. It starts --at
seconds after the client starts, --offset frames into a period (to try different phases of the S-4's period).
--count plays more hits, --every seconds apart, each --step frames further into its period and with the next
seed, so each one's noise is its own and a recording of several can be told apart. s4-thresh.py can listen to
the hits directly: --in jackhit:out_1,jackhit:out_2. --to '' connects nothing. --bed adds steady noise at DB
dBFS RMS between the hits (10 s of it, looped), so a take that starts before a hit, or in its tail, still has
something to line up: thresh_check.py --find needs it to find a take's first sample.
"""
import argparse
import ctypes as C
import gc
import math
import random
import sys
import time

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
    ('jack_get_buffer_size', C.c_uint32, [C.c_void_p]),
    ('jack_last_frame_time', C.c_uint32, [C.c_void_p]),
    ('jack_port_name', C.c_char_p, [C.c_void_p]),
]:
    f = getattr(jack, name)
    f.restype, f.argtypes = res, args
AUDIO, JackPortIsOutput = b'32 bit float mono audio', 0x2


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
    cap_memory(320, jack=True)
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--to', default='track1:in_1,track1:in_2')
    ap.add_argument('--at', type=float, default=2)
    ap.add_argument('--seconds', type=float, default=6)
    ap.add_argument('--offset', type=int, default=0, help='frames into the period where the hit starts')
    ap.add_argument('--level', type=float, default=-6, help='peak, dBFS')
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--count', type=int, default=1)
    ap.add_argument('--every', type=float, default=4, help='seconds between hits (at least 0.5)')
    ap.add_argument('--step', type=int, default=0, help='frames added to --offset for each further hit')
    ap.add_argument('--bed', type=float, help='steady noise between the hits, dBFS RMS (e.g. -45)')
    o = ap.parse_args()
    if o.count > 1 and o.every < 0.5:
        sys.exit('--every must be at least 0.5 s (the hits must not overlap)')
    status = C.c_int()
    client = jack.jack_client_open(b'jackhit', 0x01, C.byref(status))
    if not client:
        sys.exit(f'jack_client_open failed ({status.value:#x})')
    sr, bs = jack.jack_get_sample_rate(client), jack.jack_get_buffer_size(client)
    dests = [p.strip().encode() for p in o.to.split(',') if p.strip()]
    outs = [jack.jack_port_register(client, f'out_{i + 1}'.encode(), AUDIO, JackPortIsOutput, 0) for i in range(2)]

    n = int(0.45 * sr)

    def make(seed):
        rnd = random.Random(seed)
        raw = [math.exp(-30 * k / sr) * rnd.gauss(0, 0.5) + math.exp(-9 * k / sr) * math.sin(2 * math.pi * 200 * k / sr)
               for k in range(n)]
        g = 10 ** (o.level / 20) / max(abs(v) for v in raw)
        return (C.c_float * n)(*[v * g for v in raw])

    hits = [make(o.seed + i) for i in range(o.count)]
    zero = (C.c_float * bs)()
    st = {'starts': None, 'bed': 0}
    if o.bed is not None:
        rnd, sd = random.Random(o.seed + 1000), 10 ** (o.bed / 20)
        bed_n = bs * -(-10 * sr // bs)
        bed = (C.c_float * bed_n)(*[rnd.gauss(0, sd) for _ in range(bed_n)])

    def process(nframes, _arg):
        now = jack.jack_last_frame_time(client)
        if st['starts'] is None:
            # each hit's period, then --offset (+ --step per hit) frames into it
            st['starts'] = [now + int((o.at + i * o.every) * sr) // bs * bs + (o.offset + i * o.step) % bs
                            for i in range(o.count)]
        bufs = [jack.jack_port_get_buffer(p, nframes) for p in outs]
        if o.bed is not None and nframes == bs:
            for b in bufs:
                C.memmove(b, C.addressof(bed) + st['bed'] * 4, nframes * 4)
            st['bed'] = (st['bed'] + nframes) % bed_n
        else:
            for b in bufs:
                C.memmove(b, zero, nframes * 4)
        for start, hit in zip(st['starts'], hits):
            a = start - now                            # where in this period the hit begins (may be negative)
            if a < nframes and -a < n:
                src, dst = max(0, -a), max(0, a)
                cnt = min(nframes - dst, n - src)
                for b in bufs:
                    C.memmove(b + dst * 4, C.addressof(hit) + src * 4, cnt * 4)
        return 0

    cb = PROCESS(process)
    jack.jack_set_process_callback(client, cb, None)
    gc.disable()  # no cyclic-GC pauses inside the audio callback
    if jack.jack_activate(client):
        sys.exit('jack_activate failed')
    for p, d in zip(outs, dests):
        if jack.jack_connect(client, jack.jack_port_name(p), d):
            print(f'could not connect to {d.decode()}', file=sys.stderr)
    print(f'{o.count} hit(s) from {o.at} s, every {o.every} s, {o.offset % bs} frames into a period (+{o.step} each),'
          f' seeds {o.seed}-{o.seed + o.count - 1}, peak {o.level} dBFS'
          f'{"" if o.bed is None else f", bed {o.bed} dBFS"}, into {o.to or "nothing"}', flush=True)
    time.sleep(o.seconds)
    jack.jack_deactivate(client)
    jack.jack_client_close(client)


if __name__ == '__main__':
    main()
