#!/usr/bin/env python3
"""Threshold recording on the S-4 itself: listen to the S-4's input in JACK and press the S-4's REC the moment a
sound crosses the threshold. No compiler needed: JACK and ALSA through ctypes (Python 3.13 is on the S-4).

    python3 s4-thresh.py [--thresh -30] [--target t1|t2|t3|t4|main] [--hold 2] [--in PORT,PORT]
                         [--dry-run] [--seconds N] [--once] [--keep WAV] [--delay MS]

s4tools does the same from the computer, and the S-4's take misses about the first 45 ms of the sound (the
audio's way over USB, Chrome's blocks, the REC note's way back; VERIFY.md). Here the sound is seen within one
JACK period (256 frames, 5.3 ms) and the REC note goes straight into the app's MIDI input: ALSA sequencer
client 32:0, the virtual port the app reads as its USB MIDI while device/midi-bridge runs.

--delay is a pre-roll for the S-4's own take: the target track gets this program's copy of the input, whole
periods later, in place of the input itself (each --in port's connections to that track are swapped for the
copy's, and put back at exit). REC then lands before the sound reaches the track. The track hears the input that
much late while it runs, and the app's cycle waits for this callback.

--dry-run listens and logs but sends nothing. At the end it prints how long the audio callback took (the whole
S-4 waits for it every period, so it has to stay far below 5.3 ms) and how many xruns JACK reported.
"""
import argparse
import ctypes as C
import gc
import os
import select
import signal
import struct
import sys
import time

REC_CH = 16                     # the S-4's transport channel (js/ccmap.js)
NOTE = {'main': 36, 't1': 37, 't2': 38, 't3': 39, 't4': 40}
APP_IN = (32, 0)                # VirMIDI 4-0: what the app opens as "f_midi" while the bridge runs
STOP_SIGS = {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}  # each ends the run through the cleanup

# ---------- JACK ----------
jack = C.CDLL('libjack.so.0')
PROCESS = C.CFUNCTYPE(C.c_int, C.c_uint32, C.c_void_p)
XRUN = C.CFUNCTYPE(C.c_int, C.c_void_p)
for name, res, args in [
    ('jack_client_open', C.c_void_p, [C.c_char_p, C.c_int, C.POINTER(C.c_int)]),
    ('jack_port_register', C.c_void_p, [C.c_void_p, C.c_char_p, C.c_char_p, C.c_ulong, C.c_ulong]),
    ('jack_set_process_callback', C.c_int, [C.c_void_p, PROCESS, C.c_void_p]),
    ('jack_set_xrun_callback', C.c_int, [C.c_void_p, XRUN, C.c_void_p]),
    ('jack_activate', C.c_int, [C.c_void_p]),
    ('jack_deactivate', C.c_int, [C.c_void_p]),
    ('jack_client_close', C.c_int, [C.c_void_p]),
    ('jack_connect', C.c_int, [C.c_void_p, C.c_char_p, C.c_char_p]),
    ('jack_port_get_buffer', C.c_void_p, [C.c_void_p, C.c_uint32]),
    ('jack_get_sample_rate', C.c_uint32, [C.c_void_p]),
    ('jack_get_buffer_size', C.c_uint32, [C.c_void_p]),
    ('jack_last_frame_time', C.c_uint32, [C.c_void_p]),
    ('jack_frame_time', C.c_uint32, [C.c_void_p]),
    ('jack_disconnect', C.c_int, [C.c_void_p, C.c_char_p, C.c_char_p]),
    ('jack_port_by_name', C.c_void_p, [C.c_void_p, C.c_char_p]),
    ('jack_port_get_all_connections', C.POINTER(C.c_char_p), [C.c_void_p, C.c_void_p]),
    ('jack_free', None, [C.c_void_p]),
]:
    f = getattr(jack, name)
    f.restype, f.argtypes = res, args
JackNoStartServer, JackPortIsInput, JackPortIsOutput = 0x01, 0x1, 0x2
AUDIO = b'32 bit float mono audio'


