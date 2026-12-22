#!/usr/bin/env python3
"""Watch the S-4 app's real-time load from inside the S-4: JACK's DSP load (what debug mode shows as RT%) and xruns
(the clicks), without touching the app. A JACK client with no ports, through ctypes like jackrec.py.

    python3 jackload.py [--seconds S] [--every MS]

Prints the load every MS milliseconds (default 100) as a number and a bar, each xrun as it happens, and at the end
the average, the peak and the xrun count. Connecting a client can itself cost one xrun now and then.
"""
import argparse
import ctypes as C
import sys
import time

jack = C.CDLL('libjack.so.0')
XRUN = C.CFUNCTYPE(C.c_int, C.c_void_p)
for name, res, args in [
    ('jack_client_open', C.c_void_p, [C.c_char_p, C.c_int, C.POINTER(C.c_int)]),
    ('jack_set_xrun_callback', C.c_int, [C.c_void_p, XRUN, C.c_void_p]),
    ('jack_activate', C.c_int, [C.c_void_p]),
    ('jack_deactivate', C.c_int, [C.c_void_p]),
    ('jack_client_close', C.c_int, [C.c_void_p]),
    ('jack_cpu_load', C.c_float, [C.c_void_p]),
    ('jack_get_buffer_size', C.c_uint32, [C.c_void_p]),
    ('jack_get_sample_rate', C.c_uint32, [C.c_void_p]),
]:
    f = getattr(jack, name)
    f.restype, f.argtypes = res, args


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
    cap_memory(256, jack=True)
    ap = argparse.ArgumentParser()
    ap.add_argument('--seconds', type=float, default=10)
    ap.add_argument('--every', type=float, default=100)
    o = ap.parse_args()
    status = C.c_int()
    client = jack.jack_client_open(b'jackload', 0x01, C.byref(status))
    if not client:
        sys.exit(f'jack_client_open failed ({status.value:#x})')
    xruns = []
    t0 = time.monotonic()

    def on_xrun(_arg):
        xruns.append(time.monotonic() - t0)
        return 0

    cb = XRUN(on_xrun)
    jack.jack_set_xrun_callback(client, cb, None)
    if jack.jack_activate(client):
        sys.exit('jack_activate failed')
    n, sr = jack.jack_get_buffer_size(client), jack.jack_get_sample_rate(client)
    print(f'   period {n} frames at {sr} Hz ({n / sr * 1000:.2f} ms)')
    loads, seen = [], 0
    while time.monotonic() - t0 < o.seconds:
        time.sleep(o.every / 1000)
        v = jack.jack_cpu_load(client)
        loads.append(v)
        while seen < len(xruns):
            print(f'   {xruns[seen]:6.2f}s XRUN')
            seen += 1
        print(f'   {time.monotonic() - t0:6.2f}s {v:5.1f}% ' + '#' * int(v / 2))
    jack.jack_deactivate(client)
    jack.jack_client_close(client)
    print(f'   load: average {sum(loads) / len(loads):.1f}%, peak {max(loads):.1f}%; xruns: {len(xruns)}')


if __name__ == '__main__':
    main()
