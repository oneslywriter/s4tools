#!/usr/bin/env python3
"""How much of a sound the S-4's threshold take missed: line the take up against the input that s4-thresh.py
--keep wrote, and measure from the sound's start to the take's first sample. Plain Python (no numpy), so it runs
on the S-4 or a computer.

    python3 thresh_check.py KEPT.wav TAKE.wav [--onset -50] [--match 0.1] [--find [--near S]]

KEPT.wav starts 1 s (one ring, a whole number of periods) before the period that crossed --thresh. TAKE.wav is
the S-4's recording: a TAPE (tapes/scene1_track1_tape.wav once the project is saved; a DISC clip works too)
whose first sample is the take's. The sound's start is the first input sample from 50 ms before the crossing
period that is above --onset dBFS and twice the loudest noise of the ring's first half. Both are lined up on
their second differences: the take's first 10 ms at every sample from 5 ms before the sound's start to 400 ms
after it, then its first --match seconds at the 20 best places.

--find: TAKE.wav is a longer recording with the take somewhere in it, such as the track's output recorded while
the tape plays, maybe over older takes (the S-4 overdubs a TAPE that already has a length). Each loud event in
it is tried against the input 60-160 ms after the sound's start; the best fit gives the offset. The take's first
sample is then the point where the recording stops being "not this input" and starts being "this input through
the track's path" (least squares on both sides). The path is a 65-tap filter fitted to the take: the TAPE path
has a steep low-pass above about 16 kHz, which a shorter filter can't follow. That needs input before the take starts: if the take may begin
before the sound, play a steady noise under it (jackhit.py --bed). Where the recording is quiet just before the
take, its first sample above that quiet is used instead: a poor fit pulls the least-squares point late.
An event counts only after 300 ms under a tenth of the loudest; when an older take's tail covers that, give
--near, the sound's time in TAKE.wav to within 200 ms.
"""
import argparse
import math
import struct
import sys


def read_wav(path):
    """Channel 1 as floats, and the sample rate. PCM 16/24/32-bit or 32-bit float."""
    d = open(path, 'rb').read()
    if d[:4] != b'RIFF' or d[8:12] != b'WAVE':
        sys.exit(f'{path}: not a WAV file')
    i, fmt, data = 12, None, None
    while i + 8 <= len(d):
        cid, n = d[i:i + 4], struct.unpack('<I', d[i + 4:i + 8])[0]
        if cid == b'fmt ':
            fmt = struct.unpack('<HHIIHH', d[i + 8:i + 24])
        elif cid == b'data':
            data = d[i + 8:i + 8 + n]
        i += 8 + n + (n & 1)
    tag, nch, sr, _, align, bits = fmt
    if tag == 0xFFFE:  # WAVE_FORMAT_EXTENSIBLE: the sub-format's first two bytes say PCM (1) or float (3)
        tag = 3 if bits == 32 and b'\x03\x00' == d[d.index(b'fmt ') + 32:d.index(b'fmt ') + 34] else 1
    step, out = align, []
    if tag == 3:
        out = [struct.unpack_from('<f', data, k)[0] for k in range(0, len(data) - step + 1, step)]
    elif bits == 16:
        out = [struct.unpack_from('<h', data, k)[0] / 32768 for k in range(0, len(data) - step + 1, step)]
    elif bits == 24:
        out = [int.from_bytes(data[k:k + 3], 'little', signed=True) / 8388608 for k in range(0, len(data) - step + 1, step)]
    elif bits == 32:
        out = [struct.unpack_from('<i', data, k)[0] / 2147483648 for k in range(0, len(data) - step + 1, step)]
    else:
        sys.exit(f'{path}: {bits}-bit PCM not handled')
    return out, sr


def ncc(a, b):
    """Normalised correlation of two equal-length lists (Pearson)."""
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    num = sum((p - ma) * (q - mb) for p, q in zip(a, b))
    den = math.sqrt(sum((p - ma) ** 2 for p in a) * sum((q - mb) ** 2 for q in b)) or 1e-12
    return num / den


def d2(v):
    """Second difference, the same length (the first two are 0)."""
    return [0.0, 0.0] + [v[k] - 2 * v[k - 1] + v[k - 2] for k in range(2, len(v))]


