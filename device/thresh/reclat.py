#!/usr/bin/env python3
"""How long the S-4 takes to act on a REC note: taps a track's REC (or any channel-16 note) at random times and
reads back when the app's log says the record state changed, no audio needed.

    python3 reclat.py [--target t1] [--count 20] [--gap 0.4-0.9] [--log /tmp/torso/latest/torso.log]

Each tap toggles recording, so an even --count leaves the track as it was. The log's timestamps are the system
clock, like time.time() here; the state change is logged from the track's audio thread (jack_trackN), at the
start of the period in which it takes effect. Prints the delay of each tap, in ms and in 256-frame periods.
"""
import argparse
import ctypes as C
import random
import re
import sys
import time

NOTE = {'main': 36, 't1': 37, 't2': 38, 't3': 39, 't4': 40}
APP_IN = (32, 0)


class Seq:
    def __init__(self):
        a = self.a = C.CDLL('libasound.so.2')
        a.snd_seq_open.argtypes = [C.POINTER(C.c_void_p), C.c_char_p, C.c_int, C.c_int]
        a.snd_seq_create_simple_port.argtypes = [C.c_void_p, C.c_char_p, C.c_uint, C.c_uint]
        a.snd_seq_set_client_name.argtypes = [C.c_void_p, C.c_char_p]
        a.snd_seq_event_output_direct.argtypes = [C.c_void_p, C.c_void_p]
        self.seq = C.c_void_p()
        if a.snd_seq_open(C.byref(self.seq), b'default', 1, 0) < 0:
            raise OSError('snd_seq_open failed')
        a.snd_seq_set_client_name(self.seq, b'reclat')
        self.port = a.snd_seq_create_simple_port(self.seq, b'out', 0x1 | 0x20, (1 << 1) | (1 << 20))

    def note(self, on, note):
        ev = (C.c_ubyte * 28)()
        ev[0], ev[3], ev[13] = 6 if on else 7, 253, self.port   # NOTEON/NOTEOFF, direct
        ev[14], ev[15] = APP_IN
        ev[16], ev[17], ev[18] = 15, note, 127 if on else 0      # channel 16
        if self.a.snd_seq_event_output_direct(self.seq, ev) < 0:
            raise OSError('snd_seq_event_output_direct failed')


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
    cap_memory(128)
    ap = argparse.ArgumentParser()
    ap.add_argument('--target', choices=sorted(NOTE), default='t1')
    ap.add_argument('--count', type=int, default=20)
    ap.add_argument('--gap', default='0.4-0.9', help='seconds between taps, random in this range')
    ap.add_argument('--log', default='/tmp/torso/latest/torso.log')
    o = ap.parse_args()
    lo, hi = map(float, o.gap.split('-'))
    seq, note = Seq(), NOTE[o.target]
    thread = 'jack_mix' if o.target == 'main' else f'jack_track{o.target[1]}'
    log = open(o.log, errors='replace')
    log.seek(0, 2)
    sent = []
    for _ in range(o.count):
        time.sleep(random.uniform(lo, hi))
        t = time.time()
        seq.note(True, note)
        seq.note(False, note)
        sent.append(t)
    time.sleep(0.5)
    day0 = time.time() - time.time() % 86400
    pat = re.compile(r'^(\d\d):(\d\d):(\d\d\.\d+) .*\[' + thread + r' *:\d+ \].*Record state changed: (.*)$')
    seen = []
    for line in log:
        m = pat.match(line)
        if m:
            h, mi, s, what = m.groups()
            seen.append((day0 + int(h) * 3600 + int(mi) * 60 + float(s), what.strip()))
    if len(seen) != len(sent):
        print(f'{len(sent)} taps but {len(seen)} state changes in the log', file=sys.stderr)
    per = 256 / 48000
    lat = []
    for t, (u, what) in zip(sent, seen):
        d = u - t
        lat.append(d)
        print(f'{what:15s} {1000 * d:7.2f} ms  {d / per:5.2f} periods')
    if lat:
        lat.sort()
        print(f'{len(lat)} taps: min {1000 * lat[0]:.1f}, median {1000 * lat[len(lat) // 2]:.1f}, '
              f'max {1000 * lat[-1]:.1f} ms')


if __name__ == '__main__':
    main()