# ---------- ALSA sequencer: send a note tap to the app ----------
class SeqOut:
    """One event at a time, direct (no queue). snd_seq_event_t is 28 bytes: type, flags, tag, queue, time (8),
    source (2), dest (2), data (12; a note is channel, note, velocity, off_velocity, duration)."""
    NOTEON, NOTEOFF, QUEUE_DIRECT = 6, 7, 253

    def __init__(self, dest):
        self.a = C.CDLL('libasound.so.2')
        self.a.snd_seq_open.argtypes = [C.POINTER(C.c_void_p), C.c_char_p, C.c_int, C.c_int]
        self.a.snd_seq_create_simple_port.argtypes = [C.c_void_p, C.c_char_p, C.c_uint, C.c_uint]
        self.a.snd_seq_set_client_name.argtypes = [C.c_void_p, C.c_char_p]
        self.a.snd_seq_event_output_direct.argtypes = [C.c_void_p, C.c_void_p]
        self.seq = C.c_void_p()
        if self.a.snd_seq_open(C.byref(self.seq), b'default', 1, 0) < 0:  # SND_SEQ_OPEN_OUTPUT
            raise OSError('snd_seq_open failed')
        self.a.snd_seq_set_client_name(self.seq, b's4-thresh')
        # SND_SEQ_PORT_CAP_READ | SUBS_READ, SND_SEQ_PORT_TYPE_MIDI_GENERIC | APPLICATION
        self.port = self.a.snd_seq_create_simple_port(self.seq, b'out', 0x1 | 0x20, (1 << 1) | (1 << 20))
        if self.port < 0:
            raise OSError('snd_seq_create_simple_port failed')
        self.dest = dest

    def note(self, typ, ch, note, vel):
        ev = (C.c_ubyte * 28)()
        ev[0], ev[3] = typ, self.QUEUE_DIRECT
        ev[13] = self.port                      # source port (the client is filled in by ALSA)
        ev[14], ev[15] = self.dest
        ev[16], ev[17], ev[18] = ch - 1, note, vel
        r = self.a.snd_seq_event_output_direct(self.seq, ev)
        if r < 0:
            raise OSError(f'snd_seq_event_output_direct: {r}')

    def tap(self, ch, note):
        self.note(self.NOTEON, ch, note, 127)
        self.note(self.NOTEOFF, ch, note, 0)


def connections(client, name):
    """The ports a port is connected to."""
    port = jack.jack_port_by_name(client, name)
    arr = jack.jack_port_get_all_connections(client, port) if port else None
    out = []
    if arr:
        while arr[len(out)]:
            out.append(arr[len(out)])
        jack.jack_free(C.cast(arr, C.c_void_p))
    return out


def db(x):
    return 10 ** (x / 20)


