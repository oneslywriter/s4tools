#!/usr/bin/env python3
"""How much of a sound the S-4's threshold take missed: line the take up against the input that s4-thresh.py
--keep wrote, and measure from the sound's start to the take's first sample. Plain Python (no numpy), so it runs
on the S-4 or a computer.

    python3 thresh_check.py KEPT.wav TAKE.wav [--thresh -30] [--onset -50]

KEPT.wav starts 1 s (one ring, a whole number of periods) before the period that crossed --thresh. TAKE.wav is
the S-4's recording (a TAPE: tapes/scene1_track1_tape.wav once the project is saved; a DISC clip works too). The
sound's start is the first input sample from 50 ms before the crossing period that is above --onset dBFS and
twice the loudest noise of the ring's first half. The take's first 10 ms are matched against the input at every
sample from 5 ms before that to 400 ms after it, then its first 100 ms at the 20 best places.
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


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('kept')
    ap.add_argument('take')
    ap.add_argument('--ring', type=float, default=48128 / 48000, help='seconds before the crossing period (s4-thresh prints it)')
    ap.add_argument('--onset', type=float, default=-50, help='dBFS that counts as the sound starting')
    ap.add_argument('--match', type=float, default=0.1, help='seconds of the take to match (default 0.1)')
    o = ap.parse_args()
    x, sr = read_wav(o.kept)
    y, sr2 = read_wav(o.take)
    if sr != sr2:
        sys.exit(f'sample rates differ: {sr} and {sr2}')
    ms = sr // 1000
    m = int(o.match * sr)
    cross = round(o.ring * sr)
    # The sound's start: the first sample above --onset, or above twice the loudest noise of the ring's first half.
    noise = max(abs(v) for v in x[:cross // 2]) if cross > 2 else 0
    thr = max(10 ** (o.onset / 20), 2 * noise)
    onset = next((k for k in range(max(0, cross - 50 * ms), len(x)) if abs(x[k]) >= thr), None)
    if onset is None:
        sys.exit(f'no input sample above {20 * math.log10(thr):.1f} dBFS near the crossing')
    # Coarse: the take's first 10 ms at every sample from 5 ms before the sound's start to 400 ms after it.
    c = 10 * ms
    lo, hi = max(0, onset - 5 * ms), min(len(x) - m, onset + 400 * ms)
    coarse = sorted(((ncc(x[k:k + c], y[:c]), k) for k in range(lo, hi + 1)), reverse=True)[:20]
    # Fine: the first --match seconds at the 20 best places (a decaying tone fits many places nearly as well).
    score, start = max((ncc(x[k:k + m], y[:m]), k) for _, k in coarse)
    peak_in = max(abs(v) for v in x[cross:cross + sr // 2]) or 1e-12
    first = max(abs(v) for v in y[:ms]) or 1e-12
    print(f'take matched at {start / sr:.4f} s of the kept input (fit {score:.3f}); crossing period at {cross / sr:.4f} s')
    print(f'sound starts at {onset / sr:.4f} s (first sample above {20 * math.log10(thr):.1f} dBFS)')
    print(f'take starts {1000 * (start - onset) / sr:.1f} ms into the sound, {1000 * (start - cross) / sr:.1f} ms after the crossing period began;'
          f' its first ms peaks at {20 * math.log10(first / peak_in):.1f} dB against the sound\'s peak')


if __name__ == '__main__':
    main()