def sound_start(x, cross, onset_db, ms):
    """The first sample from 50 ms before the crossing period above onset_db, or above twice the loudest noise
    of the ring's first half."""
    noise = max(abs(v) for v in x[:cross // 2]) if cross > 2 else 0
    thr = max(10 ** (onset_db / 20), 2 * noise)
    onset = next((k for k in range(max(0, cross - 50 * ms), len(x)) if abs(x[k]) >= thr), None)
    if onset is None:
        sys.exit(f'no input sample above {20 * math.log10(thr):.1f} dBFS near the crossing')
    return onset, thr


def match_start(x, y, onset, ms, m):
    """TAKE.wav starts with the take: where its first sample is in x, by second differences (they keep the noisy,
    broadband part of a sound and all but drop low tones, which repeat every cycle and fit many places nearly
    as well). Correlation ignores the take's level, and a fade-in at its start only weakens the fit."""
    if len(y) < max(m, 10 * ms):
        sys.exit(f'only {len(y)} samples of take (the S-4 writes a TAPE take when the project is saved)')
    dx, dy = d2(x), d2(y)
    c = 10 * ms
    lo, hi = max(0, onset - 5 * ms), min(len(dx) - m, onset + 400 * ms)
    coarse = sorted(((ncc(dx[k:k + c], dy[:c]), k) for k in range(lo, hi + 1)), reverse=True)[:20]
    score, start = max((ncc(dx[k:k + m], dy[:m]), k) for _, k in coarse)
    runner = max((s for s, k in coarse if abs(k - start) > ms), default=0)
    print(f'take matched at {start / (1000 * ms):.4f} s of the kept input (fit {score:.3f}, next best place elsewhere {runner:.3f})')
    return start


def lstsq(rows, want):
    """Least squares by the normal equations and Gaussian elimination (small: a few taps)."""
    m = len(rows[0])
    A = [[sum(r[i] * r[j] for r in rows) for j in range(m)] + [sum(r[i] * w for r, w in zip(rows, want))] for i in range(m)]
    for c in range(m):
        piv = max(range(c, m), key=lambda r: abs(A[r][c]))
        A[c], A[piv] = A[piv], A[c]
        if abs(A[c][c]) < 1e-30:
            continue
        for r in range(m):
            if r != c:
                f = A[r][c] / A[c][c]
                A[r] = [p - f * q for p, q in zip(A[r], A[c])]
    return [A[i][m] / A[i][i] if abs(A[i][i]) > 1e-30 else 0.0 for i in range(m)]


def find_take(x, y, onset, ms, L=32, near=None):
    """--find: the offset from x to y (y index = x index + offset) and the take's first sample, in x's frames.
    near: about where in y (seconds) the take's sound is, when other sounds keep it from being found as an event."""
    sr = 1000 * ms
    ref, n = onset + 60 * ms, 100 * ms
    if ref + n > len(x):
        sys.exit('the kept input is too short (it needs 160 ms after the sound starts)')
    env = [max(map(abs, y[j:j + ms])) for j in range(0, len(y) - ms, ms)]
    thr = max(env) * 0.1                                     # 20 dB under the loudest
    events = [j * ms for j in range(len(env)) if env[j] >= thr and all(v < thr for v in env[max(0, j - 300):j])]
    span = 80 * ms
    if near is not None:  # search 200 ms either side instead
        events, span = [max(0, round(near * sr) - 200 * ms)], 400 * ms
    dx = d2(x[ref - 2:ref + n])[2:]
    best = (-2, 0, 0)
    for e in events:
        seg = d2(y[max(0, e - 2):e + span + n])[2:] if e >= 2 else d2(y[:e + span + n])
        base = max(0, e)
        coarse = sorted(((ncc(dx[:10 * ms], seg[p:p + 10 * ms]), p) for p in range(0, len(seg) - n)), reverse=True)[:5]
        for _, p in coarse:
            sc = ncc(dx, seg[p:p + n])
            if sc > best[0]:
                best = (sc, base + p - ref, e)
    score, off, e = best
    print(f'the take is near {near:.3f} s of the recording (fit {score:.3f})' if near is not None else
          f'{len(events)} events in the recording; the take is the one at {e / sr:.4f} s (fit {score:.3f})')
    if score < 0.3:
        print('  (a weak fit: this take may not be in the recording)')
    # The track's path from input to recording, as a short filter (the tape plays back through interpolation,
    # so it is not a plain gain): least squares over the part that is surely in the take.
    taps = range(-L, L + 1)
    rows = [[x[k - t] for t in taps] for k in range(ref, ref + n)]
    want = [y[k + off] for k in range(ref, ref + n)]
    h = lstsq(rows, want)
    pred = lambda k: sum(c * x[k - t] for c, t in zip(h, taps))
    res = sum((w - sum(c * v for c, v in zip(h, r))) ** 2 for r, w in zip(rows, want))
    tot = sum(w * w for w in want) or 1e-30
    gain = math.sqrt(sum(c * c for c in h))
    print(f'path: {len(h)}-tap filter, {20 * math.log10(gain or 1e-12):.1f} dB, leaves {10 * math.log10(res / tot or 1e-12):.1f} dB of the take unexplained')
    # Change point: before s the recording is not this input (cost y^2), from s on it is (cost (y - h*x)^2).
    k0, k1 = max(L, onset - 900 * ms, -off), min(onset + 100 * ms, len(x) - L, len(y) - off)
    pv = {k: pred(k) for k in range(k0, k1)}
    a, b = [0.0], [0.0]
    for k in range(k0, k1):
        v = y[k + off]
        a.append(a[-1] + v * v)
        b.append(b[-1] + (v - pv[k]) ** 2)
    cost, i = min((a[i] + b[-1] - b[i], i) for i in range(len(a)))
    mid = k0 + i
    near = x[max(0, mid - 5 * ms):mid + 5 * ms]
    if math.sqrt(sum(v * v for v in near) / max(1, len(near))) < 1e-4:
        print('  (the input is silent there, so this start is a guess: play a noise bed, jackhit.py --bed -45)')
    # The change point lands inside a fade-in, if there is one: its level against the path in 0.25 ms steps.
    w = max(1, ms // 4)
    def level(k):
        num = sum(pv.get(j, 0) * y[j + off] for j in range(k, k + w))
        return num / (sum(pv.get(j, 0) ** 2 for j in range(k, k + w)) or 1e-30)
    steps = list(range(mid - 3 * ms, mid + 3 * ms, w))
    lv = [level(k) for k in steps]
    start = next((k + w for k, v in zip(reversed(steps), reversed(lv)) if k < mid and v < 0.1), mid)
    full = next((k for k, v in zip(steps, lv) if k >= mid and v >= 0.9), mid)
    print(f'least squares: the take begins at {start / sr:.4f} s of the kept input and is at full level from'
          f' {full / sr:.4f} s (a {1000 * (full - start) / sr:.2f} ms fade-in, half-way at {mid / sr:.4f} s)')
    # If the recording is quiet just before the take (nothing older on the tape there), its first sample above
    # that quiet can't be mistaken, while a poor fit (a smeared tape) pulls the least-squares point late.
    lo_q = max(0, mid - 60 * ms + off)
    quiet = max((abs(v) for v in y[lo_q:max(lo_q, mid - 40 * ms + off)]), default=0)
    take_lvl = math.sqrt(sum(v * v for v in y[mid + off:mid + off + 5 * ms]) / (5 * ms))
    if quiet and quiet < take_lvl * 10 ** (-30 / 20):
        rise = next((k for k in range(mid - 40 * ms, mid + 5 * ms) if abs(y[k + off]) > 4 * quiet), None)
        if rise is not None:
            print(f'the recording is quiet before it ({20 * math.log10(quiet):.0f} dBFS): its first sample above 4x that'
                  f' is at {rise / sr:.4f} s, {1000 * (start - rise) / sr:.2f} ms before the least-squares start; using that')
            start = rise
    print('  level against the path, 0.5 ms steps from 2 ms before the half-way point: '
          + ' '.join(f'{100 * level(k):4.0f}' for k in range(mid - 2 * ms, mid + 4 * ms, ms // 2)) + ' %')
    return start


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
    cap_memory(192)
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('kept')
    ap.add_argument('take')
    ap.add_argument('--ring', type=float, default=48128 / 48000, help='seconds before the crossing period (s4-thresh prints it)')
    ap.add_argument('--onset', type=float, default=-50, help='dBFS that counts as the sound starting')
    ap.add_argument('--match', type=float, default=0.1, help='seconds of the take to match (default 0.1)')
    ap.add_argument('--find', action='store_true', help='TAKE.wav is a longer recording with the take somewhere in it')
    ap.add_argument('--near', type=float, help='with --find: the sound of the take is within 200 ms of this many seconds into'
                    ' TAKE.wav (when an older sound on the tape keeps it from being found by itself)')
    ap.add_argument('--period', type=int, default=256, help='JACK period in frames, for the report (default 256)')
    o = ap.parse_args()
    x, sr = read_wav(o.kept)
    y, sr2 = read_wav(o.take)
    if sr != sr2:
        sys.exit(f'sample rates differ: {sr} and {sr2}')
    ms = sr // 1000
    cross = round(o.ring * sr)
    onset, thr = sound_start(x, cross, o.onset, ms)
    start = find_take(x, y, onset, ms, near=o.near) if o.find else match_start(x, y, onset, ms, int(o.match * sr))
    after = start - cross
    print(f'sound starts at {onset / sr:.4f} s (first sample above {20 * math.log10(thr):.1f} dBFS); crossing period at {cross / sr:.4f} s')
    rel = f'{1000 * abs(after) / sr:.2f} ms ' + (f'({after // o.period} periods {after % o.period:+d} frames) after'
                                                if after >= 0 else 'before')
    print(f'take starts {1000 * abs(start - onset) / sr:.2f} ms ' + ('into' if start >= onset else 'before') + ' the sound,'
          f' {rel} the crossing period began')
    if start > onset:
        peak_in = max(abs(v) for v in x[onset:onset + sr // 2]) or 1e-12
        missed = max(abs(v) for v in x[onset:start])
        print(f'the missed part peaks at {20 * math.log10(missed / peak_in):.1f} dB against the peak of the sound')
    else:
        print('nothing of the sound is missed')


if __name__ == '__main__':
    main()