def write_keep(path, ring, post, kp, ring_n, sr):
    """The ring from its oldest frame, then the take, as a 32-bit float WAV with one channel per port."""
    import array
    chans, n_post = [], kp['post']  # read once: the callback goes on adding to the take while this writes
    for r, q in zip(ring, post):  # as bytes: slicing a ctypes array makes a list of Python floats (32 bytes each)
        rb, at = C.string_at(C.addressof(r), ring_n * 4), kp['ring_at'] * 4
        a = array.array('f')
        a.frombytes(rb[at:] + rb[:at])
        a.frombytes(C.string_at(C.addressof(q), n_post * 4))
        chans.append(a)
    n, nch = len(chans[0]), len(chans)
    frames = array.array('f', [0.0]) * (n * nch)
    for c, a in enumerate(chans):
        frames[c::nch] = a
    data = frames.tobytes()
    with open(path, 'wb') as f:
        f.write(b'RIFF' + struct.pack('<I', 36 + len(data)) + b'WAVEfmt ')
        f.write(struct.pack('<IHHIIHH', 16, 3, nch, sr, sr * 4 * nch, 4 * nch, 32))
        f.write(b'data' + struct.pack('<I', len(data)) + data)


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
    ap.add_argument('--thresh', type=float, default=-30, help='dBFS (default -30)')
    ap.add_argument('--target', choices=sorted(NOTE), default='t1')
    ap.add_argument('--hold', type=float, default=2,
                    help="seconds of quiet that end the take (0: one take, ended at exit; don't stop it on the S-4)")
    ap.add_argument('--in', dest='ports', default='system:capture_1,system:capture_2')
    ap.add_argument('--dry-run', action='store_true', help="listen and log, don't press REC")
    ap.add_argument('--seconds', type=float, default=0, help='stop after this long (0: run until killed)')
    ap.add_argument('--once', action='store_true', help='one take, then stop listening')
    ap.add_argument('--delay', type=float, default=0, metavar='MS',
                    help='pre-roll: the target track hears the input this much later (rounded up to whole periods)')
    ap.add_argument('--keep', metavar='WAV', help='also write the input from 1 s before the crossing to the end '
                    'of the take (32-bit float), to line the S-4 take up against; {n} in the name numbers the takes')
    o = ap.parse_args()
    if o.delay and o.target == 'main':
        sys.exit('--delay needs a track target (t1-t4)')

    seq = None if o.dry_run else SeqOut(APP_IN)
    status = C.c_int()
    client = jack.jack_client_open(b's4-thresh', JackNoStartServer, C.byref(status))
    if not client:
        sys.exit(f'jack_client_open failed (status {status.value:#x}): is jackd running?')
    sr, bs = jack.jack_get_sample_rate(client), jack.jack_get_buffer_size(client)
    srcs = [p.strip().encode() for p in o.ports.split(',') if p.strip()]
    ports = [jack.jack_port_register(client, f'in_{i + 1}'.encode(), AUDIO, JackPortIsInput, 0) for i in range(len(srcs))]
    # --delay: one output per input, dp periods behind it, from a ring of dp periods.
    dp = -(-round(o.delay * sr / 1000) // bs) if o.delay > 0 else 0
    outs = [jack.jack_port_register(client, f'out_{i + 1}'.encode(), AUDIO, JackPortIsOutput, 0)
            for i in range(len(srcs))] if dp else []
    dring = [[(C.c_float * bs)() for _ in range(dp)] for _ in outs]
    silence = (C.c_float * bs)()

    thr, quiet_frames = db(o.thresh), int(o.hold * sr)
    rfd, wfd = os.pipe()
    os.set_blocking(wfd, False)
    st = {'armed': True, 'taking': False, 'quiet': 0, 'peak': 0.0, 'n': 0, 'sum': 0.0, 'max': 0.0, 'xruns': 0,
          'fired_at': 0, 'di': 0}
    arrays = {}
    clock = time.perf_counter
    # --keep: a ring of the last second (a whole number of periods, so a period never wraps), then the take.
    ring_n, post_n = bs * -(-sr // bs), 20 * sr
    ring = [(C.c_float * ring_n)() for _ in ports] if o.keep else []
    post = [(C.c_float * post_n)() for _ in ports] if o.keep else []
    kp = {'pos': 0, 'post': 0, 'on': False, 'ring_at': 0, 'n': 1}
    kept = lambda: o.keep.replace('{n}', str(kp['n']))

    def keep(bufs, nframes):
        if not kp['on']:
            if nframes == bs:
                for r, b in zip(ring, bufs):
                    C.memmove(C.addressof(r) + kp['pos'] * 4, b, nframes * 4)
                kp['pos'] = (kp['pos'] + nframes) % ring_n
        elif kp['post'] + nframes <= post_n:
            for q, b in zip(post, bufs):
                C.memmove(C.addressof(q) + kp['post'] * 4, b, nframes * 4)
            kp['post'] += nframes

    def process(nframes, _arg):
        t = clock()
        arr_t = arrays.get(nframes) or arrays.setdefault(nframes, C.c_float * nframes)
        pk = 0.0
        bufs = [jack.jack_port_get_buffer(p, nframes) for p in ports]
        if outs:
            i = st['di']
            for k, b in enumerate(bufs):
                ob = jack.jack_port_get_buffer(outs[k], nframes)
                if nframes == bs:
                    C.memmove(ob, dring[k][i], nframes * 4)   # what came in dp periods ago
                    C.memmove(dring[k][i], b, nframes * 4)
                else:
                    C.memmove(ob, silence, min(nframes, bs) * 4)
            st['di'] = (i + 1) % dp
        for b in bufs:
            v = arr_t.from_address(b)[:]
            pk = max(pk, max(v), -min(v))
        if pk > st['peak']:
            st['peak'] = pk
        if st['armed'] and pk >= thr:
            st['armed'], st['taking'], st['quiet'] = False, True, 0
            st['fired_at'] = jack.jack_last_frame_time(client)
            if ring:
                kp['on'], kp['ring_at'] = True, kp['pos']
            os.write(wfd, b'F')
        if ring and (kp['on'] or st['armed']):
            keep(bufs, nframes)
        if st['taking'] and quiet_frames:
            st['quiet'] = 0 if pk >= thr else st['quiet'] + nframes
            if st['quiet'] >= quiet_frames:
                st['taking'] = False
                os.write(wfd, b'S')
        d = clock() - t
        st['n'] += 1
        st['sum'] += d
        if d > st['max']:
            st['max'] = d
        return 0

    def xrun(_arg):
        st['xruns'] += 1
        return 0

    cb, xcb = PROCESS(process), XRUN(xrun)  # keep references: JACK calls them from its own thread
    jack.jack_set_process_callback(client, cb, None)
    jack.jack_set_xrun_callback(client, xcb, None)
    gc.disable()  # no cyclic-GC pauses inside the audio callback
    if jack.jack_activate(client):
        sys.exit('jack_activate failed')
    for i, s in enumerate(srcs):
        if jack.jack_connect(client, s, f's4-thresh:in_{i + 1}'.encode()):
            print(f'could not connect {s.decode()}', file=sys.stderr)

    def stop(_sig, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    # --delay: swap each input's connections to the target track for the delayed copy's.
    track = f'track{o.target[1:]}:'.encode()
    swaps = [(f's4-thresh:out_{i + 1}'.encode(), s, d) for i, s in enumerate(srcs) if dp
             for d in connections(client, s) if d.startswith(track)]
    rec_on = False  # a REC tap went out and its second tap hasn't
    # The finally puts the swaps back and ends a running take whatever stops the run, a print's BrokenPipeError
    # included: when ssh without a terminal drops, nothing sends SIGHUP, and the next print fails.
    try:
        for out, s, d in swaps:
            jack.jack_disconnect(client, s, d)
            jack.jack_connect(client, out, d)
            print(f'pre-roll: {d.decode()} now hears {s.decode()} {dp} periods ({dp * bs / sr * 1000:.1f} ms) late;'
                  f' if this is killed hard, reconnect them with jack_connect {s.decode()} {d.decode()}', flush=True)
        if dp and not swaps:
            print(f'pre-roll: none of {o.ports} feeds {track.decode()[:-1]}, so nothing is delayed', file=sys.stderr)

        print(f'listening to {o.ports} at {sr} Hz, {bs} frames; threshold {o.thresh} dB -> REC {o.target}'
              f'{" (dry run)" if o.dry_run else ""}', flush=True)

        t_end = time.monotonic() + o.seconds if o.seconds else None
        while t_end is None or time.monotonic() < t_end:
            if not select.select([rfd], [], [], 0.5)[0]:
                continue
            for b in os.read(rfd, 64):
                lag = (jack.jack_frame_time(client) - st['fired_at']) / sr * 1000
                what = 'start' if b == ord('F') else 'stop'
                if seq:
                    # held until the tap and rec_on are both done: a signal between them would leave a note
                    # without its note-off, or a started take that the exit doesn't end
                    signal.pthread_sigmask(signal.SIG_BLOCK, STOP_SIGS)
                    try:
                        seq.tap(REC_CH, NOTE[o.target])
                        rec_on = what == 'start'
                    finally:
                        signal.pthread_sigmask(signal.SIG_UNBLOCK, STOP_SIGS)
                print(f'{what}: REC {o.target}{" (not sent: dry run)" if not seq else ""}, '
                      f'{lag:.1f} ms after the period that crossed', flush=True)
                if what == 'stop':
                    if o.keep:
                        write_keep(kept(), ring, post, kp, ring_n, sr)
                        print(f'kept the input in {kept()}: the crossing period starts at {ring_n / sr:.4f} s',
                              flush=True)
                    kp.update(pos=0, post=0, on=False, n=kp['n'] + 1)
                    if o.once:
                        t_end = 0
                        break
                    st['armed'] = True
    except KeyboardInterrupt:
        pass
    finally:
        for sig in STOP_SIGS:  # a second Ctrl-C or kill can't cut this short
            signal.signal(sig, signal.SIG_IGN)
        for out, s, d in swaps:       # put the track's own input back first
            jack.jack_disconnect(client, out, d)
            jack.jack_connect(client, s, d)
        jack.jack_deactivate(client)
        jack.jack_client_close(client)
        if rec_on:  # don't leave the S-4 recording
            seq.tap(REC_CH, NOTE[o.target])
            print(f'stop: REC {o.target}, at exit')
    if o.keep and kp['on']:  # still taking when time ran out
        write_keep(kept(), ring, post, kp, ring_n, sr)
        print(f'kept the input so far in {kept()}: the crossing period starts at {ring_n / sr:.4f} s')
    n = st['n'] or 1
    print(f'callbacks {st["n"]}, mean {st["sum"] / n * 1e6:.0f} us, max {st["max"] * 1e6:.0f} us '
          f'(period {bs / sr * 1e6:.0f} us), xruns {st["xruns"]}, loudest {20 * __import__("math").log10(max(st["peak"], 1e-9)):.1f} dB')


if __name__ == '__main__':
    main()
